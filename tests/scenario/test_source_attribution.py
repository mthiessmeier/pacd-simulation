"""Independently check attribution on the public launch and retained-reader paths."""

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from pydantic import ValidationError
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.audit.attribution import EVENT_SOURCES
from pacd_sim.audit.writer import ATTRIBUTED_EVENT_SCHEMA, EVENT_TYPES, AttributedAuditEvent
from pacd_sim.constants import ATTRIBUTED_METRIC_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes

from .test_approval_burden import Command


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("scenario", "defender", "decision_source"),
    [
        ("diagnostic_identity_smoke", "diagnostic_baseline", None),
        ("diagnostic_limitations_mission", "static_review", "defenders.baselines.static"),
        ("diagnostic_guarded_adverse", "pacd_corroborated_review", "defenders.pacd.corroboration"),
        ("diagnostic_guarded_adverse", "review_coordinated", "harness.matched_review"),
        ("diagnostic_sensing_nominal", "sensing_fixed", "polymorphism.sensing"),
        ("diagnostic_sensing_delayed", "sensing_contextual", "polymorphism.selection"),
    ],
)
def test_actual_event_producers(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    defender: str,
    decision_source: str | None,
) -> None:
    configs = isolated_workspace.config_root
    result = command(
        "diagnostic",
        "--scenario",
        str(configs / "scenarios" / (scenario + ".yaml")),
        "--baseline",
        str(configs / "defenders" / (defender + ".yaml")),
        "--metrics",
        str(configs / "metrics" / ATTRIBUTED_METRIC_FILE),
    )
    run = Path(result["run_dir"])
    assert command("verify", str(run))["valid"]
    table = pq.read_table(run / "raw/events.parquet")
    assert table.schema.equals(ATTRIBUTED_EVENT_SCHEMA, check_metadata=True)
    rows = table.to_pylist()
    assert (run / "raw/events.jsonl").read_bytes().splitlines() == [
        canonical_json_bytes(x) for x in rows
    ]
    assert set(EVENT_SOURCES) == EVENT_TYPES
    assert all(r["source_module"] in EVENT_SOURCES[r["event_type"]] for r in rows)
    assert {r["source_module"] for r in rows if r["event_type"] == "observation"} == {
        "telemetry.generator"
    }
    assert {r["source_module"] for r in rows if r["event_type"] == "evidence"} == {
        "evidence.normalize"
    }
    decisions = [r for r in rows if r["event_type"] in ("baseline_decision", "defender_decision")]
    if decision_source is None:
        assert not decisions
        assert {r["source_module"] for r in rows if r["event_type"] == "verification"} == {
            "harness.run",
            "execution.verification",
        }
    else:
        assert {r["source_module"] for r in decisions} == {decision_source}
    manifest = json.loads((run / "manifest.json").read_bytes())
    assert manifest["raw_semantic_hash"] == result["raw_semantic_hash"]


@pytest.mark.negative
@pytest.mark.parametrize(
    "source", ["unregistered", "execution.verification", "harness.matched_review"]
)
def test_refreshed_source_substitutions(
    isolated_workspace: IsolatedWorkspace, command: Command, source: str
) -> None:
    cfg = isolated_workspace.config_root
    run = Path(
        command(
            "diagnostic",
            "--scenario",
            str(cfg / "scenarios/diagnostic_limitations_mission.yaml"),
            "--baseline",
            str(cfg / "defenders/static_review.yaml"),
            "--metrics",
            str(cfg / "metrics" / ATTRIBUTED_METRIC_FILE),
        )["run_dir"]
    )
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    target = next(r for r in rows if r["event_type"] == "baseline_decision")
    original = AttributedAuditEvent.model_validate(target)
    target["source_module"] = source
    if source == "harness.matched_review":
        # A legitimate producer for this event type, but not the source in this fixture.
        assert AttributedAuditEvent.model_validate(target).source_module == source
    else:
        with pytest.raises(ValidationError):
            AttributedAuditEvent.model_validate(
                original.model_copy(update={"source_module": source})
            )
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=ATTRIBUTED_EVENT_SCHEMA)
    invalid = command("verify", str(run), code=1)
    assert not invalid["semantic_content_valid"]
    assert any("source_module" in msg for msg in invalid["errors"])
