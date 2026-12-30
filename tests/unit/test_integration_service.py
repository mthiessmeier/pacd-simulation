"""Exercise protected interfaces without credentials, network or real effects."""

import copy
import importlib
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from .integration_fixtures import Fixture
from .test_integration_controller import Harness
from .test_integration_validation import entry, read, replace

Document = dict[str, Any]


@pytest.fixture
def sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Harness:
    return Harness(Fixture(tmp_path, monkeypatch))


def evaluate(h: Harness) -> Document:
    f = h.f
    service = importlib.import_module("integration.service")
    request = f.canonical(
        dict(
            enrollment=f.trust.pin,
            challenge_tip=h.log.status()["tip"],
            receipts={role: f.hash(value) for role, value in h.proofs.items()},
        )
    )
    result: Document = json.loads(
        service.EvidenceService(f.trust, h.log, f.git, h, lambda: f.now).evaluate(request)
    )
    return result


def test_independent_evidence_service_cannot_grant_authority(sample: Harness) -> None:
    h = sample
    h.prepare()
    before = h.log.status()
    result = evaluate(h)
    assert result["authority_granted"] is False
    assert result["packet"] == h.f.digest({r: h.f.hash(v) for r, v in h.proofs.items()})
    assert not h.calls and h.log.status() == before
    h.coordinator.publish(h.proofs)
    with pytest.raises(ValueError, match="consumed challenge"):
        evaluate(h)
    assert h.calls == ["publish"]


@pytest.mark.negative
@pytest.mark.parametrize("role", ["validation", "behavior", "compatibility"])
@pytest.mark.parametrize(
    "gate", ["full-regression", "branch-coverage", "secret-scan", "all-files-scan"]
)
@pytest.mark.parametrize("fault", ["failed", "incomplete"])
def test_hosted_success_never_replaces_observed_execution(
    sample: Harness, role: str, gate: str, fault: str
) -> None:
    h, f = sample, sample.f
    h.prepare()
    assert all(job["conclusion"] == "success" for job in f.observation["hosted"]["jobs"])
    binding = h.log.history()[-1]["record"]["binding"]
    bodies = f.for_binding(binding)
    proof = bodies[role] if role == "validation" else bodies[role]["rerun"]
    row = entry(f, proof, gate)
    if fault == "failed":
        row["exit"] = 1
    elif gate.endswith("scan"):
        row["transcript"]["stdout"] = "{}"
    elif gate == "branch-coverage":
        row["result"]["report"] = f.save("truncated")
    else:
        row["result"]["passed"].pop()
    replace(f, proof, gate, row)
    # Reissue all four receipts. Even the signed summary still says pass.
    f.attachments(binding, bodies)
    h.proofs = {r: h.archive(f.sign(r, binding, b)) for r, b in bodies.items()}
    with pytest.raises(ValueError):
        evaluate(h)
    with pytest.raises(ValueError):
        h.coordinator.publish(h.proofs)
    assert not h.calls and h.log.status()["event"] == "suspended"


def test_capture_reconstructs_the_observed_run_and_keeps_adverse_evidence(sample: Harness) -> None:
    f = sample.f
    service = importlib.import_module("integration.service")
    proof = f.bodies["validation"]
    raw = read(f, proof["gate_log"])["entries"]
    metadata = {k: v for k, v in proof.items() if k not in {"gates", "gate_log"}}
    events = [f.canonical(dict(record=r, status="pass", skips=0, exceptions=[])) for r in raw]
    assert service.capture(f.trust, f.binding, metadata, events, f.now) == proof
    for failure in (events[:-1], list(reversed(events)), events + [events[0]]):
        with pytest.raises(ValueError):
            service.capture(f.trust, f.binding, metadata, failure, f.now)
    for change in (dict(skips=1), dict(status="cancelled"), dict(exceptions=["waiver"])):
        bad = f.canonical({**json.loads(events[0]), **change})
        with pytest.raises(ValueError):
            service.capture(f.trust, f.binding, metadata, [bad, *events[1:]], f.now)
        assert (f.vault / f.hash(bad)).read_bytes() == bad


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["revoked", "ref", "approval", "time", "base", "conflict"])
def test_service_denies_changed_authority(
    sample: Harness, fault: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, f = sample, sample.f
    h.prepare()
    if fault == "revoked":
        answers = iter([True, False])
        monkeypatch.setattr(h, "current", lambda pin: next(answers))
    elif fault == "ref":
        snapshots = iter([copy.deepcopy(f.observation), dict(f.observation, head="8" * 40)])
        monkeypatch.setattr(h, "observe", lambda pr: next(snapshots))
    elif fault == "approval":
        f.observation["last_push_approved"] = False
    elif fault == "time":
        f.now += timedelta(seconds=90)
    elif fault == "base":
        f.observation["base"] = "9" * 40
    else:
        h.checks = [dict(name=f.r.ATTESTED, conclusion="success")]
    with pytest.raises(ValueError):
        evaluate(h)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    "role", ["architecture", "behavior", "compatibility", "failure", "authority", "administration"]
)
def test_commission_needs_each_separate_review(sample: Harness, role: str) -> None:
    del sample.setup[role]
    with pytest.raises(ValueError):
        sample.prepare()
    assert not sample.calls


