"""Actual sensor-loss grid, failed slots, matched context and observed zero."""

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import ATTRIBUTED_METRIC_FILE, SENSING_EVIDENCE_FILE
from pacd_sim.harness import run as harness
from pacd_sim.metrics.telemetry_degradation import (
    MatchedLossInput,
    matched_loss_input,
    telemetry_degradation,
)
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command

SCENARIOS = (
    "diagnostic_sensor_fabric",
    "diagnostic_sensor_half_delivery",
    "diagnostic_sensor_outage",
)


def _inputs(ws: IsolatedWorkspace, name: str, metric: str) -> dict[str, object]:
    hashes = harness.validate_diagnostic_configuration_files(
        ws.repo_root,
        scenario_file=name + ".yaml",
        defender_file="static_review.yaml",
        metric_file=metric,
    )
    return {
        "scenario": name,
        "condition": "static_signal_review_v1",
        "code_commit": git_commit(ws.repo_root),
        "config_sha256": hashes["config_hash"],
        "seed_registry_sha256": hashes["seed_registry_hash"],
        "events_sha256": canonical_sha256(
            harness.load_yaml_config(ws.config_root / "scenarios" / (name + ".yaml"))["events"]
        ),
    }


@pytest.mark.negative
@pytest.mark.parametrize("repeat", [0, 1])
def test_completed_repeat_with_an_incompatible_profile_withholds_that_loss_point(
    isolated_workspace: IsolatedWorkspace, command: Command, repeat: int
) -> None:
    ws = isolated_workspace
    profiles = [SENSING_EVIDENCE_FILE, SENSING_EVIDENCE_FILE, ATTRIBUTED_METRIC_FILE]
    scenarios = [SCENARIOS[0], SCENARIOS[1], SCENARIOS[repeat]]
    plan = ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v1",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "attempts": [
                {
                    "attempt_id": f"reading-{i}",
                    "invocation_id": f"{i:032x}",
                    "seed": 424242,
                    "cell_id": f"cell-{i}",
                    "comparison_mode": "controlled",
                    "expected": _inputs(ws, name, metric),
                }
                for i, (name, metric) in enumerate(zip(scenarios, profiles, strict=True), 1)
            ],
        }
    )
    path = ws.root / "profile-controls.json"
    path.write_bytes(canonical_json_bytes(plan))
    pin = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    read = ["metrics", *pin, "--telemetry-degradation"]
    for i, attempt in enumerate(plan.attempts):
        if i == 2:
            # A missing repeat is retained and cannot supply a conflicting observation.
            earlier = command(*read)
            curve = earlier["telemetry_degradation"]["curves"][0]
            assert curve["points"][repeat]["status_counts"] == {"COMPLETED": 1, "INCOMPLETE": 1}
            assert curve["points"][1]["change_from_nominal"]["delivered"] == -4
        result = command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / (scenarios[i] + ".yaml")),
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
            "--metrics",
            str(ws.config_root / "metrics" / profiles[i]),
            "--seed",
            str(attempt.seed),
            *pin,
            "--invocation-id",
            attempt.invocation_id,
        )
        assert command("verify", result["run_dir"])["valid"]
    report = command(*read)
    assert all(row["status"] == "COMPLETED" and row["metrics"] for row in report["attempts"])
    assert report["completion_fraction"]["numerator"] == 3
    assert report["completion_fraction"]["denominator"] == 3
    grid = report["telemetry_degradation"]
    assert grid["declared_slots"] == 3
    (curve,) = grid["curves"]
    point = curve["points"][repeat]
    assert point["status_counts"] == {"COMPLETED": 2}
    assert point["distinct_verified_results"] == 1
    assert [slot["reason"] for slot in point["attempts"]] == [
        "verified_loss_point",
        "unqualified_loss_or_measurement_profile",
    ]
    assert point["eligibility"] == "unqualified"
    assert point["observed"] is None and point["change_from_nominal"] is None
    assert curve["points"][1 - repeat]["eligibility"] == "observed"
    if repeat == 0:
        assert curve["status"] == "unobserved_nominal"
        assert all(p["change_from_nominal"] is None for p in curve["points"])
    else:
        assert curve["status"] == "partial"
        assert curve["points"][0]["change_from_nominal"]["delivered"] == 0
    assert command(*read) == report


