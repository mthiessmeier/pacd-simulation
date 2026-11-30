"""Synthetic credential validity and competing mission dependencies."""

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import CONFIG_ROOT, IsolatedWorkspace
from pydantic import ValidationError
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.constants import CREDENTIAL_LIFECYCLE_FILE
from pacd_sim.environment.availability import evaluate_availability
from pacd_sim.harness.run import (
    ConfigurationError,
    _build_environment,
    _validate_sensing_sources,
    load_yaml_config,
)
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_service_interruptions import _args


def test_credential_contract_and_snapshot_independence() -> None:
    source = load_yaml_config(CONFIG_ROOT / "scenarios" / CREDENTIAL_LIFECYCLE_FILE)
    scenario = ScenarioConfig.model_validate(source)
    state = _build_environment(scenario, scenario.protocol_version)
    original = canonical_sha256(state)
    expired = state.set_credential_validity("credential-b", False)
    assert expired.credentials[0].id == "credential-b" and not expired.credentials[0].active
    assert expired.services == state.services and expired.identities == state.identities
    assert expired.credentials[0].identity_id == state.credentials[0].identity_id
    assert canonical_sha256(state) == original != canonical_sha256(expired)
    assert evaluate_availability(expired).available_service_ids == ("service-a",)
    assert expired.set_credential_validity("credential-b", True) == state
    with pytest.raises(KeyError):
        state.set_credential_validity("unknown", False)
    with pytest.raises(ValueError):
        expired.set_credential_validity("credential-b", False)

    assert scenario.credential_schedule
    event = scenario.credential_schedule[0].model_dump()
    for invalid in (
        None,
        [],
        [event | {"active": 0}],
        [event | {"active": True}],
        [event | {"credential_id": "service-b"}],
        [event | {"tick": 10}],
        [event | {"id": "interruption-b"}],
        [event, event],
        [event | {"tick": 4}, event | {"id": "renew", "active": True, "tick": 3}],
    ):
        with pytest.raises(ValidationError):
            ScenarioConfig.model_validate(source | {"credential_schedule": invalid})
    tied = ScenarioConfig.model_validate(source | {"credential_schedule": [event | {"tick": 2}]})
    assert [(x.kind, x.target_id) for x in tied.scheduled_changes() if x.tick == 2] == [
        ("service", "service-b"),
        ("credential", "credential-b"),
    ]


@pytest.mark.scenario
def test_schedule_requires_its_governed_scenario_and_policy() -> None:
    path = CONFIG_ROOT / "scenarios" / CREDENTIAL_LIFECYCLE_FILE
    scenario = load_yaml_config(path)
    policy = CONFIG_ROOT / "policies/diagnostic_safety.yaml"
    baseline = CONFIG_ROOT / "defenders/static_review.yaml"
    defender = load_yaml_config(baseline)
    for selected, selected_policy, data in (
        (path.with_name("unused.yaml"), policy, scenario),
        (path, policy.with_name("other.yaml"), scenario),
        (path, policy, {k: v for k, v in scenario.items() if k != "credential_schedule"}),
        (
            path.with_name("diagnostic_service_interruptions.yaml"),
            policy,
            scenario | {"name": "diagnostic_service_interruptions"},
        ),
    ):
        with pytest.raises(ConfigurationError):
            _validate_sensing_sources(
                CONFIG_ROOT.parent, selected, selected_policy, baseline, data, defender
            )


@pytest.mark.scenario
@pytest.mark.parametrize("defender", ["static_review", "pacd_corroborated_review"])
def test_overlapping_credential_and_service_interruptions(
    isolated_workspace: IsolatedWorkspace, command: Command, defender: str
) -> None:
    run = Path(command(*_args(isolated_workspace, defender, CREDENTIAL_LIFECYCLE_FILE))["run_dir"])
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    external = [r for r in rows if r["event_type"].startswith("external_")]
    assert [(int(r["tick"]), r["entity_id"], r["outcome"]) for r in external] == [
        (1, "credential-b", "expired"),
        (2, "service-b", "interrupted"),
        (3, "credential-b", "renewed"),
        (4, "service-b", "restored"),
        (7, "credential-b", "expired"),
    ]
    assert all(r["source_module"] == "environment.model" and r["action_id"] == "" for r in external)
    facts = [json.loads(r["payload_json"]) for r in external]
    assert [(f["intrinsic_before"], f["intrinsic_after"]) for f in facts] == [
        (True, False),
        (True, False),
        (False, True),
        (False, True),
        (True, False),
    ]
    assert [f["availability_after"]["operational_mission_count"] for f in facts] == [1, 1, 1, 2, 1]
    for row in rows:
        if row["event_type"] in ("observation", "defender_decision"):
            assert "credential-b" not in row["payload_json"]
    if defender == "static_review":
        outcomes = [r["outcome"] for r in rows if r["event_type"] == "guarded_review"]
        assert "approved" in outcomes and "unauthorized" in outcomes and "executed" not in outcomes
    result = command(
        "metrics",
        str(run),
        "--mission-collateral",
        "--mission-recovery",
        "--critical-outage",
        "--user-service-friction",
    )
    assert result["execution_identity_assured"] and result["semantic_content_valid"]
    metrics = result["metrics"]["guarded_review"]
    cost = metrics["mission_collateral"]
    assert cost["per_action"] == [] and cost["weighted_cost"] == 0
    assert [(e["event_id"], e["weighted_loss"]) for e in cost["scripted_credential_events"]] == [
        ("expiry-b", 1.5),
        ("renewal-b", 0.0),
        ("second-expiry-b", 1.0),
    ]
    assert cost["unattributed_weighted_loss"] == 2.5
    assert all(e["weighted_loss"] == 0 for e in cost["scripted_service_events"])
    rec = metrics["mission_recovery"]
    assert rec["transition_model"] == "guarded_execution_rollback_and_scripted_dependency_changes"
    spells = rec["per_mission"][1]["spells"]
    assert [(s["onset_tick"], s["restored_tick"]) for s in spells] == [(1, 4), (7, None)]
    assert metrics["mission_availability"]["unavailable_mission_ticks"] == 5
    assert metrics["user_service_friction"]["unavailable_service_ticks"] == 5


@pytest.mark.reproducibility
def test_rehashed_credential_renewal_cannot_claim_service_recovery(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    run = Path(
        command(*_args(isolated_workspace, "static_review", CREDENTIAL_LIFECYCLE_FILE))["run_dir"]
    )
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    renewal = next(row for row in rows if row["outcome"] == "renewed")
    restored = next(row for row in rows if row["outcome"] == "restored")
    payload = json.loads(renewal["payload_json"])
    payload["availability_after"] = json.loads(restored["payload_json"])["availability_after"]
    renewal["payload_json"] = canonical_json_bytes(payload).decode().strip()
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)
    assert not command("verify", str(run), code=1)["semantic_content_valid"]
    assert command("metrics", str(run), "--mission-collateral", code=1).get("metrics") is None
