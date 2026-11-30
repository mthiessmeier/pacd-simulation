"""Scheduled synthetic service outages stay distinct from governed defensive actions."""

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import CONFIG_ROOT, IsolatedWorkspace
from pydantic import ValidationError
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.constants import (
    ATTRIBUTED_METRIC_FILE,
    SERVICE_INTERRUPTION_FILE,
    STALE_SERVICE_REVIEW_FILE,
)
from pacd_sim.harness.run import (
    ConfigurationError,
    _build_environment,
    _validate_sensing_sources,
    load_yaml_config,
)
from pacd_sim.metrics.mission_impact import MissionAction, MissionPoint, mission_collateral
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command


def test_schedule_bounds_and_references() -> None:
    config = load_yaml_config(CONFIG_ROOT / "scenarios" / SERVICE_INTERRUPTION_FILE)
    event = {"id": "interrupt", "service_id": "service-a", "tick": 1, "available": False}
    for schedule in (
        None,
        [],
        [event] * 101,
        [event | {"tick": True}],
        [event | {"tick": 0}],
        [event | {"tick": 10}],
        [event | {"available": 0}],
        [event | {"available": True}],
        [event | {"service_id": "missing"}],
        [event | {"id": "event-a"}],
        [event, event],
        [event, event | {"id": "x", "available": True}],
        [event | {"tick": 4}, event | {"tick": 2, "available": True, "id": "x"}],
    ):
        with pytest.raises(ValidationError):
            ScenarioConfig.model_validate(config | {"service_schedule": schedule})
    for mode in ("validation", "serialization"):
        schema = ScenarioConfig.model_json_schema(mode=mode)
        field = schema["$defs"][schema["properties"]["service_schedule"]["$ref"].split("/")[-1]]
        assert (field["minItems"], field["maxItems"]) == (1, 100)
        assert set(schema["$defs"]["ServiceChange"]["required"]) == {
            "id",
            "service_id",
            "tick",
            "available",
        }


def test_intrinsic_change_preserves_prior_snapshot_and_other_entities() -> None:
    config = ScenarioConfig.model_validate(
        load_yaml_config(CONFIG_ROOT / "scenarios" / SERVICE_INTERRUPTION_FILE)
    )
    state = _build_environment(config, config.protocol_version).at_tick(2)
    before = canonical_sha256(state)
    down = state.set_service_availability("service-b", False)
    assert before == canonical_sha256(state) != canonical_sha256(down)
    assert state.services[0] == down.services[0]
    assert state.sessions == down.sessions and state.tick == down.tick == 2
    assert down.set_service_availability("service-b", True) == state
    with pytest.raises(KeyError):
        state.set_service_availability("unknown", False)
    with pytest.raises(ValueError):
        down.set_service_availability("service-b", False)


def test_schedule_is_bound_to_governed_source_roles() -> None:
    repo = CONFIG_ROOT.parent
    path = CONFIG_ROOT / "scenarios" / SERVICE_INTERRUPTION_FILE
    policy = CONFIG_ROOT / "policies/diagnostic_safety.yaml"
    baseline = CONFIG_ROOT / "defenders/static_review.yaml"
    scenario = load_yaml_config(path)
    defender = load_yaml_config(baseline)
    omitted = dict(scenario)
    del omitted["service_schedule"]
    for source, input_policy, condition, data, definition in (
        (path.with_name("other.yaml"), policy, baseline, scenario, defender),
        (path, policy, baseline, omitted, defender),
        (path, policy, baseline, scenario | {"name": "alias"}, defender),
        (path, policy, baseline, scenario, defender | {"name": "alias"}),
        (path, policy.with_name("other.yaml"), baseline, scenario, defender),
        (path, policy, path.with_name("static_review.yaml"), scenario, defender),
    ):
        with pytest.raises(ConfigurationError, match="Service schedule"):
            _validate_sensing_sources(repo, source, input_policy, condition, data, definition)


def test_overlapping_outage_remains_with_its_observed_opening_transition() -> None:
    action = MissionAction("request", "isolate", "exec")
    view = mission_collateral(
        {"m": 1.0},
        [
            MissionPoint(0, ("m",)),
            MissionPoint(1, (), external_event_id="down"),
            MissionPoint(2, (), action),
            MissionPoint(3, (), external_event_id="restore"),
            MissionPoint(4, ("m",), action, rollback=True),
        ],
        5,
    )
    assert view["weighted_cost"] == 0 and view["unattributed_weighted_loss"] == 3
    assert view["scripted_service_events"] == [
        {"event_id": "down", "unavailable_ticks_by_mission": {"m": 3}, "weighted_loss": 3.0},
        {"event_id": "restore", "unavailable_ticks_by_mission": {}, "weighted_loss": 0.0},
    ]


