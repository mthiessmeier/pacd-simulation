"""A single human administrator still needs independently enforced service custody."""

import importlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT

from .integration_fixtures import Fixture
from .integration_personal_fixtures import (
    enable_personal,
    probe_observation,
    trial_collector,
    trial_spec,
)
from .test_integration_controller import Harness
from .test_integration_validation import read


@pytest.fixture
def personal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    f = Fixture(tmp_path, monkeypatch)
    enable_personal(f)
    return f


def test_trial_collector_needs_no_production_enrollment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    service = importlib.import_module("integration.service")
    now = datetime(2030, 1, 3, 12, tzinfo=UTC)
    enrollment = trial_spec(888)
    source = trial_collector(tmp_path.resolve(), enrollment)
    monkeypatch.setattr(service.Trust, "config", lambda _: pytest.fail("production read"))
    assert not hasattr(source, "config")
    probe = service.trial_probe(
        source,
        888,
        "4" * 40,
        now - timedelta(seconds=90),
        lambda case: probe_observation(case, 888, now, source.archive_sha256, enrollment),
        lambda: now - timedelta(seconds=85),
    )
    assert probe["collector"] == source.pin == service.digest(enrollment)
    assert set(probe["observations"]) == {"complete", "failed", "incomplete", "replay"}
    for key in probe["observations"].values():
        item = service.wire((source.vault / key).read_bytes())
        assert item["collector"] == source.pin
        assert item["trial"] == enrollment["trial"]
        assert item["installation"] == enrollment["installations"]["verifier"]


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "pin",
        "production",
        "rules",
        "unknown",
        "missing",
        "alias",
        "actor",
        "head",
        "owner",
        "workflow",
        "archive",
        "review",
        "app",
        "time",
        "base",
    ],
)
def test_trial_collector_rejects_wrong_scope_before_observing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    service = importlib.import_module("integration.service")
    now = datetime(2030, 1, 3, 12, tzinfo=UTC)
    enrollment = trial_spec(888)
    trial = enrollment["trial"]
    if fault == "production":
        trial["repository_id"] = service.REPOSITORY_ID
    elif fault == "rules":
        enrollment["rules"] = [101, 102]
    elif fault == "unknown":
        enrollment["installations"]["executor"] = None
    elif fault == "missing":
        del enrollment["installations"]["executor"]
    elif fault == "alias":
        enrollment["installations"]["recovery"] = enrollment["installations"]["verifier"]
    elif fault == "actor":
        trial["actor"] = trial["owner"]
    elif fault == "head":
        trial["head"] = "7" * 40
    elif fault == "owner":
        trial["repository"] = "other/isolated-trial"
    elif fault == "workflow":
        trial["workflow"] = "3" * 64
    elif fault == "archive":
        trial["archive"] = "3" * 64
    elif fault == "review":
        trial["installation"] = 901
    elif fault == "app":
        enrollment["apps"]["recovery"] = enrollment["apps"]["review"]
    elif fault == "time":
        enrollment["activated_after"] = service.stamp(now)
    elif fault == "base":
        trial["base"] = trial["head"]
    source = trial_collector(tmp_path.resolve(), enrollment)
    if fault == "pin":
        (source.vault / source.pin).write_bytes(service.canonical(dict(enrollment, kind="other")))
    with pytest.raises(ValueError):
        service.trial_probe(
            source,
            888,
            "4" * 40,
            now - timedelta(seconds=90),
            lambda _: pytest.fail("unexpected observation"),
            lambda: now,
        )


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["installation", "collector", "trial"])
def test_trial_collector_never_learns_authority_from_the_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    service = importlib.import_module("integration.service")
    now = datetime(2030, 1, 3, 12, tzinfo=UTC)
    enrollment = trial_spec(888)
    source = trial_collector(tmp_path.resolve(), enrollment)

    def observe(case: str) -> bytes:
        row = service.wire(probe_observation(case, 888, now, source.archive_sha256, enrollment))
        if fault == "installation":
            row["installation"] = 999
        elif fault == "collector":
            del row["collector"]
        else:
            row["trial"]["number"] += 1
        raw: bytes = service.canonical(row)
        return raw

    with pytest.raises(ValueError, match="wrong verifier trial observation"):
        service.trial_probe(
            source, 888, "4" * 40, now - timedelta(seconds=90), observe, lambda: now
        )


