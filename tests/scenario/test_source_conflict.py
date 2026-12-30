"""Verified event-level conflict rates and read-only source/reference accounting."""

import json
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.constants import PASSIVE_SOURCE_FILES
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.metrics.source_conflict import source_conflict
from pacd_sim.reproducibility.verify import VerificationResult

from .test_approval_burden import Command
from .test_mission_allocation import _withheld
from .test_passive_sources import _launch


@pytest.mark.negative
@pytest.mark.parametrize("member", ["receipt", "raw/events.jsonl", "derived/episode_summary.csv"])
def test_verify_withholds_sensor_projections_if_evidence_changes_during_render(
    isolated_workspace: IsolatedWorkspace, command: Command, member: str
) -> None:
    ws = isolated_workspace
    run = _launch(ws, command, 0)
    args = [
        "verify",
        str(run),
        "--show-source-conflict",
        "--show-sensor-coverage",
        "--show-event-sequence",
    ]
    before = command(*args)
    keys = {"source_conflict", "sensor_coverage", "event_sequence"}
    assert before["valid"] and before["execution_identity_assured"]
    assert keys <= before.keys()
    target = Path(before["receipt_path"]) if member == "receipt" else run / member
    render = VerificationResult.to_dict
    with ExitStack() as held:

        def change(result: VerificationResult) -> dict[str, object]:
            payload = render(result)
            if result.valid:
                assert keys <= payload.keys()
                held.enter_context(_withheld(ws, target))
            return payload

        with patch.object(VerificationResult, "to_dict", change):
            denied = command(*args, code=1)
        assert not target.exists()
        assert denied["status"] == "INVALID" and not denied["valid"]
        assert not denied["semantic_content_valid"] and not denied["execution_identity_assured"]
        assert denied["raw_semantic_hash"] is None and denied["summary_semantic_hash"] is None
        assert not keys.intersection(denied)
        assert any("changed" in reason for reason in denied["errors"])
    assert command(*args) == before


@pytest.mark.scenario
@pytest.mark.parametrize("outage", [False, True])
def test_verified_source_events(
    isolated_workspace: IsolatedWorkspace, command: Command, outage: bool
) -> None:
    run = _launch(isolated_workspace, command, int(outage))
    flag = "--show-source-conflict"
    assert "source_conflict" not in command("verify", str(run))
    detail = command("verify", str(run), flag, "--show-sensor-coverage")
    result = detail["source_conflict"]
    assert result == command("verify", str(run), flag)["source_conflict"]
    counts = result["opportunity_counts"]
    assert sum(counts.values()) == detail["sensor_coverage"]["declared_opportunities"] == 18
    assert (
        result["distinct_delivered_origins"]
        == result["linked_normalized_references"]
        == counts["delivered"]
    )
    assert result["source_event_count"] == 3
    fraction = result["contrary_event_fraction"]
    pair_fraction = result["contrary_pair_fraction"]
    events = result["events"]
    if outage:
        assert counts == {"delivered": 0, "lost": 12, "censored": 2, "not_covered": 4}
        assert (fraction["numerator"], fraction["denominator"], fraction["value"]) == (0, 0, None)
        assert pair_fraction["value"] is None and result["insufficient_events"] == 3
        assert all(e["classification"] == "insufficient" and not e["observations"] for e in events)
    else:
        assert counts == {"delivered": 9, "lost": 3, "censored": 2, "not_covered": 4}
        assert (fraction["numerator"], fraction["denominator"]) == (2, 3)
        assert (pair_fraction["numerator"], pair_fraction["denominator"]) == (3, 9)
        assert events[0]["contrary_pairs"] == [["sensor-endpoint", "sensor-identity"]]
        assert events[1]["contrary_pairs"] == [
            ["sensor-deception", "sensor-endpoint"],
            ["sensor-endpoint", "sensor-identity"],
        ]
        assert events[2]["classification"] == "no_observed_conflict"
        for event in events:
            assert event["distinct_origins"] + len(event["unavailable_sources"]) == 6
            for reading in event["observations"]:
                assert reading["normalized_reference_sequences"] == [
                    reading["observation_sequence"] + 1
                ]


@pytest.mark.scenario
def test_inclusive_opposition_and_origin_reuse(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    run = _launch(isolated_workspace, command, 0)
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    scenario = ScenarioConfig.model_validate(
        load_yaml_config(isolated_workspace.config_root / "scenarios" / PASSIVE_SOURCE_FILES[0])
    )
    a = next(
        r
        for r in rows
        if r["event_type"] == "observation"
        and json.loads(r["payload_json"])["event_id"] == "event-a"
        and json.loads(r["payload_json"])["sensor_id"] == "sensor-identity"
    )
    b = next(
        r
        for r in rows
        if r["event_type"] == "observation"
        and json.loads(r["payload_json"])["event_id"] == "event-a"
        and json.loads(r["payload_json"])["sensor_id"] == "sensor-endpoint"
    )

    def signal(row: dict[str, object], value: float) -> None:
        row["payload_json"] = json.dumps(json.loads(str(row["payload_json"])) | {"signal": value})

    signal(a, 0.75)
    signal(b, 0.25)
    # A second reference names an existing normalized origin. It supplies no independent vote.
    reference = next(r for r in rows if r["sequence"] == a["sequence"] + 1)
    repeated = rows + [reference | {"sequence": rows[-1]["sequence"] + 1}]
    result = source_conflict(tuple(repeated), scenario)
    assert result["linked_normalized_references"] == 10
    assert result["distinct_delivered_origins"] == 9
    assert result["contrary_event_fraction"] == {
        "numerator": 2,
        "denominator": 3,
        "unit": "fraction_of_comparable_source_events",
        "value": 2 / 3,
    }
    signal(b, 0.25000000000000006)
    assert source_conflict(tuple(rows), scenario)["contrary_event_fraction"] == {
        "numerator": 1,
        "denominator": 3,
        "unit": "fraction_of_comparable_source_events",
        "value": 1 / 3,
    }
    with pytest.raises(ValueError, match="one reading"):
        source_conflict(tuple(rows + [a]), scenario)


@pytest.mark.reproducibility
def test_conflict_withheld_for_missing_receipt_and_changed_signal(
    isolated_workspace: IsolatedWorkspace, command: Command, tmp_path: Path
) -> None:
    run = _launch(isolated_workspace, command, 0)
    flag = "--show-source-conflict"
    receipt = Path(command("verify", str(run))["receipt_path"])
    saved = tmp_path / "receipt.json"
    receipt.rename(saved)
    try:
        assert "source_conflict" not in command("verify", str(run), flag, code=1)
    finally:
        saved.rename(receipt)
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    row = next(r for r in rows if r["event_type"] == "observation")
    row["payload_json"] = json.dumps(json.loads(row["payload_json"]) | {"signal": 0.01})
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)
    assert "source_conflict" not in command("verify", str(run), flag, code=1)
