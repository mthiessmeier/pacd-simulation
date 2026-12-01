"""Harm tails, censoring and repeated development seeds in the verified mission view."""

from typing import Any, cast

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import MISSION_METRIC_FILE
from pacd_sim.harness import run as harness
from pacd_sim.metrics.native_mission import native_mission
from pacd_sim.metrics.recovery_distribution import (
    planned_recovery_distributions,
    recovery_distribution,
)
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command


def test_long_and_censored_spells_remain_visible() -> None:
    weights = {"a": 0.5, "b": 0.5}
    points = [
        (0, ("a", "b")),
        (1, ("b",)),
        (2, ("a", "b")),
        (3, ("b",)),
        (4, ("a", "b")),
        (5, ("a",)),
        (6, ()),
        (13, ("b",)),
    ]
    result = cast(
        dict[str, Any], recovery_distribution(native_mission(weights, points, 18))["census"]
    )
    assert result["completed_duration_histogram"] == [
        {"ticks": 1, "spells": 2},
        {"ticks": 8, "spells": 1},
    ]
    assert result["total_spells"] == 4 and result["mean_completed_ticks_exact"] == "10/3"
    assert result["median_completed_ticks_exact"] == "1" and result["maximum_completed_ticks"] == 8
    assert result["longest_completed_spells"] == [
        {"mission_id": "b", "spell": 1, "onset_tick": 5, "restored_tick": 13}
    ]
    assert result["censored_counts"] == {"left": 0, "right": 1, "both": 0}
    assert result["censored_spells"] == [
        {
            "mission_id": "a",
            "spell": 3,
            "censoring": "right",
            "onset_tick": 6,
            "restored_tick": None,
            "observed_lower_bound_ticks": 12,
        }
    ]
    assert result["maximum_all_spells_lower_bound_ticks"] == 12
    assert result["maximum_all_spells_exact_ticks"] is None


def test_empty_ties_and_unobserved_onset() -> None:
    weights = {"a": 0.5, "b": 0.5}

    def census(points: list[tuple[int, tuple[str, ...]]], horizon: int) -> dict[str, Any]:
        return cast(
            dict[str, Any],
            recovery_distribution(native_mission(weights, points, horizon))["census"],
        )

    empty = census([(0, ("a", "b"))], 9)
    assert empty["total_spells"] == 0 and empty["mean_completed_ticks_exact"] is None
    assert empty["maximum_all_spells_lower_bound_ticks"] is None
    assert recovery_distribution(native_mission(None, [], 9))["census"] is None
    tied = census([(0, ("a", "b")), (2, ()), (2, ("a", "b"))], 3)
    assert (
        tied["maximum_all_spells_exact_ticks"] == 0 and len(tied["longest_completed_spells"]) == 2
    )
    bounds = census([(0, ()), (4, ("a",))], 9)
    assert bounds["censored_counts"] == {"left": 1, "right": 0, "both": 1}
    assert bounds["maximum_all_spells_lower_bound_ticks"] == 9 and bounds["completed_spells"] == 0
    even = census([(0, ("a", "b")), (1, ()), (3, ("a",)), (4, ("a", "b"))], 5)
    assert (
        even["median_completed_ticks_exact"] == "5/2"
        and even["maximum_all_spells_exact_ticks"] == 3
    )


@pytest.mark.reproducibility
def test_plan_separates_repeats_and_failed_slots(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    scenario = ws.config_root / "scenarios/diagnostic_service_interruptions.yaml"
    hashes = harness.validate_diagnostic_configuration_files(
        ws.repo_root,
        scenario_file=scenario.name,
        defender_file="static_review.yaml",
        metric_file=MISSION_METRIC_FILE,
    )
    expected = {
        "scenario": scenario.stem,
        "condition": "static_signal_review_v1",
        "code_commit": git_commit(ws.repo_root),
        "config_sha256": hashes["config_hash"],
        "events_sha256": canonical_sha256(harness.load_yaml_config(scenario)["events"]),
        "seed_registry_sha256": hashes["seed_registry_hash"],
    }
    slots = [
        {"attempt_id": f"slot-{i}", "invocation_id": f"{i:032x}", "seed": seed}
        for i, seed in enumerate([424242, 424242, 424242, 424242, 424243], 1)
    ]
    plan = ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v1",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "attempts": [
                dict(s, cell_id=f"recovery-{i}", comparison_mode="controlled", expected=expected)
                for i, s in enumerate(slots)
            ],
        }
    )
    path = ws.root / "tail-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    inlet = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    flag = "--recovery-distribution"
    runs = [
        command(
            "diagnostic",
            "--scenario",
            str(scenario),
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
            "--metrics",
            str(ws.config_root / "metrics" / MISSION_METRIC_FILE),
            *inlet,
            "--invocation-id",
            a.invocation_id,
        )["run_dir"]
        for a in plan.attempts[:2]
    ]
    failed = harness._create_invocation_ownership(
        ws.output_root, ws.root, 424242, invocation_id=plan.attempts[2].invocation_id, plan=plan
    )
    harness._retain_interrupted_evidence(ws.root, failed, RuntimeError("synthetic interruption"))
    base = command("metrics", *inlet)
    assert "planned_recovery_distributions" not in base
    result = command("metrics", *inlet, flag)
    repeat, absent = result["planned_recovery_distributions"]["cells"]
    assert repeat["status_counts"] == {"COMPLETED": 2, "FAILED": 1, "INCOMPLETE": 1}
    assert repeat["distinct_native_results"] == 1 and len(repeat["slots"]) == 4
    assert absent["status"] == "no_verified_native_profile" and absent["distribution"] is None
    for i, run in enumerate(runs):
        single = command("metrics", run, flag)
        assert single["metrics_sha256"] == result["attempts"][i]["metrics_sha256"]
        assert single["metrics"]["recovery_distribution"] == repeat["distribution"]
    assert all(a["metrics"] is None for a in result["attempts"][2:])
    unpinned = command("metrics", "--plan", str(path), flag, code=2)
    assert unpinned["status"] == "INVALID" and "pinned plan or register" in unpinned["reason"]
    assert "planned_recovery_distributions" not in unpinned

    rows = result["attempts"]
    # A divergent result under the exact same declared inputs cannot become a replicate.
    other = native_mission({"a": 1}, [(0, ("a",))], 5)
    altered = rows[1] | {
        "metrics": rows[1]["metrics"]
        | {
            "mission_measurements": other.model_dump(),
            "recovery_distribution": recovery_distribution(other),
        }
    }
    challenged = planned_recovery_distributions(plan, [rows[0], altered, *rows[2:]])
    cells = challenged["cells"]
    assert isinstance(cells, list)
    assert cells[0]["status"] == "discordant_verified_replays" and cells[0]["distribution"] is None
