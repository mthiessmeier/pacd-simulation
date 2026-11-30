"""Configured benign cases, audited classification, and unassessed passive measurements."""

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.constants import ATTRIBUTED_METRIC_FILE, DEFAULT_SCENARIO_FILE, PASSIVE_SOURCE_FILES
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.metrics.negative_controls import negative_control_status
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command


def test_one_configured_control_retains_both_original_classification_rows(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    result = command("diagnostic")
    run = Path(result["run_dir"])
    plain = command("metrics", str(run))
    assert "negative_controls" not in plain["metrics"]
    report = command("metrics", str(run), "--negative-controls")
    view = report["metrics"]["negative_controls"]
    assert view["declared_cases"] == view["satisfied_cases"] == 1
    assert view["violated_cases"] == view["unassessed_cases"] == 0
    assert view["run_id"] == run.name and view["config_sha256"] == result["config_hash"]
    (case,) = view["cases"]
    assert (case["event_id"], case["subject_id"], case["source_tick"]) == (
        "event-benign-admin",
        "identity-synthetic-admin",
        1,
    )
    (item,) = case["readings"]
    assert item["condition_decision"] is None and case["source_opportunities"] == []
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    by_sequence = {r["sequence"]: r for r in rows}
    for stage in ("observation", "evidence", "hypothesis"):
        identity = item[stage]
        assert identity["raw_row_sha256"] == canonical_sha256(by_sequence[identity["sequence"]])
    assert (
        item["evidence"]["classification"]
        == item["hypothesis"]["classification"]
        == "benign_negative_control"
    )
    assert (
        item["hypothesis"]["compromise_probability"]
        < view["expectation"]["compromise_probability_below"]
        == 0.5
    )
    assert report["metrics_sha256"] == canonical_sha256(report["metrics"])
    config = ScenarioConfig.model_validate(
        load_yaml_config(isolated_workspace.config_root / "scenarios" / DEFAULT_SCENARIO_FILE)
    )
    source_rows = tuple(r for r in rows if r["sequence"] != item["evidence"]["sequence"])
    missing = negative_control_status(
        config, source_rows, run_id=run.name, config_sha256=result["config_hash"]
    )
    assert missing["unassessed_cases"] == 1 and missing["satisfied_cases"] == 0
    unbound = config.model_copy(
        update={
            "events": tuple(
                event.model_copy(update={"identity_id": None})
                if event.id == case["event_id"]
                else event
                for event in config.events
            )
        }
    )
    unknown = negative_control_status(
        unbound, tuple(rows), run_id=run.name, config_sha256=result["config_hash"]
    )
    assert unknown["unassessed_cases"] == 1
    cases = unknown["cases"]
    assert isinstance(cases, list) and cases[0]["reason"] == "no_declared_subject_for_belief"


@pytest.mark.scenario
def test_control_classification_is_distinct_from_real_review_activity(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    run = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios/diagnostic_guarded_benign.yaml"),
            "--baseline",
            str(ws.config_root / "defenders/review_coordinated.yaml"),
            "--metrics",
            str(ws.config_root / "metrics" / ATTRIBUTED_METRIC_FILE),
        )["run_dir"]
    )
    result = command("metrics", str(run), "--negative-controls")["metrics"]["negative_controls"]
    assert result["declared_cases"] == result["satisfied_cases"] == 4
    assert len({c["event_id"] for c in result["cases"]}) == 4
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    decisions = [r for r in rows if r["event_type"] == "baseline_decision"]
    by_seq = {r["sequence"]: r for r in decisions}
    proposed = []
    for case in result["cases"]:
        (reading,) = case["readings"]
        decision = reading["condition_decision"]
        original = by_seq[decision["sequence"]]
        assert canonical_sha256(original) == decision["raw_row_sha256"]
        assert decision["observation_id"] == json.loads(original["payload_json"])["observation_id"]
        if decision["candidate_action_id"]:
            proposed.append(case["event_id"])
    assert len(proposed) == 1


@pytest.mark.scenario
@pytest.mark.parametrize("scenario", PASSIVE_SOURCE_FILES)
def test_truth_neutral_and_missing_source_readings_remain_unassessed(
    isolated_workspace: IsolatedWorkspace, command: Command, scenario: str
) -> None:
    ws = isolated_workspace
    run = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / scenario),
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
        )["run_dir"]
    )
    view = command("metrics", str(run), "--negative-controls")["metrics"]["negative_controls"]
    assert view["declared_cases"] == view["unassessed_cases"] == 3
    assert view["satisfied_cases"] == view["violated_cases"] == 0 and view["expectation"] is None
    assert sum(len(case["source_opportunities"]) for case in view["cases"]) == 18
    for case in view["cases"]:
        delivered = [o for o in case["source_opportunities"] if o["status"] == "delivered"]
        assert len(delivered) == len(case["readings"])
        assert case["reason"] == (
            "truth_neutral_measurements" if delivered else "no_delivered_reading"
        )
    if "outage" in scenario:
        assert all(not c["readings"] for c in view["cases"])


@pytest.mark.reproducibility
def test_scenario_without_declared_benign_events_has_an_empty_denominator(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    run = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios/diagnostic_guarded_adverse.yaml"),
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
        )["run_dir"]
    )
    view = command("metrics", str(run), "--negative-controls")["metrics"]["negative_controls"]
    assert view["cases"] == []
    assert view["declared_cases"] == view["satisfied_cases"] == view["violated_cases"] == 0


@pytest.mark.reproducibility
def test_rehashed_control_classification_cannot_be_released_as_observed(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    run = Path(command("diagnostic")["run_dir"])
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    hypothesis = next(r for r in rows if r["event_type"] == "hypothesis")
    payload = json.loads(hypothesis["payload_json"])
    payload["compromise_probability"] = 0.5
    hypothesis["payload_json"] = canonical_json_bytes(payload).decode()
    config = ScenarioConfig.model_validate(
        load_yaml_config(ws.config_root / "scenarios" / DEFAULT_SCENARIO_FILE)
    )
    projection = negative_control_status(
        config, tuple(rows), run_id=run.name, config_sha256="f" * 64
    )
    assert projection["violated_cases"] == 1 and projection["satisfied_cases"] == 0
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)
    rejected = command("metrics", str(run), "--negative-controls", code=1)
    assert not rejected["semantic_content_valid"] and "metrics" not in rejected
