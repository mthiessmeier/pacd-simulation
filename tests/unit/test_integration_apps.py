"""Service dispatch is rehearsed against isolated synthetic App installations only."""

import copy
import importlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from .integration_fixtures import Fixture
from .integration_personal_fixtures import TRIAL_INSTALLATIONS, enable_personal
from .test_integration_controller import Harness


def replacement_installation(f: Fixture, epoch: int) -> Harness:
    # Prepare a valid first-epoch record. A subsequent enrollment must not
    # fabricate another bootstrap to try to reuse the original canary.
    h = Harness(f)
    if epoch != 1:
        f.spec["epoch"] = epoch
        f.trust = f.enroll()
        h.log = replace(h.log, pin=f.trust.pin)
        h.coordinator = replace(h.coordinator, trust=f.trust, journal=h.log)
        request = f.t.wire((f.vault / h.source["preparation"]).read_bytes())
        with pytest.raises(ValueError, match="unapproved bootstrap target"):
            h.b.preparation(f.trust, request, f.now)
    return h


class Port:
    def __init__(self, h: Harness, role: str):
        self.h = h
        self.f = h.f
        self.role = role
        self.folder = self.f.root / ("app-" + role)
        self.folder.mkdir()
        app = importlib.import_module("integration.apps")
        ctor = app.CheckApp if role == "verifier" else app.MergeApp
        self.service = ctor(
            self.f.trust, h.log, self.f.git, h, self, self.folder, lambda: self.f.now
        )
        self.sent: list[tuple[str, str, str, bytes]] = []
        self.fault = ""
        self.raw = b""
        self.check_id = 902

    def grant(self, reservation: str) -> dict[str, Any]:
        f = self.f
        grant: dict[str, Any] = dict(
            reservation=reservation,
            app_id=f.spec["apps"][self.role],
            issued=f.stamp(f.now),
            expires=f.stamp(f.now + timedelta(seconds=300)),
            epoch=f.spec["epoch"],
            repository_ids=[f.r.REPOSITORY_ID],
            isolated=True,
            active=True,
            permissions=copy.deepcopy(f.observation["permissions"][self.role]),
        )
        if "personal" in f.spec:
            grant["installation_id"] = f.spec["personal"][self.role + "_installation"]
        if self.fault == "revoke":
            self.h.revoked = True
        if self.fault == "suspend":
            self.h.coordinator.suspend()
        if self.fault == "drift":
            f.observation["base"] = "0" * 40
        if self.fault == "stale":
            f.now += timedelta(seconds=90)
        if self.fault == "scope":
            grant["permissions"]["administration"] = "write"
        if self.fault == "long":
            grant["expires"] = f.stamp(f.now + timedelta(seconds=3601))
        if self.fault == "check":
            self.h.checks.append({"name": "collision"})
        if self.fault in grant:
            grant[self.fault] = None if self.fault != "expires" else f.stamp(f.now)
        return grant

    @contextmanager
    def dispatch_window(self, reservation: str) -> Iterator[None]:
        assert (self.f.r.REPOSITORY_ID, self.role, reservation) in self.h.dispatches
        if self.fault == "queued":
            self.f.now += timedelta(seconds=100)
        if self.fault == "queued-revocation":
            self.h.revoked = True
        if self.fault == "queued-suspension":
            self.h.coordinator.suspend()
        if self.fault == "queued-delete":
            self.f.observation["custody"]["delete_branch_on_merge"] = True
        yield

    def send_now(
        self, reservation: str, method: str, path: str, body: bytes, expires: datetime
    ) -> dict[str, Any]:
        if self.f.now >= expires:
            raise ValueError("expired in transport")
        self.sent.append((reservation, method, path, body))
        if self.fault == "late-confirmation":
            self.f.now = expires
        if self.fault == "timeout":
            raise TimeoutError
        if self.fault == "abrupt":
            raise KeyboardInterrupt
        if self.role == "verifier":
            data = self.f.t.wire(body)
            self.h.checks = [
                dict(**data, id=self.check_id, app_id=10, repository_id=self.f.r.REPOSITORY_ID)
            ]
            return dict(
                **data,
                id=self.check_id,
                app_id=10,
                status_code=201 if self.fault != "status" else 403,
            )
        self.f.git.source["merge_commit"] = self.h.integrated_sha
        return {"status_code": 200, "merged": self.fault != "status", "sha": self.h.integrated_sha}

    def handle(self, permit: dict[str, Any]) -> Any:
        f = self.f
        if self.fault == "role":
            permit["intent"] = "0" * 64
        if self.fault == "archive":
            key = self.h.log.history()[0]["record"]["source"]["inventory"]
            (f.vault / key).write_bytes(b"changed")
        if self.fault == "admin":
            (f.vault / self.h.log.history()[-1]["record"]["admin"]).write_bytes(b"changed")
        if self.fault == "receipt":
            (f.vault / self.h.log.history()[-1]["record"]["receipts"]["validation"]).write_bytes(
                b"changed"
            )
        if self.fault == "prior":
            (self.folder / permit["reservation"]).write_bytes(b"already consumed")
        if self.fault == "eligibility":
            f.observation["draft"] = True
        if self.fault == "regrade":
            f.scope["lane"] = "prohibited"
        if self.fault == "signature":
            f.register.clear()
        self.raw = f.canonical(permit)
        return (self.service.publish if self.role == "verifier" else self.service.merge)(self.raw)


