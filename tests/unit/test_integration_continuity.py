"""Exercise the admission boundary without acquiring authority or contacting GitHub."""

import importlib
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from .integration_fixtures import Fixture
from .integration_personal_fixtures import PersonalStore, enable_personal, past, session
from .test_integration_controller import Harness
from .test_integration_owner import OwnerWorld
from .test_integration_validation import read


@pytest.fixture
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    f = Fixture(tmp_path, monkeypatch)
    enable_personal(f)
    return f


def test_closed_handoff_does_not_create_an_owner(profile: Fixture) -> None:
    f = profile
    record = past(f)
    result = importlib.import_module("integration.continuity").handoff(record)
    assert result["handoff"] == f.spec["personal"]["handoff"]
    assert result["registries"] == [f.digest("first"), f.digest("second")]
    assert "holder" not in result


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "sequence",
        "missing",
        "same",
        "held",
        "authority",
        "suspended",
        "late",
        "release",
        "operation",
        "registry",
        "head",
        "checkpoint",
    ],
)
def test_resealed_faulty_handoff_still_blocks(profile: Fixture, fault: str) -> None:
    f = profile
    data = past(f)
    released = data["engineering"][0]
    ack, end = data["governance"]
    if fault == "sequence":
        ack["sequence"] = True
    if fault == "same":
        ack["campaign_id"] = end["campaign_id"] = released["campaign_id"]
    if fault == "held":
        end["ownership"] = "PR50"
    if fault == "authority":
        ack["authority_granted"] = True
    if fault == "suspended":
        end["integration_suspended"] = False
    if fault == "late":
        ack["utc"] = end["utc"]
    if fault == "release":
        released["activation"] = "unavailable"
    if fault == "operation":
        end["integration_operations"] = ["push"]
    if fault == "registry":
        ack["pr51_observed_tip"] = f.digest("substituted")
    if fault == "head":
        end["head"] = f.head
    if fault == "checkpoint":
        end["registry_checkpoint_digest"] = f.digest("wrong")
    del released["sha256"], ack["sha256"], end["sha256"]
    released["sha256"] = f.digest(released)
    ack["acknowledged_release_digest"] = end["acknowledged_release_digest"] = released["sha256"]
    ack["sha256"] = f.digest(ack)
    end["previous_sha256"] = ack["sha256"]
    end["sha256"] = f.digest(end)
    if fault == "missing":
        data["governance"].pop()
    with pytest.raises(ValueError):
        importlib.import_module("integration.continuity").handoff(data)


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "active",
        "exclusive",
        "retired",
        "live",
        "epoch",
        "future",
        "adoption",
        "without-canary",
        "skip",
        "prior",
        "head",
        "journal",
        "target",
        "owner",
    ],
)
def test_engineering_requires_current_owner_and_both_integrations(
    profile: Fixture, fault: str
) -> None:
    f = profile
    c = importlib.import_module("integration.continuity")
    pin = session(f, "owner-51", f.head)

    def evaluate(key: str) -> None:
        c.continuity(f.trust, key, stage="owner-51", main=f.base, target=f.head, now=f.now)

    evaluate(pin)
    item = read(f, pin)
    if fault == "active":
        item["operations"] = ["merge"]
    if fault == "exclusive":
        item["other_holders"] = ["campaign"]
    if fault == "retired":
        item["current"]["reservation"] = item["released"]
    if fault == "live":
        item["observed_at"] = f.stamp(f.now - timedelta(seconds=120))
    if fault == "epoch":
        item["epoch"] += 1
    if fault == "future":
        item["observed_at"] = f.stamp(f.now + timedelta(seconds=1))
    if fault == "adoption":
        item["post"].pop(0)
    if fault == "without-canary":
        item["post"].pop()
    if fault in ("skip", "prior", "head", "journal"):
        result = read(f, item["post"][1])
        if fault == "skip":
            result["hosted"]["jobs"][0]["skips"] = 1
        if fault == "prior":
            result["parents"].reverse()
        if fault == "head":
            result["main"] = f.head
        if fault == "journal":
            receipt = read(f, result["receipt"])
            receipt["journal"] = receipt["registry"]
            result["receipt"] = f.store(receipt)
        item["post"][1] = f.store(result)
    if fault == "target":
        item["target"] = f.base
    if fault == "owner":
        item["holder"] = f.spec["people"]["developer"]
    with pytest.raises(ValueError):
        evaluate(f.store(item))


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault", ["architecture", "failure", "authority", "stale", "replaced", "side", "prefix"]
)
def test_governance_requires_current_review_and_complete_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    f = OwnerWorld(tmp_path, monkeypatch, 50)
    request = f.request()
    if fault in ("architecture", "failure", "authority"):
        del request["receipts"][fault]
    if fault in ("stale", "replaced"):
        key = request["decisions"]["governance"]["administration"]
        payload = read(f, key)["payload"]
        if fault == "stale":
            live = f.observation["continuity"]
        else:
            live = f.store(dict(read(f, payload["details"]["continuity"]), exclusive=False))
        body = dict(payload["details"], continuity=live)
        raw = f.sign("administration", payload["subject"], body, issued=payload["issued"])
        request["decisions"]["governance"]["administration"] = f.save(raw.decode())
    if fault in ("side", "prefix"):
        scope = read(f, f.observation["scope"])
        if fault == "side":
            scope["side_images"][f.head] = scope["base_inputs"]
        else:
            scope["early_history"].popitem()
        with pytest.raises(ValueError, match="unused side history|unreviewed historical prefix"):
            f.owner._history(f.trust, f.observation, scope)
        return
    with pytest.raises(ValueError, match="unexpected evidence fields|coordination changed"):
        f.owner.preflight(f.trust, request, f.now)


