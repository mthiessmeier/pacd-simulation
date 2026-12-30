"""Guard the public status projections against contradictory or unsupported claims."""

import copy
import csv
import importlib.util
import io
from types import ModuleType
from typing import Any

import pytest
from conftest import REPO_ROOT


@pytest.fixture
def queue(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    spec = importlib.util.spec_from_file_location("owner_queue", REPO_ROOT / "tools/owner_queue.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def records(q: ModuleType) -> tuple[dict[str, Any], list[dict[str, Any]], bytes, str]:
    return (
        q.load_data((q.STATUS / q.SNAP).read_bytes()),
        q.load_data((q.STATUS / q.HISTORY).read_bytes()),
        (q.ROOT / q.LEDGER).read_bytes(),
        (q.ROOT / "docs/AUTONOMOUS_PHASES.md").read_text(encoding="utf8"),
    )


@pytest.mark.negative
def test_later_success_cannot_replace_the_original_failure(queue: ModuleType) -> None:
    snapshot, history, raw, schedule = records(queue)
    snapshot["dictionary"] = "0f3997c4408c100d00dc6de90ea6a595bdb2fa2b"
    with pytest.raises(ValueError, match="R-MD-109 failure identity drift"):
        queue.dashboard(snapshot, history, raw, schedule)
    with pytest.raises(ValueError, match="R-MD-109 failure identity drift"):
        queue.verify_history(REPO_ROOT, snapshot, history)


def test_owner_projection_is_current(queue: ModuleType) -> None:
    queue.generate(REPO_ROOT)
    s, h, raw, plan = records(queue)
    result = queue.dashboard(s, h, raw, plan)
    assert len(result) == 7 and result == queue.dashboard(s, h, raw, plan)
    exported = list(csv.DictReader(io.StringIO(result["ACCEPTANCE_QUEUE.csv"])))
    assert len({r["requirement_id"] for r in exported}) == len(exported) == 461
    governed = [r for r in exported if r["category"] in queue.ACTIVE]
    assert len(governed) == 339
    assert sum(r["category"] == "implementation requirement" for r in governed) == 147
    assert sum(r["category"] == "acceptance/control requirement" for r in governed) == 192
    grouped = {
        k: {r["requirement_id"] for r in governed if r["classification"] == k}
        for k in (queue.PENDING, queue.INTEGRATED)
    }
    assert grouped[queue.PENDING] == set(s["pending"]["ids"])
    assert grouped[queue.INTEGRATED] == set(s["accepted"])
    assert not grouped[queue.PENDING] & grouped[queue.INTEGRATED]
    assert len(grouped[queue.INTEGRATED] | grouped[queue.PENDING]) >= 46
    assert "91/92" in result["OWNER_ACTIONS.md"]
    assert all(
        r["classification"] != queue.READY for r in exported if r["owner_block"] or r["scientific"]
    )


@pytest.mark.parametrize("attack", ["duplicate", "stale", "category", "secondary", "count"])
def test_inconsistent_sources_rejected(queue: ModuleType, attack: str) -> None:
    s, h, raw, plan = records(queue)
    items = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    active = [r for r in items if r["unit_category"] in queue.ACTIVE]
    if attack == "duplicate":
        active[0]["requirement_id"] = active[1]["requirement_id"]
    if attack == "stale":
        active[0]["acceptance_criteria"] += " altered"
    if attack == "category":
        active[0]["unit_category"] = "table header"
    if attack == "secondary":
        next(r for r in active if r["requirement_status"] == "accepted complete")[
            "current_reconciliation_state"
        ] = "partial"
    if attack == "count":
        items.pop()
    data = io.StringIO()
    writer = csv.DictWriter(data, list(items[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(items)
    changed = data.getvalue().encode()
    if attack != "stale":
        s["ledger_sha256"] = queue.sha(changed)
    with pytest.raises(ValueError):
        queue.dashboard(s, h, changed, plan)


@pytest.mark.parametrize(
    "attack", ["overlap", "double", "base", "head", "control", "unrelated", "unknown", "historical"]
)
def test_bad_observations_rejected(queue: ModuleType, attack: str) -> None:
    s, h, raw, plan = records(queue)
    if attack == "overlap":
        s["pending"]["ids"].append(s["accepted"][0])
    if attack == "double":
        s["accepted"].append(s["accepted"][0])
    if attack == "base":
        s["pending"]["main"] = "ab" * 20
    if attack == "head":
        s["pending"]["head"] = "cd" * 20
    if attack == "control":
        s["controls"][0]["state"] = "Activated"
    if attack == "unrelated":
        s["technical"]["R-MD-084"] = h[0]["head"]
    if attack == "unknown":
        s["campaigns"][0]["advanced"].append("R-XX-999")
    if attack == "historical":
        h.append(copy.deepcopy(h[0]))
    with pytest.raises(ValueError):
        queue.dashboard(s, h, raw, plan)


def test_packages_need_bound_reviews(queue: ModuleType) -> None:
    s, h, raw, plan = records(queue)
    key = "R-EC-099"
    c = next(r for r in s["campaigns"] if r["head"] == s["technical"][key])
    row = queue.source(raw)[key]
    binding = {k: c[k] for k in ("head", "base", "tree")}
    binding.update(id=key, criterion_sha256=queue.evidence_hash(key, row))
    proofs = {
        role: dict(
            binding, role=role, issuer=role, disposition="pass", digest=queue.sha(role.encode())
        )
        for role in ("validation", "behavior", "compatibility")
    }
    package = dict(
        binding,
        package="Fixture group",
        capability="Fixture only",
        positive="admission",
        negative="denial",
        compatibility="prior outputs",
        evidence="fixture",
        limitations="fixture only",
        accept="retain scope",
        defer="continue review",
        rationale="synthetic test",
        proofs=proofs,
        evidence_sha256=c["digest"],
        outstanding=[],
    )
    s["recommendations"] = [package]
    with pytest.raises(ValueError):
        queue.dashboard(s, h, raw, plan)
    c["verified_scope"] = copy.deepcopy(list(proofs.values()))
    assert "Fixture group" in queue.dashboard(s, h, raw, plan)["ACCEPTANCE_QUEUE.md"]
    for field in (
        "criterion_sha256",
        "tree",
        "base",
        "head",
        "evidence_sha256",
        "negative",
        "limitations",
    ):
        old = package[field]
        package[field] = ""
        with pytest.raises(ValueError):
            queue.dashboard(s, h, raw, plan)
        package[field] = old
    s["recommendations"].append(copy.deepcopy(package))
    with pytest.raises(ValueError):
        queue.dashboard(s, h, raw, plan)
    s["recommendations"].pop()
    for field in ("issuer", "digest", "role", "head", "base", "tree", "id", "disposition"):
        old = proofs["behavior"][field]
        proofs["behavior"][field] = "wrong"
        with pytest.raises(ValueError):
            queue.dashboard(s, h, raw, plan)
        proofs["behavior"][field] = old


def test_no_duplicate_json_or_spreadsheet_command(queue: ModuleType) -> None:
    with pytest.raises(ValueError):
        queue.load_data(b'{"stage":1,"stage":4}')
    with pytest.raises(ValueError):
        queue.csv_view([{"criterion": " =unsafe"}])


def test_dual_status_decision_and_history(queue: ModuleType) -> None:
    s, h, raw, plan = records(queue)
    rows, ready = queue.reconcile(s, h, raw, plan)
    by_id = {r["requirement_id"]: r for r in rows}
    assert not by_id["R-MD-084"]["owner_block"]
    assert by_id["R-MD-084"]["formal_ledger_state"] == "partial"
    assert by_id["R-MD-109"]["owner_block"]
    assert {"R-MD-076", "R-MD-079"} <= {k for k, r in ready.items() if not r["qualified"]}
    assert {"R-EC-095", "R-MD-086", "R-MD-093"} <= {k for k, r in ready.items() if r["qualified"]}
    report = queue.dashboard(s, h, raw, plan)["OWNER_ACTIONS.md"]
    for substance in (
        "Interpretation approved",
        "Decide each qualified criterion separately",
        "Retrospective",
        "original 19 inaccessible receipts",
        "R-MD-097",
        "91/92",
        "92/92",
        "93/93",
    ):
        assert substance in report


@pytest.mark.parametrize(
    "case",
    [
        "raw",
        "decision",
        "owner",
        "qualification",
        "basis",
        "scope",
        "limitations",
        "assessment",
        "issuer",
        "preview",
        "base",
        "receipt",
        "pull",
        "superseded",
    ],
)
def test_decision_and_revision_drift_rejected(queue: ModuleType, case: str) -> None:
    s, h, raw, plan = records(queue)
    item = next(x for x in s["recommendations"] if x["id"] == "R-MD-086")
    revision = next(x for x in s["campaigns"] if x["pr"] == 51)
    match case:
        case "raw":
            s["interpretations"]["R-MD-084"]["authority"] = "raw"
        case "decision":
            del s["interpretations"]
        case "owner":
            s["owner_blocks"]["R-MD-084"] = "ask again"
        case "qualification":
            item["qualified"] = False
        case "basis":
            s["assessment"]["basis"] = "fresh approval"
        case "scope":
            item["proofs"]["compatibility"]["source_disposition"] = "unbounded"
        case "limitations":
            item["limitations"] = "removed"
        case "assessment":
            item["assessment_sha256"] = "a" * 64
        case "issuer":
            item["proofs"]["behavior"]["issuer"] = item["proofs"]["compatibility"]["issuer"]
        case "preview":
            revision["preview"]["tree"] = "a" * 40
        case "base":
            revision["preview"]["base"] = "de" * 20
        case "receipt":
            revision["evidence_digests"][0] = "f" * 64
        case "pull":
            s["campaigns"].remove(revision)
        case "superseded":
            prior = next(x for x in s["campaigns"] if "superseded_by" in x)
            prior["superseded_by"] = prior["head"]
    with pytest.raises(ValueError):
        queue.dashboard(s, h, raw, plan)


@pytest.mark.parametrize("merged", [0, 1, 2])
def test_status_tracks_stack_retarget_and_integration(queue: ModuleType, merged: int) -> None:
    s, h, raw, plan = records(queue)
    original = s["main"]
    # Exercise each transition from known tree and source records without
    # claiming that a hypothetical merge is in the Git history.
    prs = [r for r in s["open_prs"] if r["number"] not in (49, 51)]
    parent = original
    for index, number in enumerate((49, 51)):
        item = next(c for c in s["campaigns"] if c["pr"] == number)
        item.pop("merge", None)
        item["base"] = parent
        item["preview"].update(base=parent, tree=item["tree"])
        if index < merged:
            if "review_hashes" not in item:
                reviews = {role: queue.sha(role.encode()) for role in ("behavior", "compatibility")}
                item["review_hashes"] = reviews
                item["evidence_digests"].extend(reviews.values())
                item["digest"] = queue.record_hash(item["evidence_digests"])
            item["merge"] = parent = ("ab" if number == 49 else "cd") * 20
            s["main"] = parent
            s["pending"].update(head=parent, main=parent)
        else:
            prs.append(
                dict(
                    number=number,
                    head=item["head"],
                    base=parent,
                    title="Conditional",
                    draft=True,
                    checks="Pending",
                )
            )
            parent = item["head"]
    s["open_prs"] = prs
    views = queue.dashboard(s, h, raw, plan)
    narrative = views["INTEGRATION_STATUS.md"]
    label = queue.link(51) + " depends on " + queue.link(49)
    assert (label in narrative) == (merged == 0)
    assert ("engineering sequence is integrated." in narrative) == (merged == 2)
    assert (queue.link(51) + " targets integrated main " in narrative) == (merged == 1)
    s["campaigns"] = [r for r in s["campaigns"] if r["pr"] != 51]
    with pytest.raises(ValueError):
        queue.dashboard(s, h, raw, plan)


def test_only_reviewed_links_survive_an_engineering_ledger_update(queue: ModuleType) -> None:
    s, _, raw, _ = records(queue)
    # Alter only an unaccepted row's implementation note, outside the clarification.
    entries = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
    row = next(r for r in entries if r["requirement_id"] == "R-MD-084")
    row["implementation_and_acceptance_evidence"] += " Additional diagnostic."
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(row), lineterminator="\n")
    writer.writeheader()
    writer.writerows(entries)
    later = buf.getvalue().encode()
    prior = queue.before_clarification(later)
    assert prior != later
    s["main"] = "fa" * 20
    s["ledger_sha256"] = queue.sha(prior)
    queue.verify_view(s, later)
    with pytest.raises(ValueError):
        queue.verify_view(s, prior)
    with pytest.raises(ValueError):
        queue.verify_view(
            s,
            later.replace(
                b"specified scenario or condition cannot release",
                b"specified condition cannot release",
            ),
        )
    with pytest.raises(ValueError):
        queue.verify_view(s, later.replace(b"test_definition_events.py", b"test_unrelated.py"))
    with pytest.raises(ValueError):
        queue.verify_view(s, later + b"\n")


def test_clarification_survives_later_main(queue: ModuleType) -> None:
    s, _, raw, _ = records(queue)
    certificate = copy.deepcopy(s["clarification"])
    queue.verify_view(s, raw)
    # The correction can integrate as a projection. Its private source
    # revision never needs to be descended from the later main.
    s["main"] = "ac" * 20
    s["ledger_sha256"] = queue.sha(raw)
    queue.verify_view(s, raw)
    current = raw + b"\n"
    assert current != raw
    s["ledger_sha256"] = queue.sha(current)
    queue.verify_view(s, current)
    assert s["clarification"] == certificate
    with pytest.raises(ValueError):
        queue.verify_view(s, raw)


@pytest.mark.negative
@pytest.mark.parametrize(
    "change", ["source", "main", "ledger_sha256", "base_ledger_sha256", "focused", "logs"]
)
def test_clarification_receipt_drift(queue: ModuleType, change: str) -> None:
    s, _, raw, _ = records(queue)
    s["clarification"][change] = 0 if change == "focused" else "ab" * 32
    with pytest.raises(ValueError):
        queue.verify_view(s, raw)


@pytest.mark.negative
def test_an_older_roster_is_not_an_integrated_acceptance(queue: ModuleType) -> None:
    s, _, raw, _ = records(queue)
    rows = queue.source(raw)
    queue.verify_main_roster(s, rows)
    for key in s["accepted"][-14:]:
        rows[key]["requirement_status"] = "partial"
    with pytest.raises(ValueError, match="differs from main"):
        queue.verify_main_roster(s, rows)


@pytest.mark.parametrize(
    "attack",
    [
        "digest",
        "missing",
        "earlier-head",
        "earlier-preview",
        "other-pr",
        "cross-link",
        "stale-claim",
        "receipt",
        "same-review",
        "role",
        "duplicate",
        "absent-chain",
    ],
)
def test_retained_campaign_evidence_is_not_a_current_disposition(
    queue: ModuleType, attack: str
) -> None:
    s, h, raw, plan = records(queue)
    current = next(c for c in s["campaigns"] if c["pr"] == 51)
    prior = next(c for c in s["campaigns"] if c.get("superseded_by") == current["head"])
    passive = next(c for c in s["campaigns"] if c["pr"] == 49)
    match attack:
        case "digest":
            prior["evidence_digests"].reverse()
        case "missing":
            del prior["evidence_digests"]
        case "earlier-head":
            prior["preview"]["head"] = current["head"]
        case "earlier-preview":
            prior["preview"]["commit"] = current["preview"]["commit"]
        case "other-pr":
            prior["source"] = passive["source"]
        case "cross-link":
            prior["superseded_by"] = passive["head"]
        case "stale-claim":
            s["technical"]["R-EC-099"] = prior["head"]
        case "receipt":
            passive["review_hashes"]["behavior"] = current["evidence_digests"][0]
        case "same-review":
            passive["review_hashes"]["compatibility"] = passive["review_hashes"]["behavior"]
        case "role":
            passive["review_hashes"]["validation"] = passive["review_hashes"].pop("behavior")
        case "duplicate":
            current["evidence_digests"].append(current["evidence_digests"][0])
            current["digest"] = queue.record_hash(current["evidence_digests"])
        case "absent-chain":
            del prior["superseded_by"]
    with pytest.raises(ValueError):
        queue.dashboard(s, h, raw, plan)


@pytest.mark.negative
@pytest.mark.parametrize("key", ["R-MD-076", "R-MD-086"])
@pytest.mark.parametrize("rewrite", [False, True])
def test_retrospective_judgments_cannot_be_dropped_or_reissued(
    queue: ModuleType, key: str, rewrite: bool
) -> None:
    s, h, raw, plan = records(queue)
    item = next(x for x in s["recommendations"] if x["id"] == key)
    campaign = next(c for c in h if c["head"] == item["head"])
    item["qualified"] = False
    item["package"] = "Routine · unrestricted"
    item["limitations"] = "Changed after review"
    if rewrite:
        campaign["judgments"][key] = queue.record_hash(item)
    else:
        del campaign["judgments"]
    with pytest.raises(ValueError, match="retrospective evidence"):
        queue.dashboard(s, h, raw, plan)


@pytest.mark.negative
@pytest.mark.parametrize("key", ["R-MD-086", "R-EC-099"])
def test_historical_reviews_cannot_be_reassigned(queue: ModuleType, key: str) -> None:
    s, h, raw, _ = records(queue)
    row = queue.source(raw)[key]
    campaign = next(c for c in h if c["head"].startswith("e8894df0"))
    if key not in campaign["advanced"]:
        campaign["advanced"].append(key)
    item = next(x for x in s["recommendations"] if x["id"] == "R-MD-086")
    binding = {k: campaign[k] for k in ("head", "tree", "base")}
    binding.update(id=key, criterion_sha256=queue.evidence_hash(key, row))
    item.update(
        binding,
        qualified=False,
        package="Routine · unrestricted",
        evidence_sha256=campaign["digest"],
    )
    for proof in item["proofs"].values():
        proof.update(binding)
    campaign["verified_scope"] = copy.deepcopy(list(item["proofs"].values()))
    s["technical"][key] = campaign["head"]
    s["recommendations"] = [item]
    with pytest.raises(ValueError, match="reassigned"):
        queue.verify_recommendations(s, {key: row}, {c["head"]: c for c in h}, set())


@pytest.mark.negative
def test_integrated_decision_must_keep_its_exact_roster(queue: ModuleType) -> None:
    s, h, raw, plan = records(queue)
    campaign = next(c for c in s["campaigns"] if c["pr"] == 48)
    approved = campaign["advanced"]
    assert "R-MD-007" in s["accepted"] and "R-MD-007" not in approved
    approved[approved.index("R-MD-082")] = "R-MD-007"
    approved.sort()
    assert len(approved) == 14 and set(approved) <= set(s["accepted"])
    with pytest.raises(ValueError, match="integrated decisions"):
        queue.dashboard(s, h, raw, plan)


def test_two_ledger_parents_reconstruct_only_the_reviewed_delta(
    queue: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, _, clarified, _ = records(queue)
    original = queue.before_clarification(clarified)

    def advance(raw: bytes) -> bytes:
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
        changed = 0
        for row in rows:
            if (
                changed < 69
                and row["unit_category"] in queue.ACTIVE
                and row["requirement_status"] != "accepted complete"
                and row["requirement_id"] not in ("R-MD-084", "R-MD-109", "R-MD-097")
            ):
                row["remaining_behavior"] += " Additional diagnostic."
                changed += 1
        assert changed == 69
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        return buf.getvalue().encode()

    prior, joined = advance(original), advance(clarified)
    with pytest.raises(ValueError, match="unreviewed inputs"):
        queue.engineering_join(original, clarified, prior)
    with pytest.raises(ValueError, match="stale ledger"):
        queue.verify_view(s, joined)
    # Exercise the projection on synthetic data with independent fixture pins.
    monkeypatch.setattr(queue, "_JOIN", tuple(map(queue.sha, (original, clarified, prior, joined))))
    s["ledger_sha256"] = queue.sha(original)
    assert queue.engineering_join(original, clarified, prior) == joined
    queue.verify_view(s, joined)
    for idx in range(3):
        versions = [original, clarified, prior]
        versions[idx] += b" "
        with pytest.raises(ValueError, match="unreviewed inputs"):
            queue.engineering_join(*versions)
    with pytest.raises(ValueError, match="stale ledger"):
        queue.verify_view(s, joined.replace(b"Additional diagnostic.", b"Changed evidence.", 1))