@pytest.fixture
def pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Harness, Port, Port]:
    h = Harness(Fixture(tmp_path, monkeypatch))
    check, merge = Port(h, "verifier"), Port(h, "executor")
    monkeypatch.setattr(h, "publish", check.handle)
    monkeypatch.setattr(h, "merge", merge.handle)
    return h, check, merge


@pytest.fixture
def personal_pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Harness, Port, Port]:
    f = Fixture(tmp_path, monkeypatch)
    enable_personal(f)
    h = Harness(f)
    check, merge = Port(h, "verifier"), Port(h, "executor")
    monkeypatch.setattr(h, "publish", check.handle)
    monkeypatch.setattr(h, "merge", merge.handle)
    return h, check, merge


def test_personal_installations_verify_and_complete_through_handlers(
    personal_pair: tuple[Harness, Port, Port],
) -> None:
    h, check, merge = personal_pair
    h.execute()
    assert h.coordinator.finish() == h.integrated_sha
    assert len(check.sent) == len(merge.sent) == 1
    assert check.sent[0][1] == "POST" and merge.sent[0][1] == "PUT"
    assert h.c.recover(h.f.trust, h.log)["event"] == "verified"


@pytest.mark.negative
@pytest.mark.parametrize("role", ["verifier", "executor"])
@pytest.mark.parametrize("step", ["reservation", "grant", "dispatch"])
def test_personal_handlers_require_adoption_custody(
    personal_pair: tuple[Harness, Port, Port],
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    step: str,
) -> None:
    h, check, merge = personal_pair
    port = check if role == "verifier" else merge
    original = h.retained_adoption
    observed: list[str] = []

    def custody(address: str) -> str:
        if port.raw:
            observed.append(address)
            if len(observed) == {"reservation": 1, "grant": 2, "dispatch": 3}[step]:
                raise ValueError("retained adoption unavailable")
        return original(address)

    monkeypatch.setattr(h, "retained_adoption", custody)
    with pytest.raises(ValueError, match="retained adoption unavailable"):
        h.execute()
    assert observed and len(set(observed)) == 1 and h.log.stopped()
    assert h.log.status()["event"] == "suspended"
    assert not merge.sent and len(check.sent) == int(role == "executor")
    assert len(list(port.folder.glob("*-denied-or-uncertain"))) == 1