def _args(
    ws: IsolatedWorkspace, defender: str, scenario: str = SERVICE_INTERRUPTION_FILE
) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / scenario),
        "--baseline",
        str(ws.config_root / "defenders" / f"{defender}.yaml"),
        "--metrics",
        str(ws.config_root / "metrics" / ATTRIBUTED_METRIC_FILE),
    ]


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("defender", "defensive_ticks"), [("static_review", 2), ("pacd_corroborated_review", 0)]
)
def test_scripted_interruption_restoration_and_censoring(
    isolated_workspace: IsolatedWorkspace, command: Command, defender: str, defensive_ticks: int
) -> None:
    result = command(*_args(isolated_workspace, defender))
    run = Path(result["run_dir"])
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    external = [row for row in rows if row["event_type"] == "external_service_change"]
    assert [(r["tick"], r["outcome"]) for r in external] == [
        (1, "interrupted"),
        (3, "restored"),
        (7, "interrupted"),
    ]
    assert all(
        (r["entity_id"], r["action_id"], r["source_module"])
        == ("service-b", "", "environment.model")
        for r in external
    )
    assert rows.index(external[0]) < next(
        i for i, r in enumerate(rows) if r["event_type"] == "observation"
    )
    if defensive_ticks:
        effects = [
            i
            for i, r in enumerate(rows)
            if r["tick"] == 7
            and r["event_type"] == "guarded_review"
            and r["outcome"] == "mission_effect"
        ]
        assert len(effects) == 1 and effects[0] < rows.index(external[-1])
    for r in external:
        fact = json.loads(r["payload_json"])
        assert fact["intrinsic_before"] is not fact["intrinsic_after"]
        assert fact["state_before_sha256"] != fact["state_after_sha256"]
    report = command(
        "metrics",
        str(run),
        "--mission-recovery",
        "--mission-impact",
        "--mission-collateral",
        "--critical-outage",
        "--user-service-friction",
        "--function-availability",
    )
    assert report["execution_identity_assured"] and report["semantic_content_valid"]
    measures = report["metrics"]["guarded_review"]
    assert measures["mission_availability"]["unavailable_mission_ticks"] == 4 + defensive_ticks
    assert measures["function_availability"]["available_function_ticks"] == 14 - defensive_ticks
    assert measures["mission_impact"]["weighted_loss"] == 2 + defensive_ticks / 2
    assert measures["critical_outage"]["per_mission"] == [
        {"mission_id": "mission-b", "outage_ticks": 4, "unavailable_at_horizon": True}
    ]
    rec = measures["mission_recovery"]
    b = rec["per_mission"][1]["spells"]
    assert [(s["onset_tick"], s["restored_tick"], s["recovery_ticks"]) for s in b] == [
        (1, 3, 2),
        (7, None, None),
    ]
    assert rec["completed_recovery_count"] == 1 and rec["mean_completed_recovery_ticks"] == 2
    cost = measures["mission_collateral"]
    assert cost["weighted_cost"] == defensive_ticks / 2
    assert cost["unattributed_weighted_loss"] == 2
    assert [
        (f["event_id"], f["unavailable_ticks_by_mission"]) for f in cost["scripted_service_events"]
    ] == [
        ("interruption-b", {"mission-b": 2}),
        ("restoration-b", {}),
        ("second-interruption-b", {"mission-b": 2}),
    ]
    friction = measures["user_service_friction"]
    assert friction["isolated_session_ticks"] == defensive_ticks
    assert friction["unavailable_service_ticks"] == 4 + defensive_ticks


@pytest.mark.reproducibility
def test_one_tick_later_restoration_invalidates_dispatch_state_binding(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
) -> None:
    root = isolated_workspace.config_root / "scenarios"
    before, after = [
        ScenarioConfig.model_validate(load_yaml_config(root / name))
        for name in (SERVICE_INTERRUPTION_FILE, STALE_SERVICE_REVIEW_FILE)
    ]
    assert before.service_schedule is not None and after.service_schedule is not None
    changed = list(before.service_schedule)
    changed[1] = changed[1].model_copy(update={"tick": 4})
    assert (
        before.model_copy(update={"name": after.name, "service_schedule": tuple(changed)}) == after
    )
    run = Path(
        command(*_args(isolated_workspace, "static_review", STALE_SERVICE_REVIEW_FILE))["run_dir"]
    )
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    outcomes = [r["outcome"] for r in rows if r["event_type"] == "guarded_review"]
    assert "approved" in outcomes and "unauthorized" in outcomes and "executed" not in outcomes
    metrics = command("metrics", str(run), "--mission-collateral")["metrics"]["guarded_review"]
    assert metrics["mission_availability"]["unavailable_mission_ticks"] == 5
    assert metrics["mission_collateral"]["per_action"] == []
    assert metrics["mission_collateral"]["unattributed_weighted_loss"] == 2.5


@pytest.mark.reproducibility
@pytest.mark.parametrize("change", ["entity", "action", "state", "ordering"])
def test_rehashed_external_fact_cannot_release_metrics(
    isolated_workspace: IsolatedWorkspace, command: Command, change: str
) -> None:
    run = Path(command(*_args(isolated_workspace, "static_review"))["run_dir"])
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    row = next(r for r in rows if r["event_type"] == "external_service_change")
    if change == "entity":
        row["entity_id"] = "service-a"
    elif change == "action":
        row["action_id"] = "synthetic-defensive-action"
    elif change == "state":
        payload = json.loads(row["payload_json"])
        payload["state_after_sha256"] = payload["state_before_sha256"]
        row["payload_json"] = canonical_json_bytes(payload).decode().strip()
    else:
        row["tick"] = 3
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)
    result = command("verify", str(run), code=1)
    assert not result["semantic_content_valid"]
    failure = command("metrics", str(run), "--mission-collateral", code=1)
    assert failure.get("metrics") is None
