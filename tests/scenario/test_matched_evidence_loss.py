"""Mirrored evidence loss keeps both arms and every declared comparison visible."""

import hashlib
import tempfile
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import RESOURCE_METRIC_FILE
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_paired_coordination import launch, paired_plan


def _pin(ws: IsolatedWorkspace, doc: dict[str, Any], name: str) -> tuple[Path, str]:
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / name
    path.write_bytes(canonical_json_bytes(plan))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path: Path, pin: str) -> list[str]:
    return [
        "metrics",
        "--plan",
        str(path),
        "--plan-sha256",
        pin,
        "--fairness-modes",
        "--paired-resources",
        "--terminal-evidence",
    ]


@contextmanager
def _loss(ws: IsolatedWorkspace, paths: list[Path], *, corrupt: bool = False) -> Iterator[None]:
    """Isolate task-created fixture files and restore their original directory entries."""
    held = Path(tempfile.mkdtemp(dir=ws.root / "var/tmp"))
    moved = {}
    try:
        for i, path in enumerate(paths):
            original = path.rename(held / str(i))
            moved[path] = original
            if corrupt:
                path.write_bytes(b"malformed synthetic sidecar")
        yield
    finally:
        for path, original in moved.items():
            if corrupt and path.exists():
                path.rename(original.with_suffix(".replacement"))
            assert not path.exists()
            original.rename(path)


def _denominators(report: dict[str, Any], verified: set[int]) -> None:
    """Compute eligibility from the selected fixture losses, independently of the report."""
    slots = report["attempts"]
    assert len(slots) == 6 and [s["attempt_id"] for s in slots] == [f"a{i}" for i in range(1, 7)]
    assert [s["invocation_id"] for s in slots] == [f"{i:032x}" for i in range(1, 7)]
    assert {i for i, slot in enumerate(slots) if slot["status"] == "COMPLETED"} == verified
    counts: Counter[str] = Counter()
    for i, row in enumerate(slots):
        assert row["terminal_evidence"]["completed_measurements_eligible"] is (i in verified)
        if i in verified:
            counts.update(row["metrics"]["counts"])
        else:
            assert row["metrics"] is row["metrics_sha256"] is None
            assert row["fairness_mode"]["verified_id"] is None
    assert report["observed_counts"] == (dict(counts) if verified else None)
    assert report["completion_fraction"]["denominator"] == 6
    assert report["completion_fraction"]["numerator"] == len(verified)
    fairness = report["fairness_modes"]
    controlled = fairness["modes"][0]
    assert controlled["mode"] == "controlled"
    assert controlled["registered_attempts"] == 6
    assert controlled["verified_attempts"] == len(verified)
    assert controlled["withheld_attempts"] == 6 - len(verified)
    assert controlled["observed_counts"] == report["observed_counts"]
    matched = {i for i in range(3) if {2 * i, 2 * i + 1} <= verified}
    view = report["paired_coordination"]
    assert view["matched_fraction"]["denominator"] == 3
    assert view["matched_fraction"]["numerator"] == len(matched)
    assert fairness["eligible_controlled_pairs"] == len(matched)
    assert len(view["pairs"]) == len(fairness["controlled_pairs"]) == 3
    for i, pair in enumerate(view["pairs"]):
        status = "matched" if i in matched else "partner_not_completed"
        assert pair["pair_id"] == f"p{i}" and pair["status"] == status
        assert fairness["controlled_pairs"][i] == {"pair_id": f"p{i}", "status": status}
        for j, role in enumerate(("coordinated", "independent")):
            index = 2 * i + j
            for key in ("attempt_id", "invocation_id", "status", "reason", "run_id"):
                assert pair[role][key] == slots[index][key]
            assert (pair[role]["decision_inputs_sha256"] is not None) is (index in verified)
            assert (pair["worker_resources"][role] is not None) is (index in verified)
        assert pair["independent_minus_coordinated"] == {
            "forwarded_referrals": 1 if i in matched else None,
            "unavailable_mission_ticks": 0 if i in matched else None,
        }
    for mean in view["mean_independent_minus_coordinated"].values():
        assert mean["denominator"] == len(matched)
        assert (mean["value"] is None) is (not matched)
    resources = view["worker_resource_denominators"]
    assert resources["enrolled_pairs"] == 3
    for key, totals in resources["endpoints"].items():
        # Shared-process diagnostic workers have no attributable clock or peak resource delta.
        n = len(matched) if key in {"offered_proposals", "observed_submission_opportunities"} else 0
        assert totals["observed_pairs"] == n and totals["unresolved_pairs"] == 3 - n
        assert (totals["sum_independent_minus_coordinated"] is None) is (n == 0)
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )


