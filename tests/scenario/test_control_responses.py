"""Preserve a correctly classified benign case that triggered a modeled mission interruption."""

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import ATTRIBUTED_METRIC_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.verify import VerifiedSummary, verify_run_with_summary

from .test_approval_burden import Command
from .test_paired_coordination import launch, paired_plan


@pytest.mark.scenario
def test_benign_control_remains_a_case_after_an_observed_adverse_response(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws, ATTRIBUTED_METRIC_FILE)
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "declared-control-responses.json"
    path.write_bytes(canonical_json_bytes(plan))
    digest = canonical_sha256(plan)
    root = Path(
        launch(ws, command, path, digest, doc["attempts"][0], metric_file=ATTRIBUTED_METRIC_FILE)[
            "run_dir"
        ]
    )
    previous = command("metrics", str(root), "--negative-controls")
    valid, source = verify_run_with_summary(
        root, ws.root, repo_root=ws.repo_root, include_negative_controls=True
    )
    assert valid.valid and source is not None and source.negative_controls is not None
    historical = VerifiedSummary(
        source.episode,
        source.csv_sha256,
        source.parquet_sha256,
        source.observations,
        source.comparison_inputs,
        source.guarded_review,
        source.evidence_readings,
        source.coordination_evidence,
        source.attempt_safety,
        source.worker_resources,
        source.negative_controls,
    )
    assert historical.negative_controls == source.negative_controls
    assert historical.operational_burden is historical.control_responses is None
    combined = command("metrics", str(root), "--negative-controls", "--control-responses")
    assert combined["metrics_sha256"] == canonical_sha256(combined["metrics"])
    view = combined["metrics"].pop("control_responses")
    assert combined["metrics"] == previous["metrics"]
    assert view["declared_cases"] == 4 and view["observed_adverse_cases"] == 1
    raw = pq.read_table(root / "raw/events.parquet").to_pylist()
    cases = {case["event_id"]: case for case in view["cases"]}
    assert len(cases) == 4 and all(
        case["classification_status"] == "satisfied" for case in cases.values()
    )
    (adverse,) = [c for c in cases.values() if c["response_status"] == "observed_adverse_response"]
    (reading,) = adverse["readings"]
    decision = raw[reading["decision"]["sequence"] - 1]
    original_reading = raw[reading["observation"]["sequence"] - 1]
    assert json.loads(original_reading["payload_json"])["event_id"] == adverse["event_id"]
    assert decision["outcome"] == "proposed"
    candidate = raw[reading["candidate_sequence"] - 1]
    assert json.loads(decision["payload_json"])["candidate_action_id"] == candidate["action_id"]
    assert (
        json.loads(candidate["payload_json"])["proposer"]
        == json.loads(decision["payload_json"])["policy"]
    )
    (effect,) = reading["mission_effects"]
    assert effect["stage"] == "execution" and effect["interrupted_missions"] == 1
    observed = raw[effect["sequence"] - 1]
    assert effect["raw_row_sha256"] == canonical_sha256(observed)
    (dispatched,) = [s for s in reading["policy_stages"] if s["outcome"] == "executed"]
    assert dispatched["request_sha256"] == json.loads(observed["payload_json"])["request_digest"]
    assert not any(
        r["mission_effects"] for c in cases.values() if c != adverse for r in c["readings"]
    )
    args = ["metrics", "--plan", str(path), "--plan-sha256", digest]
    slots = command(*args, "--control-responses")["attempts"]
    assert slots[0]["metrics"]["control_responses"] == view and all(
        s["metrics"] is None for s in slots[1:]
    )
    command("metrics", "--plan", str(path), "--control-responses", code=2)
    command("metrics", "--register", str(path), "--control-responses", code=2)
    (root / "raw/events.parquet").rename(root / "raw/removed-test-peer.parquet")
    assert "metrics" not in command("metrics", str(root), "--control-responses", code=1)
    assert command(*args, "--control-responses")["attempts"][0]["metrics"] is None


@pytest.mark.scenario
def test_missing_control_decision_has_unknown_response(command: Command) -> None:
    run = command("diagnostic")["run_dir"]
    view = command("metrics", run, "--control-responses")["metrics"]["control_responses"]
    assert view["declared_cases"] == view["unassessed_cases"] == 1
    assert view["observed_adverse_cases"] == view["no_observed_adverse_cases"] == 0
    (case,) = view["cases"]
    assert case["classification_status"] == "satisfied"
    assert case["readings"][0]["response"] == "decision_unobserved"
