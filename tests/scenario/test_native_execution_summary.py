"""Physical per-episode execution summaries and custody for faulted workers."""

import csv
import json
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import EXECUTION_METRIC_FILE, MISSION_RECOVERY_ROLLBACK_FILE
from pacd_sim.metrics.execution_outcomes import execution_outcomes
from pacd_sim.metrics.summarize import (
    EXECUTION_SUMMARY_SCHEMA,
    summarize_raw_events,
    summary_from_raw_table,
)
from pacd_sim.oversight import guarded
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import semantic_summary_hash

from .test_approval_burden import Command


def _launch(ws: IsolatedWorkspace, scenario: str, baseline: str) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / scenario),
        "--baseline",
        str(ws.config_root / "defenders" / baseline),
        "--metrics",
        str(ws.config_root / "metrics" / EXECUTION_METRIC_FILE),
    ]


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    ("scenario", "baseline", "executed", "restored"),
    [
        ("diagnostic_identity_smoke.yaml", "diagnostic_baseline.yaml", 1, 0),
        ("diagnostic_review_override_veto.yaml", "static_review.yaml", 0, 0),
        (MISSION_RECOVERY_ROLLBACK_FILE, "static_review.yaml", 1, 1),
    ],
)
def test_derived_execution_peers_and_stage_joins(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    baseline: str,
    executed: int,
    restored: int,
) -> None:
    ws = isolated_workspace
    run = Path(command(*_launch(ws, scenario, baseline))["run_dir"])
    summary = pq.read_table(run / "derived/episode_summary.parquet")
    assert summary.schema.equals(EXECUTION_SUMMARY_SCHEMA, check_metadata=True)
    (row,) = summary.to_pylist()
    assert command("verify", str(run))["valid"]
    report = command("metrics", str(run), "--execution-outcomes")["metrics"]["execution_outcomes"]
    assert (
        row["simulated_execution_count"]
        == row["verified_execution_count"]
        == report["known_execution_count"]
        == executed
    )
    assert row["verification_failed_count"] == row["verification_unobserved_count"] == 0
    assert row["rollback_attempt_count"] == row["rollback_restored_count"] == restored
    assert (
        row["rollback_failed_count"] == 0
        and row["execution_without_rollback_count"] == executed - restored
    )
    csv_path = run / "derived/episode_summary.csv"
    with csv_path.open(encoding="utf8", newline="") as stream:
        (encoded,) = csv.DictReader(stream)
    assert encoded == {key: str(value) for key, value in row.items()}
    assert (
        semantic_summary_hash(csv_path)
        == semantic_summary_hash(summary.to_pylist())
        == row["summary_semantic_hash"]
    )
    raw = pq.read_table(run / "raw/events.parquet")
    assert summary_from_raw_table(raw) == row
    destination = ws.root / "var/tmp" / ("outcome-" + scenario)
    summarize_raw_events(run / "raw/events.parquet", destination, workspace_root=ws.root)
    for filename in ("episode_summary.csv", "episode_summary.parquet"):
        assert (destination / filename).read_bytes() == (run / "derived" / filename).read_bytes()
    if executed:
        for fault in ("contradictory_withheld", "absent_checks", "missing_result"):
            events = raw.to_pylist()
            event = next(r for r in events if r["outcome"] == "verified")
            if fault == "missing_result":
                events.remove(event)
                if restored:
                    events.remove(next(r for r in events if r["outcome"] == "rolled_back"))
                for sequence, remaining in enumerate(events, 1):
                    remaining["sequence"] = sequence
                reduced = summary_from_raw_table(pa.Table.from_pylist(events, schema=raw.schema))
                assert reduced["verification_unobserved_count"] == 1
                continue
            if fault == "contradictory_withheld":
                if restored:
                    dispatch = next(
                        r
                        for r in events
                        if r["outcome"] == "executed" and r["event_type"] == "guarded_review"
                    )
                    dispatch["outcome"] = "execution_failed"
                else:
                    event["outcome"] = "not_executed"
            else:
                event["outcome"] = "verification_failed"
                payload = json.loads(event["payload_json"])
                if restored:
                    del payload["dispatch_prestate_matches"]
                else:
                    del payload["expected_effect_observed"]
                    event["disposition"] = "FAILED"
                event["payload_json"] = canonical_json_bytes(payload).decode()
            with pytest.raises(ValueError):
                summary_from_raw_table(pa.Table.from_pylist(events, schema=raw.schema))
    if restored:
        for disposition, hashes_valid, observed_effect, prestate, eligible in (
            ("VERIFIED", True, False, True, False),
            ("FAILED", True, True, True, False),
            ("NOT_APPLICABLE", True, False, True, False),
            ("FAILED", False, True, True, False),
            ("FAILED", True, False, True, True),
            ("VERIFIED", True, True, False, True),
        ):
            altered = raw.to_pylist()
            verified = next(r for r in altered if r["outcome"] == "verified")
            payload = json.loads(verified["payload_json"])
            payload["verification"].update(
                disposition=disposition,
                state_hashes_valid=hashes_valid,
                expected_effect_observed=observed_effect,
            )
            payload["dispatch_prestate_matches"] = prestate
            verified["outcome"] = "verification_failed"
            verified["payload_json"] = canonical_json_bytes(payload).decode()
            table = pa.Table.from_pylist(altered, schema=raw.schema)
            if eligible:
                assert summary_from_raw_table(table)["verification_failed_count"] == 1
            else:
                with pytest.raises(ValueError):
                    summary_from_raw_table(table)
        for stage, change in (
            ("verified", {"dispatch_prestate_matches": False}),
            ("verified", {"verification": {"action_id": "foreign"}}),
            ("rolled_back", {"rollback": {"restored_state_digest": "0" * 64}}),
            ("rolled_back", {"exact_prestate_restored": 1}),
            ("rolled_back", {"rollback": {"execution_id": "different"}}),
            ("rolled_back", {"rollback": {"tick": True}}),
            ("rollback_failed", {"error_type": ""}),
        ):
            altered = raw.to_pylist()
            outcome = "rolled_back" if stage == "rollback_failed" else stage
            event = next(
                r
                for r in altered
                if r["event_type"] == "guarded_review" and r["outcome"] == outcome
            )
            payload = json.loads(event["payload_json"])
            if stage == "rollback_failed":
                payload["execution_id"] = payload.pop("rollback")["execution_id"]
                payload["exact_prestate_restored"] = False
                event["outcome"] = stage
            for field, value in change.items():
                if isinstance(value, dict):
                    payload[field].update(value)
                else:
                    payload[field] = value
            event["payload_json"] = canonical_json_bytes(payload).decode()
            with pytest.raises(ValueError):
                summary_from_raw_table(pa.Table.from_pylist(altered, schema=raw.schema))