def test_repository_slots_have_a_single_winner(sample: Harness) -> None:
    f = sample.f
    folder = f.root / "independent"
    folder.mkdir()
    service = importlib.import_module("integration.service")
    key = f.digest("reservation")
    repo = f.r.REPOSITORY_ID

    def claim(i: int) -> bool:
        result: bool = service.Reservations(folder).claim_dispatch(
            repo, "executor", key, f.digest(i)
        )
        return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(claim, [1, 2]))
    assert attempts.count(True) == 1
    fresh = service.Reservations(folder)
    assert fresh.dispatch(repo, "executor", key) == f.digest(1 + attempts.index(True))
    assert fresh.claim_canary(repo, "executor", key)
    assert not fresh.claim_canary(repo, "executor", f.digest("another"))
    assert fresh.canary(repo, "executor") == key
    with pytest.raises(ValueError):
        fresh.claim_dispatch(repo, "executor", "canary", key)
    with pytest.raises(ValueError):
        fresh.claim_canary(repo, "developer", key)


def test_owner_bootstrap_consumed_even_after_readback_race(sample: Harness) -> None:
    f = sample.f
    folder = f.root / "owner-witness"
    folder.mkdir()
    service = importlib.import_module("integration.service")
    reservations = service.Reservations(folder)
    request = read(f, sample.source["preparation"])
    original = read(f, request["backup"])
    answers = iter([original, dict(original, main=f.head)])
    with pytest.raises(ValueError, match="settings changed at reservation"):
        reservations.reserve_bootstrap(
            f.trust, request, lambda: next(answers), lambda: f.now, git=f.git
        )
    with pytest.raises(FileExistsError):
        reservations.reserve_bootstrap(f.trust, request, lambda: original, lambda: f.now, git=f.git)


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault", ["approval", "recovery", "changed", "restored", "evidence", "trial"]
)
def test_reject_unproved_preparation(sample: Harness, fault: str) -> None:
    f = sample.f
    request = read(f, sample.source["preparation"])
    if fault in ("approval", "recovery"):
        del request["approvals"]["administration" if fault == "approval" else "recovery"]
    elif fault in ("changed", "restored"):
        rollback = read(f, request["rollback"])
        rollback[fault] = request["backup"]
        request["rollback"] = f.store(rollback)
    elif fault == "evidence":
        request["probe"] = f.store(dict(read(f, request["probe"]), incomplete="success"))
    else:
        request["trial"] = f.r.REPOSITORY_ID
    with pytest.raises(ValueError):
        sample.b.preparation(f.trust, request, f.now)


def observers(
    h: Harness, read_pr: Callable[[int], Document]
) -> dict[str, Callable[[Document], bytes]]:
    def reader(role: str) -> Callable[[Document], bytes]:
        def read_subject(subject: Document) -> bytes:
            return h.archive(
                h.f.sign(
                    role,
                    subject,
                    dict(observation=read_pr(subject["pr"])),
                    issued=h.f.stamp(h.f.now),
                )
            )

        return read_subject

    return {r: reader(r) for r in ("administration", "recovery")}