@pytest.mark.negative
def test_personal_production_trust_cannot_collect_trial(personal: Fixture) -> None:
    service = importlib.import_module("integration.service")
    with pytest.raises(ValueError, match="separate trial collector required"):
        service.trial_probe(
            personal.trust,
            888,
            "4" * 40,
            personal.now - timedelta(seconds=90),
            lambda _: pytest.fail("unexpected observation"),
            lambda: personal.now,
        )


@pytest.mark.negative
@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("missing", "invalid evidence digest"),
        ("event", "wrong verifier trial observation"),
        ("installation", "unmatched trial collector"),
        ("app", "unmatched trial collector"),
        ("trial", "unmatched trial collector"),
        ("time", "unmatched trial collector"),
    ],
)
def test_personal_production_replays_only_the_original_collector(
    personal: Fixture, fault: str, reason: str
) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    probe = read(f, request["probe"])
    enrollment = read(f, probe["collector"])
    if fault == "missing":
        del probe["collector"]
    elif fault == "event":
        refs = probe["observations"]
        refs["failed"] = f.store(dict(read(f, refs["failed"]), collector=f.digest("other")))
    else:
        if fault == "installation":
            enrollment["installations"]["recovery"] = 999
        elif fault == "app":
            enrollment["apps"]["executor"] = 999
        elif fault == "trial":
            enrollment["trial"]["number"] += 1
        elif fault == "time":
            enrollment["activated_after"] = "2030-01-02T00:00:00Z"
        probe["collector"] = f.store(enrollment)
        for case, key in probe["observations"].items():
            probe["observations"][case] = f.store(
                dict(read(f, key), collector=probe["collector"], trial=enrollment["trial"])
            )
    request["probe"] = f.store(probe)
    with pytest.raises(ValueError, match=reason):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("kind", ["runtime", "store", "session"])
def test_distinct_manifests_cannot_hide_shared_infrastructure(personal: Fixture, kind: str) -> None:
    f = personal
    domains = f.spec["personal"]["domains"]
    developer = read(f, domains["developer"])
    recovery = read(f, domains["recovery"])
    recovery["resources"][kind] = developer["resources"][kind]
    domains["recovery"] = f.store(recovery)
    assert domains["developer"] != domains["recovery"]
    f.trust = f.enroll()
    with pytest.raises(ValueError, match="shared personal resource"):
        f.subject()


def test_protected_personal_controller_and_recovery(personal: Fixture) -> None:
    h = Harness(personal)
    h.execute()
    assert h.calls == ["publish", "merge"]
    assert h.c.recover(personal.trust, h.log)["event"] == "post-check"
    assert h.coordinator.finish() == h.integrated_sha
    state = h.c.recover(personal.trust, h.log)
    assert state["event"] == "verified" and state["authority_granted"] is False
    assert state["integrated"] == h.integrated_sha
    assert h.calls == ["publish", "merge", "record"]


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "profile",
        "service",
        "installation",
        "actor",
        "domain",
        "administrator",
        "recovery",
        "key",
        "rule-id",
    ],
)
def test_separate_pins_or_refuse(personal: Fixture, fault: str) -> None:
    f = personal
    p = f.spec["personal"]
    if fault == "profile":
        p["version"] = "personal-v2"
    elif fault == "service":
        p["recovery_app"] = f.spec["apps"]["executor"]
    elif fault == "installation":
        p["review_installation"] = p["recovery_installation"]
    elif fault == "actor":
        p["review_app"] = f.spec["people"]["developer"]
    elif fault == "domain":
        p["domains"]["developer"] = p["domains"]["administration"]
    elif fault == "administrator":
        f.spec["people"]["administration"] = 818
    elif fault == "recovery":
        f.spec["people"]["recovery"] = f.r.OWNER
    elif fault == "key":
        f.spec["keys"]["recovery"] = f.spec["keys"]["administration"]
    else:
        p["rules"] = [101, 101]
    with pytest.raises(ValueError, match="untrusted enrollment"):
        f.trust.__class__(
            f.canonical(f.spec), f.trust.pin, f.trust.archive_sha256, f.ssh, f.vault
        ).config()
    with pytest.raises(ValueError):
        f.enroll().config()


