"""Distinguish raw-chain completion from each bound invocation's terminal authority."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from unittest.mock import patch

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import write_manifest

from .test_approval_burden import Command
from .test_comparison_plan import example
from .test_failed_prefix import _interrupt, _prefix_plan


@pytest.mark.reproducibility
@pytest.mark.parametrize("stop", ["late", "timeout", "prefix"])
def test_failed_or_interrupted_chain_never_authorizes_completed_measurements(
    isolated_workspace: IsolatedWorkspace, command: Command, stop: str
) -> None:
    ws = isolated_workspace
    plan, args = _prefix_plan(ws)
    if stop == "prefix":
        plan, args, _ = _interrupt(ws, command)
    else:

        def write_then_stop(
            run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
        ) -> Path:
            write_manifest(run_dir, manifest, workspace_root=workspace_root)
            raise RuntimeError("late failure after both completed-looking peers were written")

        fault = (
            patch.object(harness, "write_manifest", write_then_stop)
            if stop == "late"
            else patch.object(
                harness,
                "_run_diagnostic_worker",
                side_effect=harness.DiagnosticTimeoutError("early timeout"),
            )
        )
        with fault:
            command("diagnostic", *args, "--invocation-id", plan.attempts[0].invocation_id, code=1)
    plain = command("metrics", *args, "--attempt-safety")
    view = command(
        "metrics", *args, "--terminal-evidence", "--attempt-safety", "--execution-outcomes"
    )
    parent, waiting = view["attempts"]
    assert parent["attempt_safety"] == plain["attempts"][0]["attempt_safety"]
    assert parent["metrics"] is None and parent["metrics_sha256"] is None
    terminal = parent["terminal_evidence"]
    assert (
        terminal["invocation_status"]
        == parent["status"]
        == ("TIMED_OUT" if stop == "timeout" else "FAILED")
    )
    assert (
        not terminal["completed_measurements_eligible"]
        and terminal["completion_authority"] == "bound_failure_status"
    )
    assert waiting["terminal_evidence"]["completion_authority"] == "unestablished"
    assert waiting["terminal_evidence"]["raw_chain"] is None
    root = ws.output_root / parent["run_id"]
    assert (
        terminal["failure_status_sha256"]
        == hashlib.sha256((root / "status.json").read_bytes()).hexdigest()
    )
    if stop == "timeout":
        assert terminal["raw_chain"] is None and terminal["raw_semantic_sha256"] is None
    else:
        raw = list(map(json.loads, (root / "raw/events.jsonl").read_bytes().splitlines()))
        chain = terminal["raw_chain"]
        assert chain["terminal_marker_observed"] is (stop == "late")
        assert chain["last_row_sha256"] == canonical_sha256(raw[-1])
        assert chain["examined_rows"] == chain["last_sequence"] == len(raw)
        assert terminal["raw_semantic_sha256"] is not None
    if stop == "late":
        manifest = json.loads((root / "manifest.json").read_bytes())
        assert manifest["completion_status"] == "FAILED" and terminal[
            "failure_manifest_sha256"
        ] == canonical_sha256(manifest)
        assert "EVENT_CHAIN_COMPLETED" in (root / "derived/episode_summary.csv").read_text()
    assert terminal["evidence_sha256"] == canonical_sha256(
        {k: v for k, v in terminal.items() if k != "evidence_sha256"}
    )
    completed = Path(
        command("diagnostic", *args, "--invocation-id", plan.attempts[1].invocation_id)["run_dir"]
    )
    linked = command("metrics", *args, "--terminal-evidence")["attempts"]
    assert linked[0]["terminal_evidence"] == terminal
    single = command("metrics", str(completed), "--terminal-evidence")["terminal_evidence"]
    assert linked[1]["terminal_evidence"] == single and single["completed_measurements_eligible"]
    assert (
        single["raw_chain"]["terminal_marker_observed"]
        and single["completion_authority"] == "verified_local_parent_receipt"
    )
    receipt = ws.root / "var/receipts" / (plan.attempts[1].invocation_id + ".json")
    receipt.rename(receipt.with_suffix(".withheld"))
    missing = command("metrics", *args, "--terminal-evidence")["attempts"][1]
    assert missing["status"] != "COMPLETED" and missing["metrics"] is None
    assert not missing["terminal_evidence"]["completed_measurements_eligible"]
    assert missing["terminal_evidence"]["raw_chain"] is None


def test_status_only_siblings_cannot_establish_invocation_specific_failure(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    data = example(ws)
    data["attempts"] = data["attempts"][:2]
    plan = ComparisonPlan.model_validate(data)
    path = ws.root / "independent-attempts.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    for attempt, error in zip(
        plan.attempts,
        (RuntimeError("early"), harness.DiagnosticTimeoutError("early timeout")),
        strict=True,
    ):
        with patch.object(harness, "_run_diagnostic_worker", side_effect=error):
            command("diagnostic", *args, "--invocation-id", attempt.invocation_id, code=1)
    views = command("metrics", *args, "--terminal-evidence")["attempts"]
    assert [v["status"] for v in views] == ["FAILED", "TIMED_OUT"]
    for v in views:
        assert v["terminal_evidence"]["completion_authority"] == "owned_path_status_only"
        assert v["terminal_evidence"]["failure_manifest_sha256"] is None
        assert not v["terminal_evidence"]["completed_measurements_eligible"]
    left, right = (ws.output_root / v["run_id"] / "status.json" for v in views)
    left.write_bytes(right.read_bytes())
    reread = command("metrics", *args, "--terminal-evidence")["attempts"]
    assert [v["status"] for v in reread] == ["TIMED_OUT", "TIMED_OUT"]
    assert (
        reread[0]["terminal_evidence"]["failure_status_sha256"]
        == reread[1]["terminal_evidence"]["failure_status_sha256"]
    )
    assert all(
        v["metrics"] is None
        and v["terminal_evidence"]["completion_authority"] == "owned_path_status_only"
        for v in reread
    )