def test_long_run_does_not_extend_final_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = OwnerWorld(tmp_path, monkeypatch, 50)
    original = f.binding["observation"]
    later = f.now + timedelta(seconds=180)
    # Replay the earlier scheduling snapshot at challenge time. Validation
    # remains within its original limit. Live decisions expire independently.
    assert f.owner._subject(f.trust, original, later)[0] == f.binding
    with pytest.raises(ValueError, match="stale attestation"):
        f.owner.preflight(f.trust, f.request(), later)


def test_provisioning_is_inert(profile: Fixture) -> None:
    plan = importlib.import_module("integration.personal").provision()
    assert (
        not plan["settings_changes"]
        and not plan["authority_granted"]
        and not plan["deployment_ready"]
    )
    settings = plan["registration_settings"]
    assert set(settings) == {"recovery", "review", "verifier", "executor"}
    assert len(plan["isolated_roles"]) == 13 and len(plan["signing_roles"]) == 9
    for role, item in settings.items():
        assert not item["public"] and not item["hook_attributes"]["active"]
        perms = item["default_permissions"]
        assert [k for k, v in perms.items() if v == "write"] == [
            dict(
                review="pull_requests",
                recovery="administration",
                verifier="checks",
                executor="contents",
            )[role]
        ]
    assert plan["required_rules"] == profile.r.templates()


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["retired", "duplicate", "target", "closeout"])
def test_resealed_custody_tips(profile: Fixture, fault: str) -> None:
    f = profile
    c = importlib.import_module("integration.continuity")
    head = "3" * 40 if fault == "target" else f.head
    item = read(f, session(f, "owner-51", head))
    current = item["current"]
    for kind, key in current.items():
        row = read(f, key)
        if fault == "duplicate":
            row["tip"] = f.digest("one")
        if fault == "retired":
            row["tip"] = f.digest("first")
        if fault == "closeout" and kind == "registry":
            row["tip"] = f.digest("88journal")
        current[kind] = f.store(row)
    error = {"target": "wrong commissioning canary", "closeout": "reused verified tip"}
    with pytest.raises(ValueError, match=error.get(fault, "retired or reused custody tip")):
        c.continuity(f.trust, f.store(item), stage="owner-51", main=f.base, target=head, now=f.now)


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["tree", "run", "job"])
def test_current_and_prior_receipts_must_agree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    f = OwnerWorld(tmp_path, monkeypatch, 51)
    obs = f.observation
    error = "reused prior hosted evidence"
    if fault == "tree":
        before = obs["base_tree"]
        obs["base_tree"] = "4" * 40
        obs["continuity"] = session(f, "owner-51", f.head)
        obs["base_tree"] = before
        error = "contradictory canary tree"
    if fault == "run":
        obs["hosted"]["run"] = 910
        for job in obs["hosted"]["jobs"]:
            job["run"] = 910
    if fault == "job":
        obs["hosted"]["jobs"][0]["id"] = 911
    with pytest.raises(ValueError, match=error):
        f.owner._subject(f.trust, f.store(obs), f.now)


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["tree", "base", "head"])
def test_mirror_must_prove_adoption(profile: Fixture, fault: str) -> None:
    f = profile
    service = importlib.import_module("integration.service")
    service._active_main(f.trust, f.git, f.base)
    assert isinstance(f.git, PersonalStore)
    original = f.git.adoption[fault]
    f.git.adoption[fault] = ("6" if original[0] != "6" else "7") * 40
    assert f.git.adoption[fault] != original
    with pytest.raises(ValueError, match="different closeout"):
        service._active_main(f.trust, f.git, f.base)