@pytest.mark.negative
@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("actor", 7),
        ("app", 72),
        ("installation", 702),
        ("state", "COMMENTED"),
        ("counts_toward_requirement", False),
        ("counts_toward_requirement", 1),
        ("dismissed", True),
        ("latest_push", False),
        ("commit", "7" * 40),
        ("base", "8" * 40),
        ("number", 51),
        ("review_id", 777),
    ],
)
def test_clear_review_provenance(personal: Fixture, key: str, value: Any) -> None:
    personal.observation["review_origin"][key] = value
    with pytest.raises(ValueError, match="unconfirmed personal approval"):
        personal.subject()


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "review",
        "non-owner",
        "owner",
        "scope",
        "alias",
        "pending",
        "bypass",
        "developer",
        "rule",
        "unprotected",
        "auto",
    ],
)
def test_personal_bootstrap_cannot_infer_admin_or_scope(personal: Fixture, fault: str) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    saved = read(f, request["backup"])
    p = saved["personal"]
    if fault == "review":
        p["reviewer"]["permissions"]["contents"] = "write"
    elif fault == "non-owner":
        saved["actors"].append(dict(id=8888, permission="admin"))
    elif fault == "owner":
        saved["actors"] = []
    elif fault == "scope":
        p["recovery"]["permissions"]["pull_requests"] = "write"
    elif fault == "alias":
        saved["actors"].append(dict(id=f.spec["people"]["recovery"], permission="push"))
    elif fault == "pending":
        p["recovery"]["pending"] = [50]
    elif fault == "bypass":
        saved["rulesets"][0]["current_user_can_bypass"] = "always"
    elif fault == "developer":
        p["candidate_access"] = ["signer"]
    elif fault == "rule":
        saved["rulesets"][0]["id"] = 888
        for item in saved["effective"]:
            if item["ruleset_id"] == 101:
                item["ruleset_id"] = 888
    elif fault == "unprotected":
        saved.update(rulesets=[], effective=[])
    else:
        saved["settings"]["allow_auto_merge"] = True
    with pytest.raises(ValueError):
        h.b._baseline(saved, f.spec)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "review-missing",
        "review-counted",
        "review-withdrawn",
        "review-write",
        "unilateral-restore",
        "unwitnessed-restore",
        "altered-restore",
        "recovery-merge",
        "recovery-exercised",
    ],
)
def test_wrong_denial_or_unconfirmed_restoration(personal: Fixture, case: str) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    proof = read(f, request["personal_evidence"])
    row = read(f, proof["evidence"][case])
    if case == "review-counted":
        row["result"]["counts_toward_requirement"] = False
    elif case == "recovery-exercised":
        row["result"]["restored"] = row["result"]["expected"]
    elif case.startswith("review-"):
        row["principal"] = f.r.OWNER
    else:
        row["result"]["allowed"] = True
    proof["evidence"][case] = f.store(row)
    request["personal_evidence"] = f.store(proof)
    with pytest.raises(ValueError, match="unproven personal operation"):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("role", ["authority", "administration", "failure", "recovery"])
def test_missing_or_recycled_independent_preparation(personal: Fixture, role: str) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    request["approvals"][role] = request["approvals"][
        "authority" if role != "authority" else "failure"
    ]
    with pytest.raises(ValueError, match="unapproved test receipt"):
        h.b.preparation(f.trust, request, f.now)