@pytest.mark.reproducibility
def test_verified_three_point_loss_grid_and_adverse_slots(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    expected = {name: _inputs(ws, name, SENSING_EVIDENCE_FILE) for name in SCENARIOS}
    entries = [(s, seed) for seed in (424242, 424243) for s in SCENARIOS]
    entries.extend([(SCENARIOS[1], 424242), (SCENARIOS[1], 424242), (SCENARIOS[2], 424242)])
    slots = [
        {
            "attempt_id": f"slot-{i}",
            "invocation_id": f"{i:032x}",
            "seed": seed,
            "cell_id": f"cell-{i}",
            "comparison_mode": "controlled",
            "expected": expected[s],
        }
        for i, (s, seed) in enumerate(entries, 1)
    ]
    plan = ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v1",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "attempts": slots,
        }
    )
    path = ws.root / "loss-grid.json"
    path.write_bytes(canonical_json_bytes(plan))
    inlet = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    flag = "--telemetry-degradation"

    def run(i: int) -> Path:
        attempt = plan.attempts[i]
        return Path(
            command(
                "diagnostic",
                "--scenario",
                str(ws.config_root / "scenarios" / (attempt.expected.scenario + ".yaml")),
                "--baseline",
                str(ws.config_root / "defenders/static_review.yaml"),
                "--metrics",
                str(ws.config_root / "metrics" / SENSING_EVIDENCE_FILE),
                "--seed",
                str(attempt.seed),
                *inlet,
                "--invocation-id",
                attempt.invocation_id,
            )["run_dir"]
        )

    # Observe all levels at seed A and leave the second seed without its reference.
    roots = [run(i) for i in (0, 1, 2, 4, 5, 6)]
    failed = harness._create_invocation_ownership(
        ws.output_root, ws.root, 424242, invocation_id=plan.attempts[7].invocation_id, plan=plan
    )
    harness._retain_interrupted_evidence(ws.root, failed, RuntimeError("synthetic interruption"))
    partial = command("metrics", *inlet, flag)["telemetry_degradation"]
    assert partial["declared_slots"] == 9 and partial["outside_grid"] == []
    a, b = partial["curves"]
    assert b["status"] == "unobserved_nominal" and all(
        p["change_from_nominal"] is None for p in b["points"]
    )
    assert b["points"][0]["observed"] is None and b["points"][2]["observed"]["delivered"] == 0
    assert a["points"][1]["status_counts"] == {"COMPLETED": 2, "FAILED": 1}
    assert a["points"][1]["distinct_verified_results"] == 1
    assert a["points"][2]["status_counts"] == {"COMPLETED": 1, "INCOMPLETE": 1}
    roots.append(run(3))
    metrics = command("metrics", *inlet, flag)
    for group, deliveries, candidates in zip(
        metrics["telemetry_degradation"]["curves"],
        [(9, 5, 0), (11, 4, 0)],
        [(3, 2, 0), (3, 3, 0)],
        strict=True,
    ):
        assert (
            group["status"] == "all_levels_observed" and len(group["verified_input_families"]) == 1
        )
        for i, point in enumerate(group["points"]):
            observed = point["observed"]
            assert (
                observed["delivered"],
                observed["lost"],
                observed["not_covered"],
                observed["censored"],
            ) == (deliveries[i], 12 - deliveries[i], 4, 2)
            assert observed["delivery_fraction"]["denominator"] == 12
            assert observed["submitted_candidates"] == candidates[i]
            assert point["change_from_nominal"] == {
                "delivered": deliveries[i] - deliveries[0],
                "submitted_candidates": candidates[i] - candidates[0],
            }
            if i == 2:
                assert observed["contrary_event_fraction"] == {
                    "numerator": 0,
                    "denominator": 0,
                    "exact": None,
                }
    assert "telemetry_degradation" not in command("metrics", *inlet)
    for wrong in ([str(roots[0])], ["--plan", str(path)]):
        denied = command("metrics", *wrong, flag, code=2)
        assert denied["status"] == "INVALID" and "telemetry_degradation" not in denied

    # Different acquisition settings withhold a comparative change.
    bases = {}
    for i in (0, 1, 2):
        a = plan.attempts[i]
        bases[a.attempt_id] = MatchedLossInput(
            ("0", "1/2", "1")[i], ("a" if i != 1 else "b") * 64, "c" * 64
        )
    wrong_curve = telemetry_degradation(plan, metrics["attempts"], bases)["curves"]
    assert isinstance(wrong_curve, list)
    assert wrong_curve[0]["status"] == "mismatched_nondegradation_inputs"
    assert all(p["change_from_nominal"] is None for p in wrong_curve[0]["points"])
    # Identical endpoint counts may hide a different source trace at a repeated loss level.
    bases[plan.attempts[1].attempt_id] = MatchedLossInput("1/2", "a" * 64, "c" * 64)
    bases[plan.attempts[6].attempt_id] = MatchedLossInput("1/2", "a" * 64, "d" * 64)
    replay = telemetry_degradation(plan, metrics["attempts"], bases)["curves"]
    assert isinstance(replay, list)
    middle = replay[0]["points"][1]
    assert middle["eligibility"] == "discordant_repeats" and middle["observed"] is None
    assert middle["change_from_nominal"] is None


def test_validate_loss_axis_without_normalizing_other_inputs(
    isolated_workspace: IsolatedWorkspace,
) -> None:
    ws = isolated_workspace

    def config(name: str) -> dict[str, Any]:
        return {
            "scenario": harness.load_yaml_config(ws.config_root / "scenarios" / (name + ".yaml")),
            "baseline_definition": {"name": "static_signal_review_v1"},
            "safety_policy": {"version": "example"},
            "metric_definition": {"raw_event_format": "episode_sensing_evidence_v1"},
        }

    configs = [config(name) for name in SCENARIOS]
    matched = [matched_loss_input(c, "a" * 64) for c in configs]
    assert all(m is not None for m in matched)
    assert len({m.configuration_except_loss_sha256 for m in matched if m}) == 1
    assert [m.level for m in matched if m] == ["0", "1/2", "1"]
    for field, value in [("delay_ticks", 2), ("signal_mean", 0.4)]:
        changed = deepcopy(configs[1])
        changed["scenario"]["observation_sources"][0][field] = value
        different = matched_loss_input(changed, "a" * 64)
        assert different is not None and different != matched[1]
    wrong = deepcopy(configs[1])
    wrong["scenario"]["observation_sources"][0]["delivery_probability"] = 0.49
    assert matched_loss_input(wrong, "a" * 64) is None
    wrong = deepcopy(configs[1])
    wrong["scenario"]["observation_sources"].append(wrong["scenario"]["observation_sources"][0])
    assert matched_loss_input(wrong, "a" * 64) is None