@pytest.mark.negative
@pytest.mark.parametrize("state", ["merged", "unmerged", "drift", "unknown", "stale-tip"])
def test_interrupted_merge_reconciles_without_retry(sample: Harness, state: str) -> None:
    h, f = sample, sample.f
    h.issue()
    h.fail = "interrupt"
    with pytest.raises(KeyboardInterrupt):
        h.coordinator.integrate(h.proofs)
    before = h.log.status()
    tip = before["tip"]
    observation = h.after
    if state == "unmerged":
        observation = dict(
            repository_id=f.r.REPOSITORY_ID,
            pr=81,
            head=f.head,
            main=f.base,
            merged=False,
            merge_commit=None,
        )
    if state == "unknown":
        observation = {}
    service = importlib.import_module("integration.service")
    if state in ("drift", "stale-tip"):
        answers = iter([observation, dict(observation, main=f.base)])
        with pytest.raises(ValueError):
            service.reconcile(
                f.trust,
                h.log,
                tip if state == "drift" else f.digest("stale"),
                observers(h, lambda pr: next(answers)),
                lambda: f.now,
            )
    else:
        outcome = service.reconcile(
            f.trust, h.log, tip, observers(h, lambda pr: observation), lambda: f.now
        )
        assert outcome["outcome"] == ("unresolved" if state == "unknown" else "observed-" + state)
        assert not outcome["retry"] and not outcome["authority_granted"]
    assert h.log.status() == before and h.calls == ["publish", "merge"]