@pytest.mark.negative
def test_lost_custody_suspends_live_publish(personal: Fixture) -> None:
    h = Harness(personal)
    h.prepare()
    personal.observation["custody"]["personal"]["recovery"]["transport"] = "interactive"
    with pytest.raises(ValueError):
        h.coordinator.publish(h.proofs)
    assert h.log.status()["event"] == "suspended"
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    ("stage", "fault", "reason"),
    [
        ("before", "stripped", "incomplete rules readback"),
        ("before", "extra-target", "different protected trial baseline"),
        ("before", "privileged-grant", "different protected trial baseline"),
        ("before", "production-rule", "production rule in trial"),
        ("before", "bypass", "unexpected bypass"),
        ("before", "actor", "different protected trial baseline"),
        ("before", "switched", "different protected trial baseline"),
        ("changed", "stripped", "wrong protected trial delta"),
        ("changed", "unchanged", "wrong protected trial delta"),
        ("changed", "ineffective", "wrong protected trial delta"),
        ("changed", "bypass", "wrong protected trial delta"),
        ("changed", "wrong-rule", "wrong protected trial delta"),
        ("restored", "stripped", "failed protected trial restoration"),
        ("restored", "ineffective", "failed protected trial restoration"),
        ("restored", "switched", "failed protected trial restoration"),
        ("restored", "actor", "failed protected trial restoration"),
    ],
)
def test_protected_trial_allows_only_the_reviewed_delta(
    personal: Fixture, stage: str, fault: str, reason: str
) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    rollback = read(f, request["rollback"])
    item = read(f, rollback[stage])
    image = item["image"]
    match fault:
        case "stripped":
            image.update(rulesets=[], effective=[])
        case "production-rule":
            image["rulesets"][0]["id"] = 101
            for rule in image["effective"]:
                if rule["ruleset_id"] == 201:
                    rule["ruleset_id"] = 101
        case "extra-target":
            image["personal"]["repositories"].append(f.r.REPOSITORY_ID)
        case "privileged-grant":
            image["personal"]["verifier"]["permissions"]["administration"] = "write"
        case "actor":
            image["actors"].append(dict(id=99, permission="admin"))
        case "bypass":
            image["rulesets"][0]["current_user_can_bypass"] = "always"
        case "switched":
            pins = image["personal"]["installations"]
            pins["executor"], pins["verifier"] = pins["verifier"], pins["executor"]
        case "unchanged":
            item["image"] = read(f, rollback["before"])["image"]
        case "ineffective":
            image["effective"].pop()
        case "wrong-rule":
            addition = image["rulesets"][0]["rules"].pop(0)
            image["rulesets"][1]["rules"].append(addition)
            image["effective"][0]["ruleset_id"] = 202
        case _:
            pytest.fail(fault)
    rollback[stage] = f.store(item)
    request["rollback"] = f.store(rollback)
    with pytest.raises(ValueError, match=reason):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("role", ["review", "recovery", "verifier", "executor"])
@pytest.mark.parametrize("fault", ["absent", "production", "duplicate", "boolean"])
def test_protected_trial_requires_four_distinct_grants(
    personal: Fixture, role: str, fault: str
) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    proof = read(f, request["personal_evidence"])
    ids = proof["installations"]
    if fault == "absent":
        del ids[role]
    elif fault == "production":
        ids[role] = f.spec["personal"]["executor_installation"]
    elif fault == "duplicate":
        ids[role] = ids["review" if role == "verifier" else "verifier"]
    else:
        ids[role] = True
    request["personal_evidence"] = f.store(proof)
    with pytest.raises(ValueError, match="unexpected evidence fields|shared trial installation"):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("case", ["complete", "failed", "incomplete", "replay", "late"])
def test_trial_verifier_probe_must_precede_protection_and_use_its_own_grant(
    personal: Fixture, case: str
) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    probe = read(f, request["probe"])
    if case == "late":
        rollback = read(f, request["rollback"])
        probe["observed_at"] = read(f, rollback["before"])["observed_at"]
    else:
        observed = read(f, probe["observations"][case])
        observed["installation"] = f.spec["personal"]["verifier_installation"]
        probe["observations"][case] = f.store(observed)
    request["probe"] = f.store(probe)
    with pytest.raises(ValueError, match="missing verifier trial|wrong verifier trial observation"):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("case", ["executor-push", "evidence-substitution"])
def test_commissioning_rejects_a_denial_under_a_production_grant(
    personal: Fixture, case: str
) -> None:
    f = personal
    h = Harness(f)
    claim = h.source["evidence"][case]
    doc = read(f, claim["evidence"])
    doc["result"]["installation"] = f.spec["personal"]["executor_installation"]
    claim["evidence"] = f.store(doc)
    with pytest.raises(ValueError, match="wrong commissioning observation"):
        h.b._demonstrations(f.trust, h.source, f.now, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    "case", ["review-counted", "review-write", "unilateral-restore", "recovery-exercised"]
)
def test_personal_trial_event_rejects_another_installation(personal: Fixture, case: str) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    proof = read(f, request["personal_evidence"])
    row = read(f, proof["evidence"][case])
    row["result"]["installation"] = proof["installations"]["verifier"]
    proof["evidence"][case] = f.store(row)
    request["personal_evidence"] = f.store(proof)
    with pytest.raises(ValueError, match="unproven personal operation"):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls


