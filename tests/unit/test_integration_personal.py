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


@pytest.mark.negative
@pytest.mark.parametrize("actor", ["owner-merge", "developer-merge"])
@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("before", "outside counted review"),
        ("at-count", "outside counted review"),
        ("at-withdrawal", "outside counted review"),
        ("after", "outside counted review"),
        ("other-review", "wrong commissioning observation"),
        ("other-check", "wrong commissioning observation"),
        ("other-pr", "wrong commissioning observation"),
        ("inactive", "wrong commissioning observation"),
        ("skipped", "stale or skipped job"),
        ("unresolved", "wrong commissioning observation"),
        ("other-run", "inconsistent reviewed trial"),
        ("other-repository", "untrusted or unsuccessful hosted run"),
    ],
)
def test_update_denial_needs_same_live_review_and_all_checks(
    personal: Fixture, actor: str, fault: str, reason: str
) -> None:
    f = personal
    h = Harness(f)
    claim = h.source["evidence"][actor]
    doc = read(f, claim["evidence"])
    item = doc["result"]["stimulus"]
    ages = {"before": 81, "at-count": 80, "at-withdrawal": 76, "after": 75}
    if fault in ages:
        doc["observed_at"] = f.stamp(f.now - timedelta(seconds=ages[fault]))
    elif fault == "other-review":
        item["review"] += 1
    elif fault == "other-check":
        item["evidence"]["check"] += 1
    elif fault == "other-pr":
        item["number"] += 1
    elif fault == "inactive":
        item["review_active"] = False
    elif fault == "skipped":
        item["hosted"]["jobs"][0]["skips"] = 1
    elif fault == "unresolved":
        item["unresolved"] = 1
    elif fault == "other-run":
        item["hosted"]["tested"] = "3" * 40
    else:
        item["hosted"]["repository_id"] = f.r.REPOSITORY_ID
    claim["evidence"] = f.store(doc)
    with pytest.raises(ValueError, match=reason):
        h.b._demonstrations(f.trust, h.source, f.now, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["probe", "decision", "premature"])
def test_distinct_production_observations_after_readback(personal: Fixture, fault: str) -> None:
    f = personal
    h = Harness(f)
    req = read(f, h.source["preparation"])
    claim = h.source["evidence"]["app-scope"]
    doc = read(f, claim["evidence"])
    reason = "stale or repeated demonstration"
    if fault == "premature":
        doc["observed_at"] = f.stamp(f.now - timedelta(seconds=75))
        reason = "premature production observation"
    else:
        proof = read(f, req["personal_evidence"])
        probe = read(f, req["probe"])
        key = (
            probe["observations"]["complete"]
            if fault == "probe"
            else proof["evidence"]["review-counted"]
        )
        doc["event"] = read(f, key)["event"]
    claim["evidence"] = f.store(doc)
    with pytest.raises(ValueError, match=reason):
        h.b._demonstrations(f.trust, h.source, f.now, f.now)
    assert not h.calls