@pytest.mark.reproducibility
def test_actual_failure_is_retained_without_identity_or_verified_measurement(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    invocation = "f2" * 16
    with patch.object(
        guarded, "rollback_execution", side_effect=RuntimeError("controlled restoration failure")
    ):
        command(
            *_launch(ws, MISSION_RECOVERY_ROLLBACK_FILE, "static_review.yaml"),
            "--invocation-id",
            invocation,
            code=1,
        )
    assert not (ws.root / "var/receipts" / (invocation + ".json")).exists()
    (run,) = ws.output_root.glob("*-" + invocation)
    raw = pq.read_table(run / "raw/events.parquet")
    (failure,) = [r for r in raw.to_pylist() if r["outcome"] == "rollback_failed"]
    assert json.loads(failure["payload_json"])["error_type"] == "RuntimeError"
    observation = execution_outcomes(raw.to_pylist(), {}, prefix=True, rollback_enabled=True)
    assert observation["rollback_counts"] == {"failed": 1}
    assert observation["verification_counts"] == {"verified": 1}
    assert observation["whole_episode_execution_count"] is None
    with pytest.raises(ValueError, match="terminal event"):
        summary_from_raw_table(raw)
    assert not (run / "derived/episode_summary.parquet").exists()
    assert "metrics" not in command("metrics", str(run), "--execution-outcomes", code=1)
