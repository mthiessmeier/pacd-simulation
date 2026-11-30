"""Predeclared debugging retries preserve their own slot and their original failed evidence."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace
from pydantic import ValidationError

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import write_manifest

from .test_approval_burden import Command
from .test_comparison_plan import example
from .test_paired_coordination import launch as launch_paired
from .test_paired_coordination import paired_plan


def _plan(ws: IsolatedWorkspace, size: int = 3) -> tuple[ComparisonPlan, list[str]]:
    data = example(ws)
    data["format"] = "pacd-development-comparison-plan-v3"
    items = data["attempts"][:size]
    for index, item in enumerate(items[1:]):
        item["retry_of"] = items[index]["attempt_id"]
    data["attempts"] = items
    plan = ComparisonPlan.model_validate(data)
    path = ws.root / "retry-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    return plan, ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]


def _fail(ws: IsolatedWorkspace, plan: ComparisonPlan, index: int, error: Exception) -> Path:
    attempt = plan.attempts[index]
    owned = harness._create_invocation_ownership(
        ws.output_root, ws.root, attempt.seed, invocation_id=attempt.invocation_id, plan=plan
    )
    harness._retain_interrupted_evidence(ws.root, owned, error)
    return owned.final_run_dir


def _member_hashes(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


@pytest.mark.scenario
def test_retry_preserves_failed_parent_and_sibling_denominator(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    first, second, third = plan.attempts
    retry = ["diagnostic", *args, "--invocation-id", second.invocation_id]
    command(*retry, code=2)
    assert not (ws.root / "var/invocations" / second.invocation_id).exists()
    assert command("metrics", *args)["attempts"][1]["exclusion_stage"] == "allocation"
    original = _fail(ws, plan, 0, RuntimeError("controlled interruption"))
    prior = _member_hashes(original)
    assert (
        command("metrics", *args)["attempts"][0]["exclusion_stage"] == "retained_terminal_failure"
    )
    completion = command(*retry)
    report = command("metrics", *args)
    before = report["attempts"]
    assert report["format"] == "pacd-development-comparison-metrics-v3"
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    assert report["completion_fraction"] == {
        "numerator": 1,
        "denominator": 3,
        "value": 1 / 3,
        "unit": "fraction_of_registered_attempts",
    }
    assert [row["status"] for row in before] == ["FAILED", "COMPLETED", "INCOMPLETE"]
    assert before[0]["metrics"] is None and before[1]["metrics"] and before[2]["metrics"] is None
    proof = before[1]["retry_parent_evidence"]
    marker = ws.root / "var/invocations" / first.invocation_id / "ownership.json"
    assert proof == {
        "attempt_id": first.attempt_id,
        "invocation_id": first.invocation_id,
        "run_id": original.name,
        "status": "FAILED",
        "error_type": "RuntimeError",
        "status_sha256": prior["status.json"],
        "failure_manifest_sha256": prior.get("manifest.json"),
        "ownership_sha256": hashlib.sha256(marker.read_bytes()).hexdigest(),
    }
    child_marker = json.loads(
        (marker.parent.parent / second.invocation_id / "ownership.json").read_bytes()
    )
    assert child_marker["ownership_version"] == "1.2" and child_marker[
        "retry_parent_sha256"
    ] == canonical_sha256(proof)
    assert command("verify", completion["run_dir"])["valid"]
    occupied = command(*retry, code=1)
    assert "already occupies" in occupied["reason"]
    command("diagnostic", *args, "--invocation-id", third.invocation_id, code=2)
    assert not (ws.root / "var/invocations" / third.invocation_id).exists()
    assert prior == _member_hashes(original)
    status = original / "status.json"
    data = json.loads(status.read_bytes())
    data["error_type"] = "DiagnosticTimeoutError"
    status.write_bytes(canonical_json_bytes(data))
    changed = command("metrics", *args)
    assert changed["completion_fraction"]["denominator"] == 3
    assert (
        changed["attempts"][1]["status"] == "INVALID" and changed["attempts"][1]["metrics"] is None
    )
    assert changed["attempts"][1]["exclusion_stage"] == "binding"
    assert changed["attempts"][1]["retained_status"] == "COMPLETED"


@pytest.mark.reproducibility
def test_retry_chain_attests_each_generation_and_preserves_failures(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    a = _fail(ws, plan, 0, harness.DiagnosticTimeoutError("bounded test"))
    b = _fail(ws, plan, 1, RuntimeError("second failed attempt"))
    before = (_member_hashes(a), _member_hashes(b))
    command("diagnostic", *args, "--invocation-id", plan.attempts[2].invocation_id)
    table = command("metrics", *args)
    assert [r["status"] for r in table["attempts"]] == ["TIMED_OUT", "FAILED", "COMPLETED"]
    assert [r["retry_parent_evidence"]["run_id"] for r in table["attempts"][1:]] == [a.name, b.name]
    assert (_member_hashes(a), _member_hashes(b)) == before
    (a / "status.json").write_bytes(b"{}")
    duplicate = command(
        "diagnostic", *args, "--invocation-id", plan.attempts[2].invocation_id, code=1
    )
    assert "already occupies" in duplicate["reason"]
    unreceipted = command(
        "diagnostic", *args, "--invocation-id", plan.attempts[1].invocation_id, code=1
    )
    assert "existing invocation ownership" in unreceipted["reason"]
    damaged = command("metrics", *args)
    assert damaged["completion_fraction"]["denominator"] == 3 and damaged["observed_counts"] is None
    assert all(r["metrics"] is None for r in damaged["attempts"])


@pytest.mark.scenario
def test_retry_binds_late_failed_manifest_and_prioritizes_an_occupied_receipt(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    plan, _ = _plan(ws)
    data = plan.model_dump(mode="json")
    parent, occupied, fresh = data["attempts"]
    fresh["retry_of"] = parent["attempt_id"]
    plan = ComparisonPlan.model_validate(data)
    path = ws.root / "sibling-retries.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = ["--plan", str(path), "--plan-sha256", hashlib.sha256(path.read_bytes()).hexdigest()]

    def late_failure(
        run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
    ) -> Path:
        write_manifest(run_dir, manifest, workspace_root=workspace_root)
        raise RuntimeError("controlled failure after manifest creation")

    with monkeypatch.context() as context:
        context.setattr(harness, "write_manifest", late_failure)
        command("diagnostic", *args, "--invocation-id", parent["invocation_id"], code=1)
    failed = command("metrics", *args)["attempts"][0]
    manifest_path = ws.output_root / failed["run_id"] / "manifest.json"
    retained = manifest_path.read_bytes()
    assert json.loads(retained)["completion_status"] == "FAILED"
    command("diagnostic", *args, "--invocation-id", occupied["invocation_id"])
    table = command("metrics", *args)
    assert table["attempts"][1]["retry_parent_evidence"]["failure_manifest_sha256"] == (
        hashlib.sha256(retained).hexdigest()
    )
    assert manifest_path.read_bytes() == retained
    manifest_path.write_bytes(b"{}")
    duplicate = command("diagnostic", *args, "--invocation-id", occupied["invocation_id"], code=1)
    assert "already occupies" in duplicate["reason"]
    new = command("diagnostic", *args, "--invocation-id", fresh["invocation_id"], code=2)
    assert "Retry parent evidence unavailable" in new["reason"]
    assert not (ws.root / "var/invocations" / fresh["invocation_id"]).exists()


@pytest.mark.scenario
@pytest.mark.parametrize("version", [1, 2])
def test_legacy_plan_cannot_accept_an_unreceipted_retry_marker(
    isolated_workspace: IsolatedWorkspace, command: Command, version: int
) -> None:
    ws = isolated_workspace
    data = example(ws) if version == 1 else paired_plan(ws)
    plan = ComparisonPlan.model_validate(data)
    path = ws.root / "legacy-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    _fail(ws, plan, 0, RuntimeError("legacy failure"))
    assert command("metrics", *args)["attempts"][0]["status"] == "FAILED"
    marker = ws.root / "var/invocations" / plan.attempts[0].invocation_id / "ownership.json"
    original = json.loads(marker.read_bytes())
    marker.write_bytes(
        canonical_json_bytes(
            original | {"ownership_version": "1.2", "retry_parent_sha256": "c" * 64}
        )
    )
    result = command("metrics", *args)
    assert result["attempts"][0]["status"] == "INVALID"
    assert result["attempts"][0]["reason"] == "invalid_invocation_evidence"
    assert result["observed_counts"] is None


@pytest.mark.scenario
def test_invalid_completion_and_unallocated_slot_remain_distinct(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    first = _fail(ws, plan, 0, RuntimeError("original failure"))
    prior = _member_hashes(first)
    result = command("diagnostic", *args, "--invocation-id", plan.attempts[1].invocation_id)
    # Damage only the newly created child's evidence, preserving its receipt and the parent.
    (Path(result["run_dir"]) / "derived/episode_summary.csv").write_bytes(b"unreadable summary")
    report = command("metrics", *args)
    assert report["completion_fraction"]["denominator"] == 3 and report["observed_counts"] is None
    assert [(r["status"], r["exclusion_stage"]) for r in report["attempts"]] == [
        ("FAILED", "retained_terminal_failure"),
        ("INVALID", "terminal_verification"),
        ("INCOMPLETE", "allocation"),
    ]
    assert prior == _member_hashes(first)


@pytest.mark.scenario
def test_foreign_plan_cannot_supply_an_original_or_retry(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws, 2)
    for attempt in plan.attempts:
        result = command(
            "diagnostic",
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
            "--invocation-id",
            attempt.invocation_id,
        )
        assert command("verify", result["run_dir"])["valid"]
    report = command("metrics", *args)
    assert report["completion_fraction"]["denominator"] == 2 and report["observed_counts"] is None
    assert [
        (row["retained_status"], row["status"], row["exclusion_stage"])
        for row in report["attempts"]
    ] == [("COMPLETED", "INVALID", "binding")] * 2


@pytest.mark.scenario
def test_failed_launch_and_successful_retry_use_two_distinct_slots(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws, 2)

    def interrupt(*args: object, **kwargs: object) -> None:
        raise RuntimeError("controlled post-allocation interruption")

    with monkeypatch.context() as context:
        context.setattr(harness, "_run_diagnostic_worker", interrupt)
        command("diagnostic", *args, "--invocation-id", plan.attempts[0].invocation_id, code=1)
    first_report = command("metrics", *args)["attempts"]
    assert [r["status"] for r in first_report] == ["FAILED", "INCOMPLETE"]
    root = ws.output_root / first_report[0]["run_id"]
    retained = _member_hashes(root)
    command("diagnostic", *args, "--invocation-id", plan.attempts[1].invocation_id)
    result = command("metrics", *args)
    assert result["completion_fraction"] == {
        "numerator": 1,
        "denominator": 2,
        "value": 0.5,
        "unit": "fraction_of_registered_attempts",
    }
    assert [r["status"] for r in result["attempts"]] == ["FAILED", "COMPLETED"]
    assert len({r["run_id"] for r in result["attempts"]}) == 2 and retained == _member_hashes(root)


@pytest.mark.scenario
def test_v3_preserves_complete_paired_enrollment(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = paired_plan(ws)
    plan["format"] = "pacd-development-comparison-plan-v3"
    plan["attempts"] = plan["attempts"][:2]
    parsed = ComparisonPlan.model_validate(plan)
    path = ws.root / "paired.json"
    path.write_bytes(canonical_json_bytes(parsed))
    pin = canonical_sha256(parsed)
    for row in plan["attempts"]:
        launch_paired(ws, command, path, pin, row)
    report = command("metrics", "--plan", str(path), "--plan-sha256", pin)
    assert (
        report["format"] == "pacd-development-comparison-metrics-v3"
        and "paired_coordination" in report
    )
    assert report["completion_fraction"]["value"] == 1
    assert all(
        row["retry_parent_evidence"] is None and row["exclusion_stage"] is None
        for row in report["attempts"]
    )


@pytest.mark.scenario
def test_v3_needs_pin_and_cannot_cross_or_cycle_cells(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    command("metrics", *args[:2], code=2)

    def validate(change: dict[str, Any], index: int = 1, version: str = plan.format) -> None:
        data = plan.model_dump(mode="json")
        data["format"] = version
        data["attempts"][index].update(change)
        with pytest.raises(ValidationError):
            ComparisonPlan.model_validate(data)

    validate({"retry_of": None})
    validate({"retry_of": plan.attempts[1].attempt_id})
    validate({"retry_of": plan.attempts[-1].attempt_id})
    validate({"retry_of": "absent"})
    validate({"cell_id": "foreign"})
    validate({"seed": 0})
    validate({"comparison_mode": "system_level"})
    for version in ("pacd-development-comparison-plan-v1", "pacd-development-comparison-plan-v2"):
        validate({}, version=version)
    invalid = plan.model_copy(
        update={
            "attempts": (
                plan.attempts[0].model_copy(update={"retry_of": plan.attempts[0].attempt_id}),
                *plan.attempts[1:],
            )
        }
    )
    with pytest.raises(ValidationError):
        harness._create_invocation_ownership(
            ws.output_root,
            ws.root,
            424242,
            invocation_id=plan.attempts[0].invocation_id,
            plan=invalid,
        )
    assert not (ws.root / "var/invocations").exists()