@pytest.mark.parametrize("elapsed", [119, 120, 121])
def test_reservation_stops_at_first_custody_deadline(
    personal: Fixture, tmp_path: Path, elapsed: int
) -> None:
    f = personal
    h = Harness(f)
    req = read(f, h.source["preparation"])
    proof = read(f, req["personal_evidence"])
    observed = f.t.instant(read(f, proof["continuity"])["observed_at"])
    expiry = observed + timedelta(seconds=120)
    assert h.b.application_expiry(f.trust, req) == f.stamp(expiry)
    start = expiry - timedelta(seconds=1)
    clocks = iter((start, start, observed + timedelta(seconds=elapsed)))
    root = tmp_path / "synthetic-reservations"
    root.mkdir()
    reservations = importlib.import_module("integration.service").Reservations(root)
    ready = root / f"{f.r.REPOSITORY_ID}-ready"

    def reserve() -> str:
        return str(
            reservations.reserve_bootstrap(
                f.trust, req, lambda: read(f, req["backup"]), lambda: next(clocks), git=f.git
            )
        )

    if elapsed < 120:
        key = reserve()
        assert ready.read_text() == key
        assert read(f, key)["expires"] == f.stamp(expiry)
    else:
        with pytest.raises(ValueError, match="expired bootstrap permit"):
            reserve()
        assert not ready.exists()
        assert (root / f"{f.r.REPOSITORY_ID}-attempted").exists()
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    ("field", "reason"),
    [("identity", "wrong authenticated package identity"), ("manifest", "foreign source manifest")],
)
def test_mismatched_deployment_never_reserves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, reason: str
) -> None:
    f = Fixture(tmp_path, monkeypatch)
    deployment = f.spec["deployment"]
    altered = read(f, deployment[field])
    if field == "manifest":
        altered["revision"] = "9" * 40
    else:
        altered["archive_sha256"] = f.digest("another package")
    deployment[field] = f.store(altered)
    enable_personal(f)
    root = tmp_path / "synthetic-reservations"
    root.mkdir()
    reservations = importlib.import_module("integration.service").Reservations(root)
    captured: list[str] = []

    class Trial(Harness):
        def preparation(self, trial: int) -> str:
            key = super().preparation(trial)
            captured.append(key)
            return key

    with pytest.raises(ValueError, match=reason):
        Trial(f)
    req = read(f, captured[0])
    with pytest.raises(ValueError, match=reason):
        reservations.reserve_bootstrap(
            f.trust, req, lambda: pytest.fail("settings read"), lambda: f.now, git=f.git
        )
    assert not list(root.iterdir())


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
        "public",
        "internal",
        "unspecified",
        "boolean-alias",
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
    elif fault == "public":
        trial.update(visibility="public", private=False)
    elif fault == "internal":
        trial["visibility"] = "internal"
    elif fault == "unspecified":
        del trial["visibility"]
    elif fault == "boolean-alias":
        trial["private"] = 1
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
        "authority-writer",
        "unknown-writer",
        "missing-writer",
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
    elif fault.endswith("-writer"):
        if fault == "missing-writer":
            saved["actors"] = [dict(id=f.r.OWNER, permission="admin")]
        else:
            actor = 8888 if fault == "unknown-writer" else f.spec["people"]["authority"]
            saved["actors"].append(dict(id=actor, permission="push"))
        with pytest.raises(ValueError, match="unexpected or missing personal writer"):
            h.b._baseline(saved, f.spec)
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
        ("before", "public", "different protected trial baseline"),
        ("changed", "public", "wrong protected trial delta"),
        ("restored", "public", "failed protected trial restoration"),
        ("before", "missing-writer", "different protected trial baseline"),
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
        case "public":
            image.update(visibility="public", private=False)
        case "missing-writer":
            image["actors"] = [dict(id=f.r.OWNER, permission="admin")]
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
        ("production", "late-grant", "adoption before protected production"),
        ("adopted", "premature-grant", "adopted grant before authorization"),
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
    elif fault in ("late-grant", "premature-grant"):
        adoption = read(f, read(f, proof["continuity"])["post"][0])
        row["observed_at"] = (
            adoption["challenge"]["issued"] if stage == "production" else adoption["authorized_at"]
        )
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


@pytest.mark.negative
def test_canary_cannot_shorten_approved_adoption_collection(personal: Fixture) -> None:
    f = personal
    baseline = read(f, f.observation["base_collection"])
    nodes = baseline["result"]
    nodes.remove(next(node for node in nodes if node.endswith("[b]")))
    baseline["transcript"]["stdout"] = (
        "\n".join(nodes) + f"\n{len(nodes)} tests collected in 1.00s\n"
    )
    # Commissioning and usefulness approvals now cover the same shortened
    # native transcript. The original validator still observed every parameter.
    f.observation["base_collection"] = f.store(baseline)
    h = Harness(f)
    with pytest.raises(ValueError, match="adoption collection changed"):
        h.coordinator.arm(h.source, h.setup)
    assert h.log.stopped() and not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["run", "job", "nonce"])
def test_canary_cannot_reuse_approved_adoption_evidence(
    personal: Fixture, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    f = personal
    h = Harness(f)
    h.coordinator.arm(h.source, h.setup)
    adoption = read(f, h.c._adoption(f.trust, h.source))
    original, current = adoption["pull_request"], f.observation["hosted"]
    if fault == "run":
        current["run"] = original["run"]
        for job in current["jobs"]:
            job["run"] = current["run"]
    elif fault == "job":
        current["jobs"][0]["id"] = original["jobs"][0]["id"]
    else:
        monkeypatch.setattr(h.c.secrets, "token_hex", lambda _: adoption["challenge"]["nonce"])
    with pytest.raises(ValueError, match="reused hosted run or job|reused challenge"):
        h.coordinator.challenge(81)
    assert h.log.stopped() and not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["validator", "governance", "workflow", "run", "nonce"])
