"""Matched dedicated-worker deadlines preserve each timeout, successful retry and limit."""

import json
import multiprocessing
import time
from multiprocessing.connection import Connection
from pathlib import Path

import pytest
from conftest import IsolatedWorkspace
from pydantic import ValidationError

from pacd_sim import cli
from pacd_sim.comparison import ComparisonPlan
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.receipts import valid_ownership_shape

from .test_approval_burden import Command
from .test_paired_coordination import launch, paired_plan


def _fixture_worker(sender: Connection, request: harness._DiagnosticRequest) -> None:
    # Windows spawn starts a fresh interpreter. Install the same hermetic checkout and
    # workspace identity used by the parent fixture before entering the real worker.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(harness, "default_workspace_root", lambda: Path(request.workspace_root))
        patch.setattr(
            harness, "__file__", str(Path(request.repo_root) / "src/pacd_sim/harness/run.py")
        )
        if request.ownership.retry_parent_sha256 is None:
            (request.ownership.staging_dir / "worker-started.txt").write_text(
                request.ownership.invocation_id
            )
            time.sleep(120)
        harness._diagnostic_process_entry(sender, request)


@pytest.mark.scenario
def test_matched_worker_timeout_and_retry(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    data = paired_plan(ws)
    data["format"] = "pacd-development-comparison-plan-v3"
    rows = data["attempts"][:4]
    data["attempts"] = rows
    for child, parent in zip(rows[2:], rows[:2], strict=True):
        child["retry_of"] = parent["attempt_id"]
    policy = {
        "profile": "dedicated_spawn_v1",
        "start_method": "spawn",
        "wall_seconds": 10,
        "terminate_grace_seconds": 5,
        "kill_grace_seconds": 5,
    }
    data["worker_policy"] = policy
    plan = ComparisonPlan.model_validate(data)
    pin = canonical_sha256(plan)
    path = ws.root / "matched-timeout-retry.json"
    path.write_bytes(canonical_json_bytes(plan))
    read = ["metrics", "--plan", str(path), "--plan-sha256", pin]
    assert all(r["allocated_worker_policy_sha256"] is None for r in command(*read)["attempts"])
    # The ordinary hermetic shortcut cannot claim dedicated-worker limits.
    assert "dedicated" in launch(ws, command, path, pin, rows[0], code=2)["reason"]
    assert not (ws.root / "var/invocations").exists()
    monkeypatch.setattr(cli, "run_diagnostic", harness.run_diagnostic)
    monkeypatch.setattr(harness, "_diagnostic_process_entry", _fixture_worker)
    parent_files = {}
    for row in rows[:2]:
        timeout = launch(ws, command, path, pin, row, code=1)
        assert "runtime boundary" in timeout["reason"]
    before = command(*read)
    for row in before["attempts"][:2]:
        run = ws.output_root / row["run_id"]
        assert (run / "worker-started.txt").read_text() == row["invocation_id"]
        assert row["status"] == "TIMED_OUT" and row["metrics"] is None
        parent_files[run / "status.json"] = (run / "status.json").read_bytes()
    for row in rows[2:]:
        launch(ws, command, path, pin, row)
    result = command(*read)
    assert result["declared_worker_policy"] == policy
    assert result["declared_worker_policy_sha256"] == canonical_sha256(policy)
    assert result["completion_fraction"]["denominator"] == 4
    assert [r["status"] for r in result["attempts"]] == [
        "TIMED_OUT",
        "TIMED_OUT",
        "COMPLETED",
        "COMPLETED",
    ]
    assert len({r["invocation_id"] for r in result["attempts"]}) == 4
    for row, original in zip(result["attempts"][2:], rows[:2], strict=True):
        assert row["retry_parent_evidence"]["invocation_id"] == original["invocation_id"]
        assert row["retry_parent_evidence"]["status"] == "TIMED_OUT"
    for row in result["attempts"]:
        assert row["allocated_worker_policy_sha256"] == canonical_sha256(policy)
        marker = ws.root / "var/invocations" / row["invocation_id"] / "ownership.json"
        content = json.loads(marker.read_bytes())
        assert content["worker_policy"] == policy and content["ownership_version"] == "1.3"
    assert all(path.read_bytes() == raw for path, raw in parent_files.items())
    assert not any(p.name.startswith("pacd-diagnostic-") for p in multiprocessing.active_children())

    # A valid-looking deadline substituted into one failed parent's marker can no longer
    # support either that slot or its retry. The opposite arm remains independently observed.
    original_marker = ws.root / "var/invocations" / rows[0]["invocation_id"] / "ownership.json"
    value = json.loads(original_marker.read_bytes())
    value["worker_policy"]["wall_seconds"] = 11
    original_marker.write_bytes(canonical_json_bytes(value))
    changed = command(*read)
    assert [r["status"] for r in changed["attempts"]] == [
        "INVALID",
        "TIMED_OUT",
        "INVALID",
        "COMPLETED",
    ]
    assert changed["attempts"][0]["allocated_worker_policy_sha256"] is None
    assert changed["attempts"][2]["allocated_worker_policy_sha256"] is None
    for bad in (True, 0, 301, 5.0, "10"):
        value["worker_policy"]["wall_seconds"] = bad
        assert not valid_ownership_shape(value)
        with pytest.raises(ValidationError):
            ComparisonPlan.model_validate(data | {"worker_policy": value["worker_policy"]})
    with pytest.raises(ValidationError):
        ComparisonPlan.model_validate(data | {"worker_policy": None})
