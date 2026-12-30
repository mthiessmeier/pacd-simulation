"""A single human administrator still needs independently enforced service custody."""

from pathlib import Path
from typing import Any

import pytest

from .integration_fixtures import Fixture
from .integration_personal_fixtures import enable_personal
from .test_integration_controller import Harness
from .test_integration_validation import read


@pytest.fixture
def personal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    f = Fixture(tmp_path, monkeypatch)
    enable_personal(f)
    return f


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
