"""Prospective impairment study through pinned development commands."""

import runpy
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT, IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import PASSIVE_QUALITY
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_telemetry_delay import _enroll

_FLAG = "--telemetry-quality"
_CLEAR = "diagnostic_sensor_clear"


def _plan(repo: Path) -> ComparisonPlan:
    planner = runpy.run_path(str(REPO_ROOT / "docs/work_orders/passive_plan.py"))
    plan: ComparisonPlan = planner["passive_plan"](repo, quality=True)
    assert len(plan.attempts) == 17
    assert len({a.invocation_id for a in plan.attempts}) == 17
    assert plan.attempts[-1].expected == plan.attempts[5].expected
    with pytest.raises(ValueError, match="separate plans"):
        planner["passive_plan"](repo, quality=True, include_half=True)
    return plan


def _check_comparison(group: dict[str, Any]) -> None:
    assert group["all_matched"]
    points = group["points"]
    assert set(points) == set(PASSIVE_QUALITY)
    ref = points[_CLEAR]
    baseline = ref["observed"]
    assert baseline["delivered"] == 14
    assert baseline["quiet_delivered"] == 2
    assert baseline["not_covered"] == 4
    expected_streams = baseline["scheduled_streams"]
    assert ref["streams_sha256"] == canonical_sha256(expected_streams)
    assert len({r["component_seed_hex"] for r in expected_streams}) == 14
    for name, point in points.items():
        assert point["eligibility"] == "observed"
        assert point["common_sha256"] == ref["common_sha256"]
        assert point["streams_sha256"] == ref["streams_sha256"]
        repeated = group["seed"] == 424242 and name == "diagnostic_sensor_noisy"
        assert point["declared"] == (2 if repeated else 1)
        assert point["status_counts"] == {"COMPLETED": point["declared"]}
        assert point["distinct_verified_results"] == 1
        assert len({r["measurement_sha256"] for r in point["attempts"]}) == 1
        assert len({r["run_id"] for r in point["attempts"]}) == point["declared"]
        observed = point["observed"]
        assert observed["scheduled_streams"] == expected_streams
        assert observed["covered"] == 14 and observed["declared_opportunities"] == 18
        sensors = observed["by_sensor"]
        assert len(sensors) == 6
        for key in ("delivered", "quiet_delivered", "lost", "censored", "submitted_candidates"):
            assert observed[key] == sum(s[key] for s in sensors)
        for sensor in sensors:
            assert sensor["covered"] + sensor["not_covered"] == 3
            assert sensor["covered"] == sensor["due_in_window"] + sensor["censored"]
            assert "loss_fraction" not in sensor and "quiet_fraction" not in sensor
            assert sensor["lost"] + sensor["delivered"] == sensor["due_in_window"]
            assert sensor["quiet_delivered"] <= sensor["delivered"]
        assert observed["attribution"]["executions"]["total"] == 0
        assert "stale_fraction" not in observed["attribution"]["executions"]
        assert not observed["due_by_tick"][0]["delivered"]
        assert observed["due_by_tick"][0]["none_due"]
        if name == _CLEAR:
            continue
        contrast = group["contrasts"][name]
        assert contrast["status"] == "matched"
        delta = contrast["change"]
        assert "changed_signal_fraction" not in contrast
        assert set(delta) == {"delivered", "submitted_candidates"}
        assert contrast["paired_deliveries"] == observed["delivered"]
        signals = contrast["different_signals"]
        stage = observed["attribution"]["candidates"]
        assert "stale_fraction" not in stage
        assert delta["delivered"] == observed["delivered"] - 14
        assert delta["submitted_candidates"] == (
            observed["submitted_candidates"] - baseline["submitted_candidates"]
        )
        if name.endswith("boundary"):
            assert observed["due_by_tick"][8]["delivered"] == 4
            assert observed["fresh_at_delivery"] == 14
            assert stage["fresh"] == stage["total"] > 0
        if name.endswith("late"):
            assert observed["delivered"] == observed["stale_at_delivery"] == 10
            assert observed["lost"] == 0 and observed["censored"] == 4
            assert stage["stale"] == stage["total"] > 0
        if name.endswith("blackout"):
            assert contrast["paired_deliveries"] == 0
            assert observed["lost"] == 14 and observed["quiet_delivered"] == 0
            assert all(r["delivered"] == r["quiet_delivered"] == 0 for r in sensors)
            assert all(r["lost"] == r["due_in_window"] for r in sensors)
            assert observed["due_by_tick"][1]["lost"] == 5
            assert not observed["due_by_tick"][1]["none_due"]
            assert not observed["attribution"]["readings"]
            assert stage["total"] == 0
        if name.endswith("lossy"):
            assert observed["lost"] == 7 and observed["quiet_delivered"] == (
                2 if group["seed"] == 424242 else 0
            )
            assert observed["lost"] + observed["delivered"] == 14
        if name.endswith("untrusted"):
            assert (
                sum(s["failed_integrity"] for s in sensors) == 3
                and delta["submitted_candidates"] == 0
            )
        else:
            assert not any(s["failed_integrity"] for s in sensors)
        if name.endswith("noisy"):
            assert signals == 14
        elif name.endswith("inverted"):
            assert signals == 3 and observed["quiet_delivered"] == baseline["quiet_delivered"] + 3
        else:
            assert signals == 0