@pytest.mark.reproducibility
@pytest.mark.parametrize("version", [2, 3])
def test_mirrored_integrity_loss_keeps_fixed_attempt_pair_and_resource_denominators(
    isolated_workspace: IsolatedWorkspace, command: Command, version: int
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws, RESOURCE_METRIC_FILE)
    doc["format"] = f"pacd-development-comparison-plan-v{version}"
    path, pin = _pin(ws, doc, "matched.json")
    read = _read(path, pin)
    command("metrics", "--plan", str(path), code=2)
    runs = {}
    receipts = {}
    rows = doc["attempts"]
    for i in reversed(range(6)):
        result = launch(ws, command, path, pin, rows[i], metric_file=RESOURCE_METRIC_FILE)
        runs[i] = Path(result["run_dir"])
        receipts[i] = ws.root / "var/receipts" / (rows[i]["invocation_id"] + ".json")
    baseline = command(*read)
    assert baseline["format"] == f"pacd-development-comparison-metrics-v{version}"
    _denominators(baseline, set(range(6)))
    for indices, target, reason in (
        ((0, 3), "receipt", "completion_without_receipt"),
        ((1, 2), "receipt", "completion_without_receipt"),
        ((0, 1), "receipt", "completion_without_receipt"),
        ((2, 3), "seed_registry.json", "completion_verification_failed"),
        ((0, 1, 2, 3), "raw/events.parquet", "completion_verification_failed"),
        ((0, 1, 2, 3, 4, 5), "receipt", "completion_without_receipt"),
    ):
        files = [receipts[i] if target == "receipt" else runs[i] / target for i in indices]
        with _loss(ws, files, corrupt=target == "raw/events.parquet"):
            report = command(*read)
        _denominators(report, set(range(6)).difference(indices))
        for i, row in enumerate(report["attempts"]):
            if i in indices:
                assert row["status"] == "INVALID" and row["reason"] == reason
                if version == 3:
                    assert row["exclusion_stage"] == "terminal_verification"
                else:
                    assert "exclusion_stage" not in row
            else:
                assert row == baseline["attempts"][i]
        if 4 not in indices:
            assert (
                report["paired_coordination"]["pairs"][2]
                == baseline["paired_coordination"]["pairs"][2]
            )
    assert command(*read) == baseline
    assert hashlib.sha256(path.read_bytes()).hexdigest() == pin


@pytest.mark.negative
def test_v3_differentiates_all_observed_exclusion_stages_without_inferring_worker_location(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws, RESOURCE_METRIC_FILE)
    doc["format"] = "pacd-development-comparison-plan-v3"
    path, pin = _pin(ws, doc, "all-stages.json")
    read = _read(path, pin)
    rows = doc["attempts"]
    # Leave a1 unallocated. Only a4 belongs to a different pin with the same governed inputs.
    other = paired_plan(ws, RESOURCE_METRIC_FILE)
    other["format"] = doc["format"]
    for row in other["attempts"][2:4]:
        row["coordination_pair"]["pair_id"] = "other"
    foreign = _pin(ws, other, "foreign.json")
    runs = {}
    for i in (4, 3, 2, 1):
        allocation = foreign if i == 3 else (path, pin)
        result = launch(ws, command, *allocation, rows[i], metric_file=RESOURCE_METRIC_FILE)
        runs[i] = Path(result["run_dir"])
    assert command("verify", str(runs[3]))["valid"]
    with patch.object(harness, "summarize_raw_events", side_effect=RuntimeError("synthetic")):
        launch(ws, command, path, pin, rows[5], code=1, metric_file=RESOURCE_METRIC_FILE)
    initial = command(*read)
    _denominators(initial, {1, 2, 4})
    evidence = [
        runs[1],
        ws.root / "var/receipts" / (rows[1]["invocation_id"] + ".json"),
        ws.root / "var/receipts" / (rows[2]["invocation_id"] + ".json"),
        ws.root / "var/invocations" / rows[4]["invocation_id"] / "ownership.json",
    ]
    with _loss(ws, evidence):
        report = command(*read)
    _denominators(report, set())
    slots = report["attempts"]
    assert [(s["status"], s["reason"], s["exclusion_stage"]) for s in slots] == [
        ("INCOMPLETE", "no_registered_invocation_observed", "allocation"),
        ("INCOMPLETE", "owned_directory_missing", "retention"),
        ("INVALID", "completion_without_receipt", "terminal_verification"),
        ("INVALID", "plan_binding_mismatch", "binding"),
        ("INVALID", "receipt_without_ownership", "unresolved"),
        ("FAILED", "RuntimeError", "retained_terminal_failure"),
    ]
    assert slots[3]["retained_status"] == "COMPLETED"
    assert slots[3]["observed_plan_sha256"] == foreign[1] != pin
    assert all(s["terminal_evidence"]["completion_authority"] == "unestablished" for s in slots[:5])
    failed = slots[-1]["terminal_evidence"]
    assert failed["completion_authority"] == "owned_path_status_only"
    assert failed["failure_status_sha256"] and failed["raw_chain"] is None
    assert command(*read) == initial