@pytest.mark.negative
@pytest.mark.parametrize("role", ["verifier", "executor"])
@pytest.mark.parametrize("fault", ["absent", "switched", "trial", "invalid"])
def test_personal_dispatch_requires_its_production_installation(
    personal_pair: tuple[Harness, Port, Port],
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    fault: str,
) -> None:
    h, check, merge = personal_pair
    port, other = (check, merge) if role == "verifier" else (merge, check)
    grant = port.grant

    def wrong_installation(reservation: str) -> dict[str, Any]:
        value = grant(reservation)
        if fault == "absent":
            del value["installation_id"]
        elif fault == "switched":
            value["installation_id"] = h.f.spec["personal"][other.role + "_installation"]
        elif fault == "trial":
            value["installation_id"] = TRIAL_INSTALLATIONS[role]
        else:
            value["installation_id"] = True
        return value

    monkeypatch.setattr(port, "grant", wrong_installation)
    with pytest.raises(ValueError, match="wrong installation grant"):
        h.execute()
    assert h.log.status()["event"] == "suspended"
    assert not merge.sent and len(check.sent) == int(role == "executor")
    assert len(list(port.folder.glob("*-denied-or-uncertain"))) == 1


@pytest.mark.negative
@pytest.mark.parametrize("role", ["verifier", "executor"])
@pytest.mark.parametrize("fault", ["approval", "failed-job", "collision", "competing"])
def test_drift_during_dispatch_replay(
    pair: tuple[Harness, Port, Port], monkeypatch: pytest.MonkeyPatch, role: str, fault: str
) -> None:
    h, publisher, executor = pair
    app = importlib.import_module("integration.apps")
    original = app.recover
    target = publisher if role == "verifier" else executor
    event = "publishing" if role == "verifier" else "merging"
    calls = 0

    def changed(*args: Any) -> Any:
        nonlocal calls
        result = original(*args)
        if h.log.history()[-1]["event"] == event:
            calls += 1
            if calls == 2:
                if fault == "approval":
                    h.f.observation["draft"] = True
                elif fault == "competing":
                    h.f.observation["custody"]["merge_queue"] = [99]
                elif fault == "failed-job":
                    h.f.observation["hosted"]["jobs"][0]["conclusion"] = "failure"
                else:
                    h.checks.append({"name": "conflict"})
        return result

    monkeypatch.setattr(app, "recover", changed)
    with pytest.raises(ValueError):
        h.execute()
    assert calls == 3 and not target.sent
    assert h.log.status()["event"] == "suspended"
    assert len(list(target.folder.glob("*-denied-or-uncertain"))) == 1


def test_app_dispatch_and_post_check(pair: tuple[Harness, Port, Port]) -> None:
    h, p, m = pair
    h.execute()
    assert h.coordinator.finish() == h.integrated_sha
    records = h.log.history()
    path = "/repos/" + h.f.r.REPOSITORY
    assert p.sent == [
        (
            records[2]["digest"],
            "POST",
            path + "/check-runs",
            h.f.canonical(
                dict(
                    name=h.f.r.ATTESTED,
                    head_sha=h.f.head,
                    external_id=records[2]["record"]["external"],
                    status="completed",
                    conclusion="success",
                )
            ),
        )
    ]
    assert m.sent == [
        (
            records[4]["digest"],
            "PUT",
            path + "/pulls/81/merge",
            h.f.canonical(dict(sha=h.f.head, merge_method="merge")),
        )
    ]
    for port in (p, m):
        assert len(list(port.folder.iterdir())) == 4
    with pytest.raises(ValueError):
        m.service.merge(p.raw)
    with pytest.raises(ValueError):
        p.service.publish(m.raw)
    assert len(m.sent) == len(p.sent) == 1


@pytest.mark.negative
@pytest.mark.parametrize("operation", ["publish", "merge"])
@pytest.mark.parametrize(
    "fault",
    [
        "role",
        "prior",
        "archive",
        "admin",
        "receipt",
        "signature",
        "drift",
        "scope",
        "suspend",
        "queued-revocation",
        "queued-suspension",
        "queued-delete",
        "check",
        "long",
        "active",
        "epoch",
        "expires",
        "isolated",
        "repository_ids",
        "app_id",
        "reservation",
        "revoke",
        "stale",
        "eligibility",
        "regrade",
        "timeout",
        "late-confirmation",
        "status",
    ],
)
def test_effect_refusal(pair: tuple[Harness, Port, Port], operation: str, fault: str) -> None:
    h, p, m = pair
    port = p if operation == "publish" else m
    port.fault = fault
    with pytest.raises((ValueError, OSError)):
        h.execute()
    assert h.log.status()["event"] == "suspended"
    assert len(port.sent) == int(fault in {"status", "timeout", "late-confirmation"})
    assert len(list(port.folder.glob("*-requested"))) == 1
    assert len(list(port.folder.glob("*-denied-or-uncertain"))) == 1
    if operation == "publish":
        assert m.sent == []


