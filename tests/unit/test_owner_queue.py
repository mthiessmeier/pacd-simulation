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
def queue() -> ModuleType:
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