def test_trial_precedes_production_and_binds_the_reviewed_tree(personal: Fixture) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    proof = read(f, request["personal_evidence"])
    rollback = read(f, request["rollback"])
    trial = proof["trial"]
    assert trial["number"] == 314 and trial["owner"] == f.r.OWNER
    assert trial["repository"].split("/")[0] == f.r.REPOSITORY.split("/")[0]
    assert trial["base"] == f.spec["deployment"]["revision"] != request["main"]
    assert trial["tree"] == f.spec["deployment"]["tree"]
    for stage in ("before", "changed", "restored"):
        image = read(f, rollback[stage])["image"]
        assert image["main"] == trial["base"] == image["workflow"]["main"]
        assert image["workflow"]["sha256"] == trial["workflow"]
        assert image["tree"] == trial["tree"]
    doc = read(f, h.source["evidence"]["recoverable-failure"]["evidence"])
    assert read(f, doc["inventory"]) == trial
    result = doc["result"]
    assert result["before"] == result["after"] == result["recovered"] == trial["base"]
    assert h.b.preparation(f.trust, request, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("role", ["authority", "recovery", "administration", "failure"])
@pytest.mark.parametrize("delay", [0, 1])
def test_preparation_signer_must_follow_current_owner_session(
    personal: Fixture, role: str, delay: int
) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    proof = read(f, request["personal_evidence"])
    observed = f.t.instant(read(f, proof["continuity"])["observed_at"])
    payload = read(f, request["approvals"][role])["payload"]
    early = f.sign(
        role,
        payload["subject"],
        payload["details"],
        issued=f.stamp(observed - timedelta(seconds=delay)),
    )
    request["approvals"][role] = f.save(early.decode())
    with pytest.raises(ValueError, match="stale attestation"):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    ("case", "fault"),
    [
        ("review-counted", "tie"),
        ("review-withdrawn", "tie"),
        ("review-withdrawn", "reversed"),
        ("review-counted", "number"),
        ("review-missing", "base_ref"),
        ("review-missing", "base"),
        ("review-withdrawn", "owner"),
        ("review-missing", "repository_id"),
        ("review-counted", "actor"),
        ("review-withdrawn", "installation"),
        ("review-counted", "head"),
        ("review-withdrawn", "app"),
    ],
)
def test_counted_review_requires_one_ordered_trial_pr(
    personal: Fixture, case: str, fault: str
) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    proof = read(f, request["personal_evidence"])
    evidence = proof["evidence"]
    row = read(f, evidence[case])
    if fault in ("tie", "reversed"):
        previous = (
            "review-counted" if case == "review-withdrawn" and fault == "tie" else "review-missing"
        )
        row["observed_at"] = read(f, evidence[previous])["observed_at"]
        reason = "stale or repeated personal observation"
    else:
        row["trial"][fault] = {
            "number": 315,
            "base_ref": "refs/heads/elsewhere",
            "base": request["main"],
            "head": f.head,
        }.get(fault, 998)
        reason = "unproven personal operation"
    evidence[case] = f.store(row)
    request["personal_evidence"] = f.store(proof)
    with pytest.raises(ValueError, match=reason):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    ("stage", "fault", "reason"),
    [
        ("trial", "overlap", "wrong installation readback"),
        ("trial", "wrong-app", "wrong installation readback"),
        ("trial", "collector", "wrong installation readback"),
        ("trial", "late", "installation witness out of order"),
        ("removed", "missing", "unexpected evidence fields"),
        ("removed", "premature", "invalid installation chronology"),
        ("removed", "token", "wrong installation readback"),
        ("removed", "unconfirmed", "wrong installation readback"),
        ("removed", "recovery", "wrong installation readback"),
        ("removed", "one-party", "unexpected evidence fields"),
        ("production", "before", "invalid installation chronology"),
        ("production", "chain", "wrong installation readback"),
        ("production", "shared", "wrong installation readback"),
        ("production", "unsealed", "wrong installation readback"),
        ("production", "scope", "wrong installation readback"),
        ("production", "different-main", "wrong installation readback"),
        ("adopted", "borrowed", "unapproved test receipt"),
        ("adopted", "late", "invalid installation chronology"),
        ("adopted", "receipt", "wrong installation readback"),
    ],
)
def test_sequential_grant_history_cannot_skip_revocation(
    personal: Fixture, stage: str, fault: str, reason: str
) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    proof = read(f, request["personal_evidence"])
    steps = proof["grants"]
    envelope = read(f, steps[stage])
    row = read(f, envelope["observation"])
    result = row["result"]
    if fault == "overlap":
        result["production_access"] = [f.r.REPOSITORY_ID]
    elif fault == "wrong-app":
        row["apps"]["recovery"] = 98
    elif fault == "collector":
        result["collector"] = f.digest("different collector")
    elif fault in ("late", "premature", "before"):
        age = {"trial": 85, "removed": 71, "production": 67, "adopted": 43}[stage]
        row["observed_at"] = f.stamp(f.now - timedelta(seconds=age))
    elif fault == "token":
        result["remaining_tokens"] = [802]
    elif fault == "unconfirmed":
        del result["denied_installations"]["executor"]
    elif fault == "recovery":
        row["recovery_interruptions"] = [802]
    elif fault == "chain":
        row["prior"] = steps["trial"]
    elif fault == "shared":
        result["active"]["executor"]["installation"] = 804
    elif fault == "unsealed":
        result["active"]["recovery"]["sealed"] = False
    elif fault == "scope":
        result["active"]["verifier"]["repositories"].append(request["trial"])
    elif fault == "different-main":
        result["main"] = request["main"]
    elif fault == "receipt":
        result["adoption"] = f.digest("unverified adoption")
    elif fault not in ("one-party", "borrowed", "missing"):
        pytest.fail(fault)
    # Authenticate the contradictory native record. It must fail on its
    # actual meaning before any later countersignature or link is checked.
    envelope["observation"] = f.store(row)
    for role, signed in envelope["signatures"].items():
        signed["issued"] = row["observed_at"]
        message = f.canonical(
            dict(
                kind="personal-installation-witness",
                observation=envelope["observation"],
                role=role,
                principal=f.spec["people"][role],
                issued=signed["issued"],
            )
        )
        signed["signature"] = str(len(f.register))
        f.register[signed["signature"]] = (f.spec["keys"][role], message)
    if fault == "one-party":
        del envelope["signatures"]["recovery"]
    elif fault == "borrowed":
        envelope["signatures"]["recovery"] = envelope["signatures"]["authority"]
    if fault == "missing":
        del steps[stage]
    else:
        steps[stage] = f.store(envelope)
    if stage == "trial":
        # Preserve the direct trial binding so the signed readback itself is tested.
        subject = f.digest(
            dict(trial=proof["trial"], grant=steps["trial"], protection=proof["protection"])
        )
        for name, pin in proof["evidence"].items():
            proof["evidence"][name] = f.store(dict(read(f, pin), subject=subject))
    request["personal_evidence"] = f.store(proof)
    with pytest.raises(ValueError, match=reason):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("cross-owner", "wrong personal trial owner"),
        ("same-head", "wrong verifier trial observation"),
        ("tied-probes", "missing, reordered or substituted trial evidence"),
        ("reversed-probes", "missing, reordered or substituted trial evidence"),
        ("future-merge", "different protected trial baseline"),
        ("wrong-tree", "different protected trial baseline"),
        ("wrong-workflow", "different protected trial baseline"),
    ],
)
def test_trial_must_be_feasible_before_adoption(personal: Fixture, fault: str, reason: str) -> None:
    f = personal
    h = Harness(f)
    request = read(f, h.source["preparation"])
    rollback = read(f, request["rollback"])
    if fault == "cross-owner":
        rollback["repository"] = "example/isolated-trial"
        for stage in ("before", "changed", "restored"):
            snapshot = read(f, rollback[stage])
            snapshot["repository"] = rollback["repository"]
            rollback[stage] = f.store(snapshot)
    elif fault in ("same-head", "tied-probes", "reversed-probes"):
        probe = read(f, request["probe"])
        rows = probe["observations"]
        item = read(f, rows["replay"])
        if fault == "same-head":
            item["trial"]["number"] += 1
        else:
            other = "incomplete" if fault == "tied-probes" else "failed"
            item["observed_at"] = read(f, rows[other])["observed_at"]
        rows["replay"] = f.store(item)
        request["probe"] = f.store(probe)
    else:
        snapshot = read(f, rollback["before"])
        if fault == "future-merge":
            snapshot["image"]["main"] = request["main"]
        elif fault == "wrong-tree":
            snapshot["image"]["tree"] = f.tree
        else:
            snapshot["image"]["workflow"]["main"] = request["main"]
        rollback["before"] = f.store(snapshot)
    request["rollback"] = f.store(rollback)
    with pytest.raises(ValueError, match=reason):
        h.b.preparation(f.trust, request, f.now)
    assert not h.calls