def interrupted_snapshot(h: Harness) -> Any:
    """Model a replica that has the last witnessed intent but has not seen STOP yet."""
    assert h.log.status()["stopped"]
    ledger, witness = h.f.root / "replica-events", h.f.root / "replica-witness"
    ledger.mkdir()
    witness.mkdir()
    replica = type(h.log)(ledger, witness, h.log.pin)
    history: list[dict[str, Any]] = []
    for entry in h.log.history():
        history = replica.append(history, entry["event"], entry["utc"], entry["record"])
    assert replica.history() == h.log.history()
    assert replica.status()["inspect_before_retry"] and not replica.stopped()
    return replica


@pytest.mark.negative
@pytest.mark.parametrize("op", ["publish", "merge"])
def test_no_retry_even_in_uncertain_state(pair: tuple[Harness, Port, Port], op: str) -> None:
    h, p, m = pair
    port = p if op == "publish" else m
    port.fault = "abrupt"
    with pytest.raises(KeyboardInterrupt):
        h.execute()
    assert h.log.status()["inspect_before_retry"]
    with pytest.raises(ValueError, match="suspended installation"):
        (port.service.publish if port is p else port.service.merge)(port.raw)
    replica = replace(port.service, journal=interrupted_snapshot(h))
    with pytest.raises(FileExistsError):
        (replica.publish if port is p else replica.merge)(port.raw)
    assert len(port.sent) == 1


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["timeout", "abrupt", "complete"])
def test_canary_is_not_renewable_by_reenrollment(
    pair: tuple[Harness, Port, Port], monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    first, p, m = pair
    if fault == "complete":
        first.execute()
        first.coordinator.finish()
    else:
        m.fault = fault
        with pytest.raises((TimeoutError, KeyboardInterrupt)):
            first.execute()
    assert len(m.sent) == 1
    # Separately enrolled coordinator. Same permanent installation storage.
    path = first.f.root / "next"
    path.mkdir()
    second = Fixture(path, monkeypatch)
    h = replacement_installation(second, 2)
    assert h.log.pin != first.log.pin and h.log.history() == []
    publish, merge = Port(h, "verifier"), Port(h, "executor")
    publish.service = replace(publish.service, spool=p.folder)
    merge.service = replace(merge.service, spool=m.folder)
    monkeypatch.setattr(h, "publish", publish.handle)
    monkeypatch.setattr(h, "merge", merge.handle)
    with pytest.raises(ValueError, match="first epoch required"):
        h.execute()
    assert h.log.history()[0]["event"] == "suspended"
    assert publish.sent == merge.sent == []
    assert h.log.status()["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize("blocked", ["verifier", "executor", "source"])
def test_consumed_or_unavailable_approval(pair: tuple[Harness, Port, Port], blocked: str) -> None:
    h, p, m = pair
    if blocked == "source":
        (h.f.vault / h.f.digest(h.source)).write_bytes(b"changed")
    else:
        folder = p.folder if blocked == "verifier" else m.folder
        (folder / "canary-reservation.json").write_bytes(b"")
    with pytest.raises((FileExistsError, ValueError)):
        h.execute()
    assert h.log.status()["event"] == "suspended"
    assert not m.sent
    assert len(p.sent) == int(blocked == "executor")


@pytest.mark.parametrize(
    "tamper",
    [
        "none",
        "verifier",
        "executor",
        "prior",
        "post-publication",
        "witness",
        "restore-verifier",
        "restore-executor",
        "old-approval",
        "old-check",
    ],
)
def test_routine_requires_witnessed_canary(pair: tuple[Harness, Port, Port], tamper: str) -> None:
    h, p, m = pair
    h.execute()
    h.coordinator.finish()
    for port in (p, m):
        if tamper == port.role:
            (port.folder / "canary-reservation.json").write_bytes(b"{}\n")
    f = h.f
    old = h.integrated_sha
    h.integrated_sha = "2" * 40
    f.now += timedelta(seconds=2)
    f.observation["opened"] = f.stamp(f.now - timedelta(seconds=1))
    f.base = old
    f.head = "6" * 40
    f.tree = "7" * 40
    h.checks = []
    f.observation.update(
        base=f.base,
        head=f.head,
        number=82,
        review_id=910 if tamper == "old-approval" else 911,
        reviewed=f.head,
        head_tree=f.tree,
        parents=[f.base, f.head],
        integration_tree=f.tree,
        base_tree="c" * 40,
        merge_commit="3" * 40,
        hosted=f.run("pull_request", f.head, "3" * 40),
    )
    for k in ("base", "head", "head_tree", "parents", "integration_tree", "base_tree"):
        f.scope[k] = f.observation[k]
    f.next_change()
    f.git.source = dict(f.observation)
    h.after.update(
        main=h.integrated_sha,
        pr=82,
        head=f.head,
        head_ref_tip=f.head,
        parents=[old, f.head],
        tree=f.tree,
        merge_commit=h.integrated_sha,
        hosted=f.run("push", h.integrated_sha, h.integrated_sha),
    )
    for number, run in [(40, f.observation["hosted"]), (50, h.after["hosted"])]:
        run["run"] = number
        for i, job in enumerate(run["jobs"], number + 1):
            job.update(id=i, run=number)
    del h.after["receipt"]
    h.after["receipt"] = f.store(
        dict(version=1, role="post-merge", repository=f.r.REPOSITORY, observation=h.after)
    )
    if tamper == "old-approval":
        with pytest.raises(ValueError, match="reused review"):
            h.coordinator.challenge(82)
        assert h.log.status()["event"] == "suspended" and len(p.sent) == len(m.sent) == 1
        return
    if tamper != "old-check":
        p.check_id = 903
    binding = h.coordinator.challenge(82)
    f.now += timedelta(seconds=6)
    proofs = {r: h.archive(f.sign(r, binding, b)) for r, b in f.for_binding(binding).items()}

    prior = next(x["record"] for x in h.log.history() if x["event"] == "verified")

    def withhold() -> None:
        (f.vault / prior["after"]).rename(f.root / "withheld-after")

    def deliver() -> None:
        if tamper == "prior":
            withhold()
        if tamper == "witness":
            h.canaries[f.r.REPOSITORY_ID, "executor"] = "a" * 64
        h.coordinator.publish(proofs)
        if tamper == "post-publication":
            withhold()
        h.coordinator.integrate(proofs)

    if tamper.startswith("restore-"):
        port = p if tamper == "restore-verifier" else m
        older = port.folder.with_name("older")
        older.mkdir()
        for item in port.folder.iterdir():
            (older / item.name).write_bytes(item.read_bytes())
        restored = replace(port.service, spool=older)
        port.fault = "abrupt"
        with pytest.raises(KeyboardInterrupt):
            deliver()
        assert h.log.status()["inspect_before_retry"]
        port.fault = ""
        with pytest.raises(ValueError, match="suspended installation"):
            (port.service.publish if port is p else port.service.merge)(port.raw)
        restored = replace(restored, journal=interrupted_snapshot(h))
        retry = restored.publish if port is p else restored.merge
        with pytest.raises(ValueError, match="previously used dispatch"):
            retry(port.raw)
        assert len(port.sent) == 2
        assert len(list(older.glob("*-denied-or-uncertain"))) == 1
    elif tamper == "none":
        deliver()
        assert h.coordinator.finish() == h.integrated_sha
        assert m.sent[-1][2].endswith("/pulls/82/merge")
        assert len(p.sent) == len(m.sent) == 2
    else:
        with pytest.raises((ValueError, OSError)):
            deliver()
        assert h.log.status()["event"] == "suspended"
        assert len(m.sent) == 1


@pytest.mark.negative
@pytest.mark.parametrize("epoch", [1, 2])
def test_empty_app_storage_does_not_renew_the_canary(
    pair: tuple[Harness, Port, Port], monkeypatch: pytest.MonkeyPatch, epoch: int
) -> None:
    first, _, _ = pair
    first.execute()
    first.coordinator.finish()
    path = first.f.root / "replacement"
    path.mkdir()
    f = Fixture(path, monkeypatch)
    h = replacement_installation(f, epoch)
    if epoch == 1:
        h.canaries = first.canaries
    p, m = Port(h, "verifier"), Port(h, "executor")
    monkeypatch.setattr(h, "publish", p.handle)
    monkeypatch.setattr(h, "merge", m.handle)
    with pytest.raises(ValueError, match="repository canary"):
        h.execute()
    assert not p.sent and not m.sent
    assert h.log.status()["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize("role", ["verifier", "executor"])
@pytest.mark.parametrize("phase", ["permit", "queued"])
def test_latest_dispatch_deadline(
    pair: tuple[Harness, Port, Port], monkeypatch: pytest.MonkeyPatch, role: str, phase: str
) -> None:
    h, p, m = pair
    if role == "verifier":
        h.prepare()
    else:
        h.issue()
    target = p if role == "verifier" else m
    original = h.log.__class__.history
    delayed = False

    def slow_read(log: Any) -> Any:
        nonlocal delayed
        observed = original(log)
        if not delayed and (h.f.r.REPOSITORY_ID, role, observed[-1]["digest"]) in h.dispatches:
            h.f.now += timedelta(seconds=121)
            delayed = True
        return observed

    if phase == "permit":
        monkeypatch.setattr(h.log.__class__, "history", slow_read)
    else:
        target.fault = "queued"
    with pytest.raises(ValueError, match="expired"):
        if role == "verifier":
            h.coordinator.publish(h.proofs)
        else:
            h.coordinator.integrate(h.proofs)
    assert delayed == (phase == "permit")
    assert not target.sent and h.log.status()["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize("role", ["verifier", "executor"])
@pytest.mark.parametrize("fault", ["permissions", "target"])
def test_reused_observer_buffer_cannot_redirect_an_app(
    pair: tuple[Harness, Port, Port], role: str, fault: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, verifier, executor = pair
    app = verifier if role == "verifier" else executor
    snapshot: dict[str, Any] = {}
    observed = h.observe
    grant = app.grant
    claim = h.claim_canary

    def observe(pr: int) -> dict[str, Any]:
        snapshot.clear()
        snapshot.update(observed(pr))
        return snapshot

    def reserve(repository: int, actor: str, marker: str) -> bool:
        if actor == role and fault == "target":
            snapshot.update(head="9" * 40, number=88)
        return claim(repository, actor, marker)

    def authorize(reservation: str) -> dict[str, Any]:
        value = grant(reservation)
        if fault == "permissions":
            value["permissions"]["administration"] = "write"
            snapshot["permissions"][role] = value["permissions"]
        return value

    monkeypatch.setattr(h, "observe", observe)
    monkeypatch.setattr(h, "claim_canary", reserve)
    monkeypatch.setattr(app, "grant", authorize)
    if fault == "permissions":
        with pytest.raises(ValueError, match="wrong installation grant"):
            h.execute()
        assert not app.sent and h.log.status()["event"] == "suspended"
    else:
        h.execute()
        assert len(app.sent) == 1
        _, _, path, raw = app.sent[0]
        expected = "/check-runs" if role == "verifier" else "/pulls/81/merge"
        assert path == "/repos/" + h.f.r.REPOSITORY + expected
        assert h.f.t.wire(raw)["head_sha" if role == "verifier" else "sha"] == h.f.head


@pytest.mark.negative
@pytest.mark.parametrize("role", ["verifier", "executor"])
def test_dispatch_does_not_outlive_its_evidence(
    pair: tuple[Harness, Port, Port], monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    h, check, merge = pair
    h.prepare()
    if role == "executor":
        h.coordinator.publish(h.proofs)
    f = h.f
    gate_log = f.t.wire(h.proofs["validation"])["payload"]["details"]["gate_log"]
    original = h.claim_dispatch
    hash_file = f.t.file_hash

    def unavailable(path: Path) -> str:
        if path.name == gate_log:
            raise OSError("gate log unavailable")
        return str(hash_file(path))

    def claim(*args: Any) -> bool:
        assert original(*args)
        monkeypatch.setattr(f.t, "file_hash", unavailable)
        return True

    monkeypatch.setattr(h, "claim_dispatch", claim)
    with pytest.raises(OSError, match="gate log unavailable"):
        if role == "verifier":
            h.coordinator.publish(h.proofs)
        else:
            h.coordinator.integrate(h.proofs)
    assert not (check if role == "verifier" else merge).sent
    assert h.log.status()["event"] == "suspended"
    assert any(key[1] == role for key in h.dispatches)


@pytest.mark.negative
@pytest.mark.parametrize("role", ["verifier", "executor"])
def test_failed_response_cannot_change_on_window_exit(
    pair: tuple[Harness, Port, Port], monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    h, check, merge = pair
    port = check if role == "verifier" else merge
    window, send = port.dispatch_window, port.send_now
    buffer: dict[str, Any] = {}
    port.fault = "status"

    @contextmanager
    def recycled(reservation: str) -> Iterator[None]:
        with window(reservation):
            yield
            if role == "verifier":
                assert buffer["status_code"] == 403
                buffer["status_code"] = 201
            else:
                assert buffer["merged"] is False
                buffer["merged"] = True

    def borrowed(*args: Any) -> dict[str, Any]:
        buffer.update(send(*args))
        return buffer

    monkeypatch.setattr(port, "dispatch_window", recycled)
    monkeypatch.setattr(port, "send_now", borrowed)
    with pytest.raises(ValueError, match="check failed|merge failed"):
        h.execute()
    assert len(port.sent) == 1 and h.log.status()["stopped"]
    assert buffer["status_code"] == 201 if role == "verifier" else buffer["merged"] is True
    assert (h.f.r.REPOSITORY_ID, role, port.sent[0][0]) in h.dispatches


@pytest.mark.negative
@pytest.mark.parametrize("role", ["verifier", "executor"])
def test_suppressed_late_confirmation_spends_ticket_and_stops(
    pair: tuple[Harness, Port, Port], monkeypatch: pytest.MonkeyPatch, role: str
) -> None:
    h, check, merge = pair
    port = check if role == "verifier" else merge
    window, grant = port.dispatch_window, port.grant
    port.fault = "late-confirmation"
    swallowed: list[str] = []

    def short_grant(reservation: str) -> dict[str, Any]:
        value = grant(reservation)
        value["expires"] = h.f.stamp(h.f.now + timedelta(seconds=1))
        return value

    @contextmanager
    def faulty_cleanup(reservation: str) -> Iterator[None]:
        with window(reservation):
            try:
                yield
            except ValueError as exc:
                swallowed.append(str(exc))

    monkeypatch.setattr(port, "grant", short_grant)
    monkeypatch.setattr(port, "dispatch_window", faulty_cleanup)
    with pytest.raises(ValueError, match="unconfirmed dispatch"):
        h.execute()
    assert swallowed == ["late dispatch confirmation"]
    assert len(port.sent) == 1
    assert (h.f.r.REPOSITORY_ID, role, port.sent[0][0]) in h.dispatches
    assert h.log.status()["stopped"] and h.log.status()["event"] == "suspended"
    forbidden = "published" if role == "verifier" else "post-check"
    assert all(item["event"] != forbidden for item in h.log.history())
    assert len(list(port.folder.glob("*-denied-or-uncertain"))) == 1
    if role == "verifier":
        assert not merge.sent