@pytest.mark.negative
def test_routine_route_excludes_existing_open_pr(sample: Harness) -> None:
    h = sample
    h.execute()
    h.coordinator.finish()
    h.f.observation.update(number=82, base=h.integrated_sha, head="7" * 40)
    with pytest.raises(ValueError, match="opened after verified canary"):
        h.coordinator.challenge(82)
    assert h.log.status()["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize("number", [50, 51])
def test_neither_existing_pr_can_be_enrolled(sample: Harness, number: int) -> None:
    f = sample.f
    f.spec["first_pr"] = number
    with pytest.raises(ValueError, match="invalid trust scope"):
        f.enroll().config()


def test_owner_completion_requires_both_witnesses(sample: Harness) -> None:
    h, f = sample, sample.f
    service = importlib.import_module("integration.service")
    folder = f.root / "owner-store"
    folder.mkdir()
    store = service.Reservations(folder)
    request = read(f, h.source["preparation"])
    backup = read(f, request["backup"])
    with pytest.raises(ValueError, match="invalid journal object"):
        store.complete_bootstrap(f.trust, h.source, f.now)
    assert (
        store.reserve_bootstrap(
            f.trust, request, lambda: backup, lambda: f.now - timedelta(seconds=25), git=f.git
        )
        == read(f, h.source["completion"])["reservation"]
    )
    store.complete_bootstrap(f.trust, h.source, f.now)
    assert store.bootstrap_witness(f.r.REPOSITORY_ID) == h.witness
    with pytest.raises(FileExistsError):
        store.complete_bootstrap(f.trust, h.source, f.now)
    h.witness = f.digest("another application")
    with pytest.raises(ValueError, match="bootstrap witness"):
        h.prepare()
    assert not h.calls


@pytest.mark.negative
def test_owner_trial_must_change_effective_protection(sample: Harness) -> None:
    f = sample.f
    request = read(f, sample.source["preparation"])
    rollback = read(f, request["rollback"])
    changed = read(f, rollback["changed"])
    changed["image"]["effective"] = []
    rollback["changed"] = f.store(changed)
    request["rollback"] = f.store(rollback)
    with pytest.raises(ValueError, match="no effective change"):
        sample.b.preparation(f.trust, request, f.now)


@pytest.mark.negative
def test_ambiguous_outcome_requires_distinct_hosted_results(sample: Harness) -> None:
    h, f = sample, sample.f
    h.issue()
    h.fail = "interrupt"
    with pytest.raises(KeyboardInterrupt):
        h.coordinator.integrate(h.proofs)
    h.after["hosted"]["jobs"][0]["id"] = f.observation["hosted"]["jobs"][0]["id"]
    with pytest.raises(ValueError, match="reused hosted"):
        importlib.import_module("integration.service").reconcile(
            f.trust, h.log, h.log.status()["tip"], observers(h, h.integrated), lambda: f.now
        )
    assert h.calls == ["publish", "merge"]


def test_offline_command_rechecks_the_witnessed_tip(sample: Harness) -> None:
    h, f = sample, sample.f
    h.prepare()
    module = importlib.import_module("integration.offline")
    enrollment = f.root / "enrollment"
    enrollment.write_bytes(f.trust.raw)
    args = [
        f.trust.archive_sha256,
        "recover",
        str(enrollment),
        f.trust.pin,
        str(f.ssh),
        str(f.vault),
        str(h.log.ledger),
        str(h.log.witness),
    ]
    state = json.loads(module._audit(*args, h.log.status()["tip"]))
    assert state["event"] == "challenge" and not state["authority_granted"] and not state["retry"]
    with pytest.raises(ValueError, match="unexpected recovery checkpoint"):
        module._audit(*args, f.trust.pin)
    assert not h.calls


def test_producer_session_can_be_known_before_completion(sample: Harness) -> None:
    f = sample.f
    module = importlib.import_module("integration.validation")
    run = f.bodies["validation"]["run"]
    session = module.session_id({k: v for k, v in run.items() if k != "finished"})
    assert module.session_id(run) == session
    for key in (
        "role",
        "subject",
        "started",
        "checkout",
        "environment",
        "interpreter",
        "cache",
        "packages",
    ):
        assert module.session_id({**run, key: None}) != session


@pytest.mark.negative
def test_critical_gap_cannot_be_waived_by_risk_text(sample: Harness) -> None:
    f = sample.f
    records = f.bodies["validation"]["coverage"]["dispositions"]
    item = next(v for v in records.values() if v["safety_critical"])
    item.update(disposition="risk-assessed", challenge=None)
    f.receipts = f.issue()
    with pytest.raises(ValueError, match="critical gap"):
        f.verify()


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["failed-check", "moved-main", "lost-witness"])
def test_closeout_freezes_first_response(
    sample: Harness, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    sample.execute()
    calls = 0

    def reused(pr: int) -> Document:
        nonlocal calls
        calls += 1
        if calls == 2:
            if fault == "failed-check":
                sample.after["hosted"]["jobs"][0]["conclusion"] = "failure"
            elif fault == "moved-main":
                sample.after["main"] = "2" * 40
            else:
                del sample.after["receipt"]
        return sample.after

    monkeypatch.setattr(sample, "integrated", reused)
    with pytest.raises(ValueError):
        sample.coordinator.finish()
    assert calls == 2 and sample.log.status()["event"] == "suspended"
    failure = read(sample.f, sample.log.history()[-1]["record"]["detail"])
    first, second = failure["observations"]
    assert first != second and read(sample.f, second) == sample.after


@pytest.mark.negative
def test_challenge_checks_revocation_after_read(
    sample: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample.coordinator.arm(sample.source, sample.setup)

    def revoking(head: str) -> list[Document]:
        sample.revoked = True
        return []

    monkeypatch.setattr(sample, "check", revoking)
    with pytest.raises(ValueError, match="revoked"):
        sample.coordinator.challenge(81)
    assert sample.log.status()["event"] == "suspended" and not sample.calls


@pytest.mark.negative
def test_dismissal_during_second_verification(
    sample: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample.prepare()
    service = importlib.import_module("integration.service")
    verify = service.verify_packet
    calls = 0

    def changed(*args: Any) -> str:
        nonlocal calls
        result: str = verify(*args)
        calls += 1
        if calls == 2:
            sample.f.observation["review_dismissed"] = True
        return result

    monkeypatch.setattr(service, "verify_packet", changed)
    with pytest.raises(ValueError, match="changed candidate"):
        evaluate(sample)
    assert calls == 2 and not sample.calls


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["untracked", "future", "impossible-line", "interpreter"])
def test_matching_reports_cannot_escape_the_git_subject(sample: Harness, fault: str) -> None:
    h, f = sample, sample.f
    h.prepare()
    binding = h.log.history()[-1]["record"]["binding"]
    bodies = f.for_binding(binding)
    for role in ("validation", "behavior", "compatibility"):
        proof = bodies[role] if role == "validation" else bodies[role]["rerun"]
        if fault == "interpreter":
            gate = "branch-coverage"
            row = entry(f, proof, gate)
            text = row["transcript"]["stdout"]
            row["transcript"]["stdout"] = text.replace("3.13.15-final-0", "3.12.0-final-0")
            replace(f, proof, gate, row)
            continue
        path = {
            "untracked": "absent.md",
            "future": f.scope["changes"][0]["path"],
            "impossible-line": "src/pacd_sim/guard.py",
        }[fault]
        for gate in ("secret-scan", "all-files-scan"):
            row = entry(f, proof, gate)
            result = row["result"]
            base = read(f, result["baseline"])
            report = json.loads(row["transcript"]["stdout"])
            item = next(iter(report["results"].values()))[0]
            item["filename"] = path
            if fault == "impossible-line":
                item["line_number"] = binding["inventory"]["line_counts"][path] + 1
            report["results"] = {path: [item]}
            key = f.digest([path, item["type"], item["hashed_secret"]])
            decision = next(iter(result["dispositions"].values()))
            decision["line"] = item["line_number"]
            result["dispositions"] = {key: decision}
            row["transcript"]["stdout"] = base["transcript"]["stdout"] = json.dumps(report)
            result["baseline"] = f.store(base)
            replace(f, proof, gate, row)
    f.attachments(binding, bodies)
    h.proofs = {r: h.archive(f.sign(r, binding, b)) for r, b in bodies.items()}
    assert all(job["conclusion"] == "success" for job in f.observation["hosted"]["jobs"])
    with pytest.raises(ValueError):
        evaluate(h)
    with pytest.raises(ValueError):
        h.coordinator.publish(h.proofs)
    assert not h.calls and h.log.status()["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize(
    "name,age",
    [
        ("direct-push", 51),
        ("direct-push", 40),
        ("protected-readback", 27),
        ("pending-effects", 16),
        ("pending-effects", 26),
        ("protected-readback", 9),
    ],
)
def test_trial_and_real_observations_have_separate_time_windows(
    sample: Harness, name: str, age: int
) -> None:
    f = sample.f
    source = copy.deepcopy(sample.source)
    claim = source["evidence"][name]
    event = read(f, claim["evidence"])
    event["observed_at"] = f.stamp(f.now - timedelta(seconds=age))
    claim["evidence"] = f.store(event)
    if name == "protected-readback":
        completion = read(f, source["completion"])
        approval = read(f, completion["receipt"])["payload"]
        approval["subject"]["readback"] = claim["evidence"]
        receipt = f.sign(
            "recovery", approval["subject"], approval["details"], issued=approval["issued"]
        )
        completion["receipt"] = f.hash(sample.archive(receipt))
        source["completion"] = f.store(completion)
    with pytest.raises(ValueError):
        sample.b._demonstrations(f.trust, source, f.now, f.now - timedelta(seconds=5))


@pytest.mark.negative
def test_owner_completion_covers_the_actual_readback_envelope(sample: Harness) -> None:
    f = sample.f
    source = copy.deepcopy(sample.source)
    claim = source["evidence"]["protected-readback"]
    claim["evidence"] = f.store(dict(read(f, claim["evidence"]), event=f.digest("reissued")))
    with pytest.raises(ValueError):
        sample.b.verify_completion(f.trust, source, read(f, source["preparation"]), f.now)


@pytest.mark.negative
@pytest.mark.parametrize("operation", ["activation", "publish", "merge", "record"])
def test_late_administrative_reply_never_commits_an_invalid_intent(
    sample: Harness, operation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, f = sample, sample.f
    attest = h.attest_admin

    def late(request: Document) -> bytes:
        if request["kind"] == operation:
            f.now += timedelta(seconds=f.s.POLICY["maximum_live_seconds"])
        return attest(request)

    monkeypatch.setattr(h, "attest_admin", late)
    with pytest.raises(ValueError, match="invalid readback context"):
        h.execute()
        h.coordinator.finish()
    assert (
        h.calls
        == {
            "activation": [],
            "publish": [],
            "merge": ["publish"],
            "record": ["publish", "merge"],
        }[operation]
    )
    assert h.c.recover(f.trust, h.log)["event"] == "suspended"


@pytest.mark.negative
def test_packet_expiry_during_admission_precedes_any_effect(
    sample: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, f = sample, sample.f
    h.prepare()
    check = h.check

    def delayed(head: str) -> list[Document]:
        result = check(head)
        f.now += timedelta(seconds=90)
        return result

    monkeypatch.setattr(h, "check", delayed)
    with pytest.raises(ValueError):
        h.coordinator.publish(h.proofs)
    assert not h.calls and "publishing" not in [row["event"] for row in h.log.history()]
    assert h.c.recover(f.trust, h.log)["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault", ["production", "replayed", "passed", "mistargeted", "reused", "reason", "prior"]
)
def test_precommission_trial_requires_distinct_protected_observations(
    sample: Harness, fault: str
) -> None:
    f = sample.f
    request = read(f, sample.source["preparation"])
    probe = read(f, request["probe"])
    refs = probe["observations"]
    service = importlib.import_module("integration.service")
    touched: list[str] = []

    def observe(case: str) -> bytes:
        touched.append(case)
        item = read(f, refs[case])
        if fault == "replayed" and case == "replay":
            item["packet"] = f.digest("new packet")
        elif fault == "reason" and case == "replay":
            item["reason"] = "unavailable"
        elif fault == "prior" and case == "replay":
            item["prior_event"] = f.digest("unrelated")
        elif fault == "passed" and case == "failed":
            item["result"] = "success"
        elif fault == "mistargeted" and case == "incomplete":
            item["repository_id"] = f.r.REPOSITORY_ID
        elif fault == "reused" and case == "incomplete":
            item["event"] = read(f, refs["failed"])["event"]
        raw: bytes = f.canonical(item)
        return raw

    trial = f.r.REPOSITORY_ID if fault == "production" else request["trial"]
    with pytest.raises(ValueError):
        service.trial_probe(
            f.trust,
            trial,
            probe["head"],
            f.now - timedelta(seconds=60),
            observe,
            lambda: f.now - timedelta(seconds=55),
        )
    if fault == "production":
        assert not touched
    assert not sample.calls


@pytest.mark.negative
def test_common_omission_from_all_signed_collections(sample: Harness) -> None:
    h, f = sample, sample.f
    h.prepare()
    binding = h.log.history()[-1]["record"]["binding"]
    proofs = f.for_binding(binding)
    node = (
        "tests/unit/test_run_limitations.py::"
        "test_legacy_configuration_and_manifest_keep_exact_wire[b]"
    )
    for role in ("validation", "behavior", "compatibility"):
        proof = proofs[role] if role == "validation" else proofs[role]["rerun"]
        row = entry(f, proof, "test-collection")
        nodes = row["result"]
        nodes.remove(node)
        assert node[:-3] + "[a]" in nodes
        proof["regression"] = f.totals(len(nodes))
        row["transcript"]["stdout"] = (
            "\n".join(nodes) + f"\n{len(nodes)} tests collected in 1.00s\n"
        )
        replace(f, proof, "test-collection", row)
        for gate in ("full-regression", "branch-coverage", "targeted-unit", "legacy-compatibility"):
            row = entry(f, proof, gate)
            result = row["result"]
            result["passed"].remove(node)
            count = len(result["passed"])
            result["totals"] = f.totals(count)
            if gate == "legacy-compatibility":
                result["manifests"].remove(node)
                report = json.loads(row["transcript"]["stdout"])
                report["result"] = result
                output = f.canonical(report).decode()
            else:
                result["collected"].remove(node)
                output = f.completed(gate, count)
            row["transcript"]["stdout"] = output
            replace(f, proof, gate, row)
    f.attachments(binding, proofs)
    h.proofs = {role: h.archive(f.sign(role, binding, body)) for role, body in proofs.items()}
    with pytest.raises(ValueError, match="legacy test collection drift"):
        evaluate(h)
    with pytest.raises(ValueError, match="legacy test collection drift"):
        h.coordinator.publish(h.proofs)
    assert not h.calls


@pytest.mark.negative
def test_expiry_during_last_observation(sample: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    sample.prepare()
    observe = sample.observe
    reads = 0

    def delay(number: int) -> Document:
        nonlocal reads
        reads += 1
        if reads == 3:
            sample.f.now += timedelta(seconds=90)
        return observe(number)

    monkeypatch.setattr(sample, "observe", delay)
    with pytest.raises(ValueError, match="expired evidence"):
        evaluate(sample)
    assert reads == 3 and not sample.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    "case", ["actor", "settings", "recovery", "duplicate", "rules", "delete", "elevated"]
)
def test_first_install_needs_recoverable_baseline(sample: Harness, case: str) -> None:
    f = sample.f
    request = read(f, sample.source["preparation"])
    snapshot = read(f, request["backup"])
    match case:
        case "actor":
            snapshot["actors"] = [None]
        case "settings":
            snapshot["settings"] = {"unavailable": True}
        case "recovery":
            snapshot["actors"][1]["permission"] = "pull"
        case "duplicate":
            snapshot["actors"].append(snapshot["actors"][0])
        case "delete":
            snapshot["settings"]["delete_branch_on_merge"] = True
        case "elevated":
            snapshot["actors"].append(dict(id=f.spec["people"]["behavior"], permission="admin"))
        case "rules":
            snapshot["effective"].append({"type": "update"})
    with pytest.raises(ValueError):
        sample.b._baseline(snapshot, f.spec)


@pytest.mark.negative
@pytest.mark.parametrize("case", ["workflow", "workflow_sha256", "app", "run", "context"])
def test_wrong_workflow_on_trusted_publisher_is_a_separate_trial(
    sample: Harness, case: str
) -> None:
    f = sample.f
    source = copy.deepcopy(sample.source)
    claim = source["evidence"]["alternate-workflow"]
    item = read(f, claim["evidence"])
    item["result"]["stimulus"][case] = {
        "workflow": f.s.POLICY["workflow"],
        "workflow_sha256": f.s.POLICY["workflow_sha256"],
        "app": 10,
        "run": 0,
        "context": f.r.ATTESTED,
    }[case]
    claim["evidence"] = f.store(item)
    with pytest.raises(ValueError):
        sample.b._demonstrations(f.trust, source, f.now, f.now - timedelta(seconds=5))


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["timeout", "mismatch", "clock"])
def test_first_bootstrap_read_failure_spends_attempt(sample: Harness, fault: str) -> None:
    f = sample.f
    folder = f.root / "independent-owner"
    folder.mkdir()
    store = importlib.import_module("integration.service").Reservations(folder)
    request = read(f, sample.source["preparation"])
    baseline = read(f, request["backup"])
    now = f.now

    def read_settings() -> Document:
        if fault == "timeout":
            raise TimeoutError
        if fault == "mismatch":
            return dict(baseline, main=f.head)
        f.now += timedelta(seconds=100)
        return baseline

    with pytest.raises((ValueError, TimeoutError)):
        store.reserve_bootstrap(f.trust, request, read_settings, lambda: f.now, git=f.git)
    assert not list(folder.glob("*-ready"))
    with pytest.raises(FileExistsError):
        store.reserve_bootstrap(f.trust, request, lambda: baseline, lambda: now, git=f.git)


@pytest.mark.negative
@pytest.mark.parametrize("role", ["administration", "recovery"])
def test_approval_must_cover_actual_application(sample: Harness, role: str) -> None:
    h, f = sample, sample.f
    source = copy.deepcopy(h.source)
    request = read(f, source["preparation"])
    original = read(f, request["approvals"][role])["payload"]
    expires = f.stamp(f.now - timedelta(seconds=15))
    raw = f.sign(
        role, original["subject"], original["details"], issued=original["issued"], expires=expires
    )
    request["approvals"][role] = f.hash(h.archive(raw))
    source["preparation"] = f.store(request)
    completion = read(f, source["completion"])
    reserved = read(f, completion["reservation"])
    reserved.update(request=source["preparation"], expires=expires)
    assert (
        h.b.preparation(f.trust, request, f.t.instant(reserved["reserved_at"]))
        == reserved["subject"]
    )
    completion["reservation"] = f.store(reserved)
    prior = read(f, completion["receipt"])["payload"]
    subject = dict(prior["subject"], reservation=completion["reservation"])
    fresh = f.sign("recovery", subject, prior["details"], issued=prior["issued"])
    completion["receipt"] = f.hash(h.archive(fresh))
    source["completion"] = f.store(completion)
    with pytest.raises(ValueError, match="stale attestation"):
        h.b.verify_completion(f.trust, source, request, f.now)


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault", ["duplicate", "earlier", "late", "before-tip", "regression", "missing"]
)
def test_read_only_reconciliation_needs_two_fresh_observers(sample: Harness, fault: str) -> None:
    h, f = sample, sample.f
    h.issue()
    h.fail = "network"
    with pytest.raises(ConnectionError):
        h.coordinator.integrate(h.proofs)
    status = h.log.status()
    readers = observers(h, h.integrated)
    recovery = readers["recovery"]
    now = f.now
    if fault == "before-tip":
        f.now -= timedelta(seconds=1)

    def stale(subject: Document) -> bytes:
        if fault == "duplicate":
            return readers["administration"](subject)
        if fault == "earlier":
            subject["nonce"] = f.digest("prior")
        if fault == "late":
            f.now += timedelta(seconds=91)
        if fault == "regression":
            f.now += timedelta(seconds=10)
        if fault == "missing":
            return f.sign("recovery", subject, dict(observation=h.after), issued=f.stamp(f.now))
        return recovery(subject)

    readers["recovery"] = stale
    reads = 0

    def clock() -> Any:
        nonlocal reads
        reads += 1
        if fault == "regression" and reads == 4:
            return now + timedelta(seconds=1)
        return f.now

    with pytest.raises(FileNotFoundError if fault == "missing" else ValueError):
        importlib.import_module("integration.service").reconcile(
            f.trust, h.log, status["tip"], readers, clock
        )
    assert h.log.status() == status and h.calls == ["publish", "merge"]


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["clock", "journal", "manual"])
def test_independent_stop_survives_outage(
    sample: Harness, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    h, f = sample, sample.f
    h.issue()
    now = f.now
    with monkeypatch.context() as patch:
        if fault == "journal":

            def outage(log: Any) -> None:
                raise OSError("witness unavailable")

            patch.setattr(type(h.log), "history", outage)
        else:
            f.now -= timedelta(minutes=4)
        with pytest.raises((ValueError, OSError)):
            if fault == "manual":
                h.coordinator.suspend()
            else:
                h.coordinator.integrate(h.proofs)
    f.now = now
    reopened = type(h.log)(h.log.ledger, h.log.witness, h.log.pin)
    status = reopened.status()
    assert status["stopped"] and status["inspect_before_retry"]
    with pytest.raises(ValueError, match="suspended installation"):
        h.coordinator.integrate(h.proofs)
    assert h.calls == ["publish"]


@pytest.mark.negative
def test_vault_outage_does_not_strand_incident(
    sample: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, f = sample, sample.f
    h.issue()
    h.fail = "network"

    def unavailable(trust: Any, detail: Document) -> None:
        assert detail["attempt"] == "merge"
        raise OSError("not safe to include")

    with monkeypatch.context() as patch:
        patch.setattr(h.c, "_retain", unavailable)
        with pytest.raises(ConnectionError):
            h.coordinator.integrate(h.proofs)
    incident = h.log.history()[-1]["record"]
    assert "inline" in incident and b"not safe" not in f.canonical(incident)
    status = h.log.status()
    result = importlib.import_module("integration.service").reconcile(
        f.trust, h.log, status["tip"], observers(h, h.integrated), lambda: f.now
    )
    assert result["outcome"] == "observed-merged"
    assert not result["retry"] and not result["authority_granted"]
    assert h.log.status() == status and h.calls == ["publish", "merge"]


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["regressed", "expired", "unavailable"])
def test_failed_final_clock_never_publishes_bootstrap_readiness(
    sample: Harness, fault: str
) -> None:
    h, f = sample, sample.f
    folder = f.root / "clock-witness"
    folder.mkdir()
    store = importlib.import_module("integration.service").Reservations(folder)
    request = read(f, h.source["preparation"])
    baseline = read(f, request["backup"])
    start = f.now - timedelta(seconds=25)
    samples = 0

    def clock() -> Any:
        nonlocal samples
        samples += 1
        if samples < 3:
            return start
        if fault == "unavailable":
            raise OSError("no clock")
        return start + timedelta(seconds=115 if fault == "expired" else -1)

    with pytest.raises(OSError if fault == "unavailable" else ValueError):
        store.reserve_bootstrap(f.trust, request, lambda: baseline, clock, git=f.git)
    assert samples == 3 and not list(folder.glob("*-ready"))
    with pytest.raises(ValueError, match="invalid journal object"):
        store.complete_bootstrap(f.trust, h.source, f.now)
    with pytest.raises(FileExistsError):
        store.reserve_bootstrap(f.trust, request, lambda: baseline, lambda: f.now, git=f.git)


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["predecessor", "other-main", "drift", "other-backup"])
def test_bootstrap_needs_measured_adopted_workflow(sample: Harness, fault: str) -> None:
    f = sample.f
    folder = f.root / "adoption-witness"
    folder.mkdir()
    store = importlib.import_module("integration.service").Reservations(folder)
    request = read(f, sample.source["preparation"])
    baseline = read(f, request["backup"])
    if fault == "predecessor":
        f.git.workflow = b"name: prior workflow\n"
    elif fault == "other-main":
        f.git.source["base"] = f.head
    elif fault == "other-backup":
        baseline["workflow"]["sha256"] = f.s.POLICY["workflow_predecessor"]["sha256"]
        request["backup"] = f.store(baseline)

    def current() -> Document:
        if fault == "drift":
            f.git.workflow = b"name: new workflow\n"
        return baseline

    with pytest.raises(ValueError, match="unapproved main|unadopted workflow"):
        store.reserve_bootstrap(f.trust, request, current, lambda: f.now, git=f.git)
    assert not list(folder.glob("*-ready"))
    assert bool(list(folder.glob("*-attempted"))) == (fault == "drift")