def test_adoption_requires_original_signed_approval(personal: Fixture, fault: str) -> None:
    f = personal
    h = Harness(f)
    session = h.c._commission_session(f.trust, h.source)
    original = read(f, session["post"][0])
    checker = importlib.import_module("integration.continuity")._authorized_adoption
    observed = f.t.instant(session["observed_at"])
    checker(f.trust, original, observed)
    if fault == "run":
        original["pull_request"]["jobs"][0]["id"] += 50
    elif fault == "nonce":
        original["challenge"]["nonce"] = f.digest("different adoption")
    else:
        request = read(f, original["request"])
        if fault == "validator":
            receipt = read(f, original["validation"])
            receipt["signature"] = "invalid"
            request["receipts"]["validation"] = original["validation"] = f.store(receipt)
        else:
            decisions = request["decisions"][fault]
            decisions["recovery"] = decisions["administration"]
        original["request"] = f.store(request)
    with pytest.raises(ValueError, match="different authorized adoption|unapproved test receipt"):
        checker(f.trust, original, observed)
    assert not h.calls


def test_commission_replays_the_complete_owner_packet_at_its_original_time(
    personal: Fixture,
) -> None:
    from .integration_personal_fixtures import session

    f = personal
    head = f.spec["deployment"]["revision"]
    current = read(f, session(f, "commission", head))
    archived = read(f, current["post"][0])
    request = read(f, archived["request"])
    approved = f.t.instant(archived["authorized_at"])
    assert read(f, session(f, "commission", head))["post"] == current["post"]
    assert f.now - timedelta(seconds=60) < f.t.instant(archived["challenge"]["issued"])
    assert approved < f.now - timedelta(seconds=49)
    owner = importlib.import_module("integration.owner")
    historical = owner.preflight(f.trust, request, approved)
    assert historical["pr"] == 50 and historical["authority_granted"] is False
    assert historical["subject"] == f.digest(read(f, archived["validation"])["payload"]["subject"])
    with pytest.raises(ValueError, match="stale attestation"):
        owner.preflight(f.trust, request, approved + timedelta(seconds=180))
    verify = importlib.import_module("integration.continuity")._authorized_adoption
    verify(f.trust, archived, f.t.instant(current["observed_at"]))


@pytest.mark.negative
@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("subset", "unexpected evidence fields"),
        ("draft", "ineligible owner candidate"),
        ("preview", "wrong prospective merge"),
        ("history", "unreviewed historical prefix"),
        ("classification", "unresolved reserved scope"),
        ("challenge", "stale owner challenge"),
        ("custody", "stale or reused coordination"),
    ],
)
def test_commission_rejects_signed_packets_that_fail_owner_preflight(
    personal: Fixture, fault: str, reason: str
) -> None:
    from .integration_personal_fixtures import PersonalStore, session

    f = personal
    assert isinstance(f.git, PersonalStore) and f.git.owner is not None
    candidate = f.git.owner
    current = read(f, session(f, "commission", candidate.head))
    archived = read(f, current["post"][0])
    if fault == "subset":
        del candidate.observation["draft"]
    elif fault == "draft":
        candidate.observation["draft"] = True
    elif fault == "preview":
        candidate.observation["preview"] = f.save("another merge")
    elif fault == "history":
        candidate.scope["early_history"] = {}
        candidate.binding["scope"] = candidate.observation["scope"] = f.store(candidate.scope)
    elif fault in ("challenge", "custody"):
        # Isolate a one-second pre-enrollment observation or challenge.
        issued = f.t.instant(candidate.challenge["issued"])
        candidate.spec["activated_after"] = f.stamp(
            issued + timedelta(seconds=int(fault == "challenge"))
        )
        candidate.trust = candidate.enroll()
        candidate.binding["enrollment"] = candidate.trust.pin
        row = read(f, session(candidate, "owner-50", candidate.head))
        if fault == "custody":
            row["observed_at"] = f.stamp(issued - timedelta(seconds=1))
        candidate.observation["continuity"] = f.store(row)
    candidate.binding["observation"] = f.store(candidate.observation)
    bodies = candidate.proofs()
    if fault == "classification":
        bodies["classification"]["effects"]["integration-or-validation"] = False
    # Issue fresh synthetic signatures over the changed inputs, including both
    # decisions. An invalid digest alone would not exercise the preflight rules.
    request = candidate.request(bodies)
    archived.update(request=f.store(request), validation=request["receipts"]["validation"])
    verify = importlib.import_module("integration.continuity")._authorized_adoption
    with pytest.raises(ValueError, match=reason):
        candidate.owner.preflight(candidate.trust, request, candidate.now)
    with pytest.raises(ValueError, match=reason):
        verify(candidate.trust, archived, f.t.instant(current["observed_at"]))