@pytest.mark.negative
def test_classification_cannot_predate_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = OwnerWorld(tmp_path, monkeypatch, 50)
    request = f.request()
    receipts = request["receipts"]
    msg = read(f, receipts["classification"])["payload"]
    issued = f.stamp(f.now - timedelta(seconds=7))
    receipts["classification"] = f.save(
        f.sign("classification", f.binding, msg["details"], issued=issued).decode()
    )
    with pytest.raises(ValueError, match="classification predates validation"):
        f.owner.preflight(f.trust, request, f.now)


def test_reserved_operation_needs_the_verified_and_suspended_canary(profile: Fixture) -> None:
    f = profile
    h = Harness(f)
    h.execute()
    assert h.coordinator.finish() == h.integrated_sha
    verify = importlib.import_module("integration.offline")._canary
    assert isinstance(f.git, PersonalStore)
    first: dict[str, Any] = dict(
        f.git.adoption, main=f.base, hosted=dict(run=900, jobs=[dict(id=901)])
    )
    first["parents"] = [first["base"], first["head"]]
    last = dict(h.after, base=f.base)
    verified = h.log.status()["tip"]

    def observe(tip: str) -> dict[str, Any]:
        post = [
            f.store(first),
            f.store(dict(last, receipt=f.store(dict(journal=f.store(dict(tip=tip)))))),
        ]
        return dict(
            continuity=f.store(dict(post=post)),
            base=h.integrated_sha,
            base_tree=f.tree,
            hosted=dict(run=920, jobs=[dict(id=921)]),
        )

    class Reader:
        def read(self, *args: str) -> bytes:
            if args == ("cat-file", "commit", h.integrated_sha):
                return f"tree {f.tree}\nparent {f.base}\nparent {f.head}\n\nTest\n".encode()
            if args == ("rev-parse", "--verify", f.head + "^{tree}"):
                return f.tree.encode()
            return f.git.read(*args)

    obs = observe(verified)
    git = Reader()
    with pytest.raises(ValueError, match="missing suspended canary"):
        verify(f.trust, git, obs, h.log, verified)
    h.coordinator.suspend()
    closed = h.log.status()["tip"]
    verify(f.trust, git, obs, h.log, closed)
    with pytest.raises(ValueError, match="missing suspended canary"):
        verify(f.trust, git, obs, h.log, verified)
    with pytest.raises(ValueError, match="other verified event"):
        verify(f.trust, git, observe(closed), h.log, closed)
    with pytest.raises(ValueError, match="reused hosted"):
        verify(f.trust, git, dict(obs, hosted=f.observation["hosted"]), h.log, closed)
    assert h.calls == ["publish", "merge", "record"]
