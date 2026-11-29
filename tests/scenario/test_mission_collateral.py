"""Charge verified guarded outages while retaining background mission loss."""

import json
import shutil
from pathlib import Path

import pytest
from conftest import CONFIG_ROOT, IsolatedWorkspace

from pacd_sim.constants import (
    COLLATERAL_DENIED_FILE,
    DIAGNOSTIC_SCENARIO_FILES,
    PROFILE_BELIEFS_FILE,
    PROFILE_DECAY_FILE,
    SERVICE_TOPOLOGY_FILES,
)
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.metrics.mission_impact import MissionAction, MissionPoint, mission_collateral
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.evidence_validation import _select_controlled_yaml

from .test_approval_burden import Command


def test_first_loss_owns_ticks_until_restoration() -> None:
    first = MissionAction("request-a", "action-a", "execution-a")
    second = MissionAction("request-b", "action-b", "execution-b")
    points = [
        MissionPoint(0, ("a", "b")),
        MissionPoint(2, ("b",), first),
        MissionPoint(4, (), second),
        MissionPoint(5, ("b",), second, rollback=True),
        MissionPoint(7, ("a", "b"), first, rollback=True),
    ]
    report = mission_collateral({"a": 0.25, "b": 0.5, "c": 0.125}, points, 8)
    assert report["per_action"] == [
        dict(
            request_digest="request-a",
            action_id="action-a",
            execution_id="execution-a",
            rolled_back=True,
            attributed_ticks_by_mission={"a": 5},
            weighted_cost=1.25,
        ),
        dict(
            request_digest="request-b",
            action_id="action-b",
            execution_id="execution-b",
            rolled_back=True,
            attributed_ticks_by_mission={"b": 1},
            weighted_cost=0.5,
        ),
    ]
    assert report["weighted_cost"] == 1.75
    assert report["unattributed_weighted_loss"] == 1
    assert report["possible_weighted_ticks"] == 7
    assert report["cost_fraction_exact"] == "1/4"


@pytest.mark.parametrize(("weight", "horizon"), [(0.5, 0), (0.0, 8)])
def test_zero_exposure_retains_a_null_fraction(weight: float, horizon: int) -> None:
    action = MissionAction("request", "action", "execution")
    result = mission_collateral(
        {"m": weight}, [MissionPoint(0, ("m",)), MissionPoint(0, (), action)], horizon
    )
    assert result["cost_fraction_exact"] is None
    assert result["weighted_cost"] == 0
    assert result["per_mission"] == [
        dict(mission_id="m", criticality=weight, attributed_ticks=horizon, unattributed_ticks=0)
    ]


def test_adverse_control_changes_only_the_review_response_and_fixture_name() -> None:
    root = CONFIG_ROOT / "scenarios"
    approved = load_yaml_config(root / "diagnostic_guarded_adverse.yaml")
    denied = load_yaml_config(root / "diagnostic_collateral_review_denied.yaml")
    assert denied.pop("name") == "diagnostic_collateral_review_denied"
    assert approved.pop("name") == "diagnostic_guarded_adverse"
    guard = denied["guarded_review"]
    assert isinstance(guard, dict) and guard["response"] == "deny"
    guard["response"] = "approve"
    assert approved == denied


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("case", "guard", "cost", "background", "dispatch", "rollback"),
    [
        ("guarded_adverse", "static_review", 3.2, 0, True, False),
        ("guarded_adverse", "pacd_corroborated_review", 2.4, 0, True, False),
        ("collateral_review_denied", "static_review", 0, 0, False, False),
        ("service_topology_cloud_down", "static_review", 1, 4, True, False),
        ("service_topology_cloud_down", "pacd_corroborated_review", 0, 4, False, False),
        ("mission_recovery_rollback", "static_review", 0, 0, True, True),
    ],
)
def test_verified_cost_and_dispatch_binding(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    case: str,
    guard: str,
    cost: float,
    background: float,
    dispatch: bool,
    rollback: bool,
) -> None:
    root = isolated_workspace.config_root
    run = command(
        "diagnostic",
        "--scenario",
        str(root / "scenarios" / f"diagnostic_{case}.yaml"),
        "--baseline",
        str(root / "defenders" / f"{guard}.yaml"),
        "--seed",
        "424242",
    )
    run_dir = run["run_dir"]
    previous = command("metrics", run_dir, "--mission-impact")
    result = command("metrics", run_dir, "--mission-impact", "--mission-collateral")
    assert result["semantic_content_valid"] and result["execution_identity_assured"]
    assert canonical_sha256(result["metrics"]) == result["metrics_sha256"]
    guarded = result["metrics"]["guarded_review"]
    view = guarded.pop("mission_collateral")
    assert canonical_json_bytes(previous["metrics"]) == canonical_json_bytes(result["metrics"])
    assert (view["weighted_cost"], view["unattributed_weighted_loss"]) == (cost, background)
    assert guarded["mission_impact"]["weighted_loss"] == pytest.approx(cost + background)
    assert bool(view["per_action"]) == dispatch
    raw = [
        json.loads(line) for line in (Path(run_dir) / "raw/events.jsonl").read_bytes().splitlines()
    ]
    verified = [
        json.loads(row["payload_json"])
        for row in raw
        if row["event_type"] == "guarded_review" and row["outcome"] == "verified"
    ]
    for action, event in zip(view["per_action"], verified, strict=True):
        assert action["request_digest"] == event["request_digest"]
        assert action["action_id"] == event["verification"]["action_id"]
        assert action["execution_id"] == event["verification"]["execution_id"]
        assert action["rolled_back"] is rollback


@pytest.mark.parametrize(
    ("absent", "target"),
    [
        (
            (COLLATERAL_DENIED_FILE, PROFILE_BELIEFS_FILE, PROFILE_DECAY_FILE),
            SERVICE_TOPOLOGY_FILES[-1],
        ),
        ((PROFILE_BELIEFS_FILE, PROFILE_DECAY_FILE), COLLATERAL_DENIED_FILE),
        ((PROFILE_DECAY_FILE,), PROFILE_BELIEFS_FILE),
    ],
)
def test_previous_producer_can_resolve_its_last_governed_scenario(
    tmp_path: Path, absent: tuple[str, ...], target: str
) -> None:
    # A producer can only supply the fixtures that existed at its revision.
    root = CONFIG_ROOT / "scenarios"
    for filename in DIAGNOSTIC_SCENARIO_FILES:
        if filename not in absent:
            shutil.copyfile(root / filename, tmp_path / filename)
    expected = load_yaml_config(root / target)
    assert _select_controlled_yaml(
        tmp_path, DIAGNOSTIC_SCENARIO_FILES, canonical_sha256(expected), "scenario"
    ) == (target, expected)
