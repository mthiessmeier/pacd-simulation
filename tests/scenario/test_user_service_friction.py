"""Hand-check MIS-006 against synthetic clocks and authenticated guarded episodes."""

from fractions import Fraction

import pytest
from conftest import CONFIG_ROOT, IsolatedWorkspace

from pacd_sim.environment.availability import evaluate_availability
from pacd_sim.harness import run as harness
from pacd_sim.metrics.user_service_friction import GuardedStatePoint, user_service_friction
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.guarded_review import guarded_state_point

from .test_approval_burden import Command


def point(
    tick: int, sessions: tuple[str, ...] = (), services: tuple[str, ...] = ()
) -> GuardedStatePoint:
    return GuardedStatePoint(tick, (), isolated_sessions=sessions, unavailable_services=services)


def test_initial_outage_overlap_and_same_tick_recovery() -> None:
    timeline = [
        point(0, services=("b",)),
        point(2, ("s",), ("a", "b")),
        point(3, ("s",), ("a", "b")),
        point(5, services=("b",)),
        point(5, ("s",), ("b",)),
        point(5, services=("b",)),
        point(8),
    ]
    report = user_service_friction(("s",), ("b", "a"), timeline, 8)
    assert (report["isolated_session_ticks"], report["unavailable_service_ticks"]) == (3, 11)
    assert report["weighted_friction_ticks"] == 14
    assert report["possible_weighted_ticks"] == 24
    assert report["friction_fraction_exact"] == "7/12"
    assert report["per_session"] == [
        dict(
            session_id="s",
            initially_affected=False,
            onset_count=2,
            recovery_count=2,
            affected_ticks=3,
            affected_at_horizon=False,
        )
    ]
    assert report["per_service"] == [
        dict(
            service_id="a",
            initially_affected=False,
            onset_count=1,
            recovery_count=1,
            affected_ticks=3,
            affected_at_horizon=False,
        ),
        dict(
            service_id="b",
            initially_affected=True,
            onset_count=0,
            recovery_count=1,
            affected_ticks=8,
            affected_at_horizon=False,
        ),
    ]


def test_an_inactive_session_is_not_an_isolation() -> None:
    cfg = harness.load_yaml_config(
        CONFIG_ROOT / "scenarios" / "diagnostic_service_topology_nominal.yaml"
    )
    state = harness._build_environment(cfg, str(cfg["protocol_version"]))
    first, second = state.sessions
    state = state.model_copy(
        update={"sessions": (first.model_copy(update={"active": False}), second)}
    )
    observed = guarded_state_point(state, evaluate_availability(state))
    assert observed.isolated_sessions == ()
    assert observed.unavailable_services == ("service-local",)


@pytest.mark.parametrize(
    ("clock", "sessions", "services", "horizon"),
    [
        ([point(1)], (), (), 8),
        ([point(0), point(3), point(2)], (), (), 8),
        ([point(0), point(9)], (), (), 8),
        ([point(0, ("s", "s"))], ("s",), (), 8),
        ([point(0, services=("missing",))], (), ("a",), 8),
        ([point(0)], ("s", "s"), (), 8),
    ],
)
def test_invalid_exposure_is_rejected(
    clock: list[GuardedStatePoint],
    sessions: tuple[str, ...],
    services: tuple[str, ...],
    horizon: int,
) -> None:
    with pytest.raises(ValueError):
        user_service_friction(sessions, services, clock, horizon)


@pytest.mark.parametrize(("horizon", "sessions"), [(0, ("s",)), (8, ())])
def test_zero_exposure_has_an_undefined_fraction(horizon: int, sessions: tuple[str, ...]) -> None:
    view = user_service_friction(sessions, (), [point(0)], horizon)
    assert view["weighted_friction_ticks"] == view["possible_weighted_ticks"] == 0
    assert view["friction_fraction_exact"] is None


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("case", "guard", "isolated", "down", "possible"),
    [
        ("guarded_adverse", "static_review", 4, 4, 16),
        ("guarded_adverse", "pacd_corroborated_review", 3, 3, 16),
        ("collateral_review_denied", "static_review", 0, 0, 16),
        ("service_topology_nominal", "static_review", 2, 2, 40),
        ("service_topology_cloud_down", "static_review", 2, 18, 40),
        ("service_topology_cloud_down", "pacd_corroborated_review", 0, 16, 40),
        ("mission_recovery_rollback", "static_review", 0, 0, 32),
    ],
)
def test_verified_entity_exposure(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    case: str,
    guard: str,
    isolated: int,
    down: int,
    possible: int,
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
    )["run_dir"]
    previous = command("metrics", run, "--mission-collateral")
    measured = command("metrics", run, "--mission-collateral", "--user-service-friction")
    assert measured["semantic_content_valid"] and measured["execution_identity_assured"]
    assert measured["metrics_sha256"] == canonical_sha256(measured["metrics"])
    results = measured["metrics"]["guarded_review"]
    view = results.pop("user_service_friction")
    assert canonical_json_bytes(measured["metrics"]) == canonical_json_bytes(previous["metrics"])
    assert (view["isolated_session_ticks"], view["unavailable_service_ticks"]) == (isolated, down)
    assert (view["weighted_friction_ticks"], view["possible_weighted_ticks"]) == (
        isolated + down,
        possible,
    )
    assert view["friction_fraction_exact"] == str(Fraction(isolated + down, possible))
    assert view["unmeasured_components"] == ["reauthentication", "access_denial"]
    if case == "service_topology_nominal":
        assert results["mission_collateral"]["weighted_cost"] == 0
    if case == "mission_recovery_rollback":
        for key in ("per_session", "per_service"):
            first, second = view[key]
            assert (first["onset_count"], first["recovery_count"], first["affected_ticks"]) == (
                1,
                1,
                0,
            )
            assert second["onset_count"] == second["recovery_count"] == 0