@pytest.mark.negative
def test_commission_refuses_recursive_owner_packet_before_preflight(
    personal: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from .integration_personal_fixtures import session

    f = personal
    current = read(f, session(f, "commission", f.spec["deployment"]["revision"]))
    archived = read(f, current["post"][0])
    request = read(f, archived["request"])
    data = read(f, request["observation"])
    request["observation"] = f.store(dict(data, number=51))
    archived.update(pr=51, request=f.store(request))
    owner = importlib.import_module("integration.owner")
    monkeypatch.setattr(owner, "preflight", lambda *_: pytest.fail("recursive preflight"))
    verify = importlib.import_module("integration.continuity")._authorized_adoption
    with pytest.raises(ValueError, match="not an adoption packet"):
        verify(f.trust, archived, f.t.instant(current["observed_at"]))


@pytest.mark.negative
@pytest.mark.parametrize("attempt", [1, 2])
def test_custodian_rechecks_adoption_before_arm(personal: Fixture, attempt: int) -> None:
    class Unavailable(Harness):
        checked = 0

        def retained_adoption(self, address: str) -> str:
            self.checked += 1
            result = super().retained_adoption(address)
            return self.f.digest("substituted scope") if self.checked == attempt else result

    h = Unavailable(personal)
    with pytest.raises(ValueError, match="unverified retained adoption"):
        h.coordinator.arm(h.source, h.setup)
    assert h.log.stopped() and h.checked == attempt and not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("boundary", ["replay", "before-write", "readback"])
def test_arm_must_remain_live_through_witness(
    personal: Fixture, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    f = personal
    h = Harness(f)
    bootstrap = importlib.import_module("integration.bootstrap")
    expiry = f.t.instant(bootstrap.application_expiry(f.trust, read(f, h.source["preparation"])))
    original = h.c._replay
    replayed = False
    late = False

    def delay() -> None:
        nonlocal late
        late = True
        f.now = expiry

    def slow_replay(*args: Any) -> Any:
        nonlocal replayed
        result = original(*args)
        replayed = True
        if boundary == "replay":
            delay()
        return result

    history = type(h.log).history

    def slow_history(store: Any) -> Any:
        result = history(store)
        if (
            not late
            and replayed
            and (
                (boundary == "before-write" and not result)
                or (boundary == "readback" and result and result[-1]["event"] == "canary-armed")
            )
        ):
            delay()
        return result

    monkeypatch.setattr(h.c, "_replay", slow_replay)
    monkeypatch.setattr(type(h.log), "history", slow_history)
    with pytest.raises(ValueError, match="expired personal commissioning"):
        h.coordinator.arm(h.source, h.setup)
    assert late and h.log.stopped() and not h.calls
    events = [r["event"] for r in h.log.history()]
    assert events == (["canary-armed"] if boundary == "readback" else []) + ["suspended"]


@pytest.mark.negative
@pytest.mark.parametrize("reuse", ["trial", "alternate", "job", "review"])
def test_canary_cannot_recycle_trial_evidence(personal: Fixture, reuse: str) -> None:
    f = personal
    h = Harness(f)
    h.coordinator.arm(h.source, h.setup)
    hosted = f.observation["hosted"]
    if reuse == "review":
        f.observation["review_id"] = 914
        f.observation["review_origin"]["review_id"] = 914
    elif reuse == "job":
        hosted["jobs"][0]["id"] = 501
    else:
        hosted["run"] = 500 if reuse == "trial" else 520
        for job in hosted["jobs"]:
            job["run"] = hosted["run"]
    with pytest.raises(ValueError, match="reused (hosted run or job|review)"):
        h.coordinator.challenge(81)
    assert h.log.stopped() and h.log.status()["event"] == "suspended" and not h.calls


@pytest.mark.parametrize("age", [3599, 3600, 3606])
def test_original_grant_must_still_cover_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, age: int
) -> None:
    class Earlier(Fixture):
        def store(self, obj: object) -> str:
            if isinstance(obj, dict):
                if (
                    obj.get("kind") == "personal-installation-readback"
                    and obj.get("stage") == "trial"
                ):
                    obj = dict(obj, observed_at=self.stamp(self.now - timedelta(seconds=age)))
                elif "reserved_at" in obj and "subject" in obj:
                    obj = dict(obj, expires=self.stamp(self.now + timedelta(seconds=3600 - age)))
            return super().store(obj)

    f = Earlier(tmp_path, monkeypatch)
    enable_personal(f)
    h = Harness(f)
    if age < 3600:
        h.coordinator.arm(h.source, h.setup)
        assert h.log.status()["event"] == "canary-armed"
    else:
        with pytest.raises(ValueError, match="expired personal commissioning"):
            h.coordinator.arm(h.source, h.setup)
        assert h.log.stopped()
    assert not h.calls


@pytest.mark.negative
def test_personal_reused_probe_never_consumes_reservation(
    personal: Fixture, tmp_path: Path
) -> None:
    f = personal
    h = Harness(f)
    req = read(f, h.source["preparation"])
    proof = read(f, req["personal_evidence"])
    probe = read(f, req["probe"])
    event = read(f, probe["observations"]["complete"])["event"]
    case = "review-counted"
    original = read(f, proof["evidence"][case])
    proof["evidence"][case] = f.store(dict(original, event=event))
    req["personal_evidence"] = f.store(proof)
    root = tmp_path / "early-collision"
    root.mkdir()
    reservations = importlib.import_module("integration.service").Reservations(root)
    with pytest.raises(ValueError, match="stale or repeated personal observation"):
        reservations.reserve_bootstrap(
            f.trust, req, lambda: pytest.fail("settings read"), lambda: f.now, git=f.git
        )
    assert not list(root.iterdir()) and not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    ("collision", "reason"),
    [
        ("alternate", "reused trial workflow run"),
        ("adoption", "reused trial workflow run"),
        ("push", "reused trial hosted job"),
        ("tree", "ambiguous trial preview"),
    ],
)
def test_separate_trial_workflow_identities(personal: Fixture, collision: str, reason: str) -> None:
    f = personal
    h = Harness(f)
    evidence = h.source["evidence"]
    for name in ("owner-merge", "developer-merge"):
        claim = evidence[name]
        doc = read(f, claim["evidence"])
        item = doc["result"]["stimulus"]
        hosted = item["hosted"]
        if collision == "tree":
            hosted["tested"] = item["tree"]
        elif collision == "push":
            hosted["jobs"][0]["id"] = 901
        else:
            run = (
                880
                if collision == "adoption"
                else read(f, evidence["alternate-workflow"]["evidence"])["result"]["stimulus"][
                    "run"
                ]
            )
            hosted["run"] = run
            for job in hosted["jobs"]:
                job["run"] = run
        claim["evidence"] = f.store(doc)
    with pytest.raises(ValueError, match=reason):
        h.b._demonstrations(f.trust, h.source, f.now, f.now)
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("profile", ["personal", "original"])
def test_classifier_cannot_precede_signed_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: str
) -> None:
    f = Fixture(tmp_path, monkeypatch)
    if profile == "personal":
        enable_personal(f)
    keys = f.issue()
    assert f.v.verify_packet(f.trust, f.binding, keys, f.now)
    signed = f.t.instant(f.t.wire(keys["validation"])["payload"]["issued"])
    keys["classification"] = f.sign(
        "classification",
        f.binding,
        f.bodies["classification"],
        issued=f.stamp(signed - timedelta(seconds=1)),
    )
    with pytest.raises(ValueError, match="classification predates validation"):
        f.v.verify_packet(f.trust, f.binding, keys, f.now)
