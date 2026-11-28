"""Configured shared service failures and mission continuity in the guarded simulator."""

from itertools import product
from pathlib import Path

import pytest
from conftest import CONFIG_ROOT, IsolatedWorkspace

from pacd_sim.constants import SERVICE_TOPOLOGY_FILES
from pacd_sim.environment.availability import evaluate_availability
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_sha256

from .test_approval_burden import Command

NOMINAL, SAAS_DOWN, CLOUD_DOWN = SERVICE_TOPOLOGY_FILES


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("filename", "failed"),
    [(NOMINAL, None), (SAAS_DOWN, "asset-saas"), (CLOUD_DOWN, "asset-cloud")],
)
def test_matched_fixtures_and_graph_kinds(filename: str, failed: str | None) -> None:
    root = CONFIG_ROOT / "scenarios"
    expected = harness.load_yaml_config(root / NOMINAL)
    expected["name"] = Path(filename).stem
    assets = expected["assets"]
    assert isinstance(assets, list)
    for asset in assets:
        assert asset["available"] is True
        asset["available"] = asset["id"] != failed
    cfg = harness.load_yaml_config(root / filename)
    assert cfg == expected
    state = harness._build_environment(cfg, str(cfg["protocol_version"]))
    for multi in (False, True):
        graph = state.to_graph(multigraph=multi)
        assert {
            node: data["kind"]
            for node, data in graph.nodes(data=True)
            if data["entity_type"] == "asset"
        } == {
            "asset-app": "synthetic_mission_critical_application",
            "asset-cloud": "synthetic_cloud_service",
            "asset-endpoint": "synthetic_endpoint",
            "asset-saas": "synthetic_saas",
        }
        assert {
            (a, b)
            for a, b, data in graph.edges(data=True)
            if data["relationship"] == "depends_on" and data["weight"] == 1.0
        } == {
            ("session-a", "asset-endpoint"),
            ("asset-endpoint", "service-local"),
            ("asset-cloud", "asset-saas"),
            ("asset-saas", "service-saas"),
            ("asset-cloud", "asset-app"),
            ("asset-app", "service-app"),
        }
        assert {
            (a, b)
            for a, b, data in graph.edges(data=True)
            if data["relationship"] == "supports_mission"
        } == {
            ("service-local", "mission-operations"),
            ("service-saas", "mission-operations"),
            ("service-app", "mission-command"),
        }


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("cloud", "saas", "endpoint", "app"), tuple(product((False, True), repeat=4))
)
def test_shared_dependency_and_alternative_service_while_isolated(
    cloud: bool, saas: bool, endpoint: bool, app: bool
) -> None:
    cfg = harness.load_yaml_config(CONFIG_ROOT / "scenarios" / NOMINAL)
    assets = cfg["assets"]
    assert isinstance(assets, list)
    flags = {"asset-cloud": cloud, "asset-saas": saas, "asset-endpoint": endpoint, "asset-app": app}
    for asset in assets:
        asset["available"] = flags[asset["id"]]
    state = harness._build_environment(cfg, str(cfg["protocol_version"]))
    session = state.sessions[0]
    assert session.id == "session-a"
    isolated = state.isolate_session(session.id)
    for current, session_up in ((state, True), (isolated, False)):
        local_up = endpoint and session_up
        hosted_up = saas and cloud
        app_up = app and cloud
        expected = {
            "session-a": session_up,
            "asset-cloud": cloud,
            "asset-saas": hosted_up,
            "asset-app": app_up,
            "asset-endpoint": local_up,
            "service-local": local_up,
            "service-saas": hosted_up,
            "service-app": app_up,
            "mission-operations": local_up or hosted_up,
            "mission-command": app_up,
        }
        report = evaluate_availability(current)
        assert set(report.unavailable_entity_ids) == {key for key, up in expected.items() if not up}
        assert (current.assets, current.services) == (state.assets, state.services)
    assert canonical_sha256(isolated.restore_session(session)) == canonical_sha256(state)


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    ("filename", "defender", "command_ticks", "operations_ticks"),
    [
        (NOMINAL, "static_review", 8, 8),
        (NOMINAL, "pacd_corroborated_review", 8, 8),
        (SAAS_DOWN, "static_review", 8, 6),
        (SAAS_DOWN, "pacd_corroborated_review", 8, 8),
        (CLOUD_DOWN, "static_review", 0, 6),
        (CLOUD_DOWN, "pacd_corroborated_review", 0, 8),
    ],
)
def test_verified_exposure_and_outage_intervals(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    filename: str,
    defender: str,
    command_ticks: int,
    operations_ticks: int,
) -> None:
    root = isolated_workspace.config_root
    run = command(
        "diagnostic",
        "--scenario",
        str(root / "scenarios" / filename),
        "--baseline",
        str(root / "defenders" / f"{defender}.yaml"),
        "--seed",
        "424242",
    )
    result = command("metrics", run["run_dir"], "--function-availability", "--mission-recovery")
    assert result["semantic_content_valid"] and result["execution_identity_assured"]
    guarded = result["metrics"]["guarded_review"]
    assert guarded["outcome_event_counts"].get("verified", 0) == int(defender == "static_review")
    view = guarded["function_availability"]
    expected = [("mission-command", command_ticks), ("mission-operations", operations_ticks)]
    assert view["per_mission"] == [
        dict(
            mission_id=key, available_ticks=ticks, possible_ticks=8, availability_fraction=ticks / 8
        )
        for key, ticks in expected
    ]
    assert (view["available_function_ticks"], view["possible_function_ticks"]) == (
        command_ticks + operations_ticks,
        16,
    )
    for row, (key, ticks) in zip(guarded["mission_recovery"]["per_mission"], expected, strict=True):
        assert row["mission_id"] == key
        if ticks == 8:
            assert row["spells"] == []
        else:
            (spell,) = row["spells"]
            assert spell["observed_ticks"] == 8 - ticks
            assert spell["onset_tick"] == (None if ticks == 0 else ticks)
            assert spell["restored_tick"] is None