@pytest.mark.scenario
def test_eight_controls_two_seeds_and_repeat(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _plan(ws.repo_root)
    args, launch = _enroll(ws, plan, command)
    for i in range(17):
        launch(i)
    report = command("metrics", *args, _FLAG)
    assert report.pop("report_sha256") == canonical_sha256(report)
    grid = report.pop("telemetry_quality")
    assert grid["format"] == "pacd-passive-telemetry-quality-v1"
    assert grid["declared_slots"] == 17 and not grid["outside_grid"]
    first, second = grid["comparisons"]
    assert first["seed"] == 424242 and second["seed"] == 424243
    for group in (first, second):
        _check_comparison(group)
    assert first["points"][_CLEAR]["streams_sha256"] != second["points"][_CLEAR]["streams_sha256"]
    legacy = command("metrics", *args)
    assert legacy.pop("report_sha256") == canonical_sha256(legacy)
    assert canonical_json_bytes(legacy) == canonical_json_bytes(report)
    combined = command("metrics", *args, _FLAG, "--telemetry-delay", "--telemetry-degradation")
    assert combined["telemetry_quality"] == grid
    assert not combined["telemetry_delay"]["curves"]
    assert not combined["telemetry_degradation"]["curves"]


@pytest.mark.negative
def test_missing_reference_bad_pin_and_corrupted_partner(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    args, launch = _enroll(ws, _plan(ws.repo_root), command)
    selected = launch(1)
    for invalid in ([str(selected)], args[:2], [*args[:3], "0" * 64]):
        assert "telemetry_quality" not in command("metrics", *invalid, _FLAG, code=2)
    grid = command("metrics", *args, _FLAG)["telemetry_quality"]
    first, second = grid["comparisons"]
    assert grid["declared_slots"] == 17
    assert all(c["status"] == "reference_unavailable" for c in first["contrasts"].values())
    assert all(p["eligibility"] == "unobserved" for p in second["points"].values())
    launch(0)
    launch(2)
    (selected / "derived/episode_summary.csv").write_bytes(b"damaged test fixture")
    report = command("metrics", *args, _FLAG)
    assert report["status_counts"] == {
        "COMPLETED": 2,
        "INVALID": 1,
        "INCOMPLETE": 14,
        "TIMED_OUT": 0,
        "FAILED": 0,
    }
    first = report["telemetry_quality"]["comparisons"][0]
    assert not first["all_matched"]
    assert first["points"]["diagnostic_sensor_boundary"]["observed"] is None
    assert first["contrasts"]["diagnostic_sensor_boundary"] == {
        "status": "partner_unavailable",
        "change": None,
    }
    assert first["contrasts"]["diagnostic_sensor_late"]["status"] == "matched"
