"""Challenge controlled matching separately from the retained-run reader."""

from copy import deepcopy
from dataclasses import replace
from typing import Any

import pytest
from conftest import CONFIG_ROOT

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.metrics.telemetry_delay import DelayInput, delay_context, telemetry_delay


def _config(name: str) -> dict[str, Any]:
    return {
        "scenario": load_yaml_config(CONFIG_ROOT / "scenarios" / f"diagnostic_sensor_{name}.yaml"),
        "baseline_definition": {"name": "static_signal_review_v1"},
        "safety_policy": {"version": "test"},
        "metric_definition": {"raw_event_format": "episode_sensing_evidence_v1"},
    }


def test_delay_normalization_fixes_the_six_doses_without_erasing_context() -> None:
    reference = _config("fabric")
    delayed = _config("delayed")
    frozen = deepcopy(delayed)
    base, extra = delay_context(reference), delay_context(delayed)
    assert base and extra and extra == (2, base[1]) and base[0] == 0
    assert frozen == delayed
    for field, value in (("delay_ticks", 1), ("delivery_probability", 0.99), ("kind", "endpoint")):
        changed = deepcopy(delayed)
        changed["scenario"]["observation_sources"][0][field] = value
        assert delay_context(changed) is None
    assert delay_context(_config("half_delivery")) is None
    half = delay_context(_config("half_delivery"), half_delivery=True)
    assert half and half[0] == 0 and half[1] != base[1]
    later = _config("half_delayed")
    assert delay_context(later, half_delivery=True) == (2, half[1])
    assert delay_context(later) is None
    assert delay_context(reference, half_delivery=True) is None
    later["scenario"]["observation_sources"][0]["delivery_probability"] = 1.0
    assert delay_context(later, half_delivery=True) is None
    for section, field, replacement in [
        ("safety_policy", "version", "different"),
        ("scenario", "default_seed", 424243),
        ("baseline_definition", "threshold", 0.9),
        ("metric_definition", "metrics", ["extra"]),
    ]:
        changed = deepcopy(delayed)
        changed[section][field] = replacement
        assert delay_context(changed) != extra
    changed = deepcopy(delayed)
    changed["scenario"]["observation_sources"][0]["signal_mean"] = 0.65
    assert delay_context(changed) != extra
    changed = deepcopy(delayed)
    changed["scenario"]["telemetry"]["noise_standard_deviation"] = 0.1
    assert delay_context(changed) is None


def test_change_requires_matching_control_and_concordant_replays() -> None:
    plan = ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v1",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "attempts": [
                {
                    "attempt_id": f"s{i}",
                    "invocation_id": f"{i:032x}",
                    "seed": 424242,
                    "cell_id": f"cell-{i}",
                    "comparison_mode": "controlled",
                    "expected": {
                        "scenario": "diagnostic_sensor_" + name,
                        "condition": "static_signal_review_v1",
                        "code_commit": "a" * 40,
                        "config_sha256": ("a" if i == 0 else "b") * 64,
                        "seed_registry_sha256": "c" * 64,
                        "events_sha256": "d" * 64,
                    },
                }
                for i, name in enumerate(("fabric", "delayed", "delayed"))
            ],
        }
    )
    rows = [
        dict(
            a.model_dump(),
            status="COMPLETED",
            run_id="run-" + a.attempt_id,
            metrics={},
            reason="verified",
        )
        for a in plan.attempts
    ]
    sample = dict.fromkeys(
        (
            "delivered",
            "lost",
            "censored",
            "quiet_delivered",
            "fresh_at_delivery",
            "stale_at_delivery",
            "submitted_candidates",
        ),
        0,
    )
    nominal = DelayInput(0, "a" * 64, "b" * 64, sample)
    delayed = DelayInput(2, "a" * 64, "c" * 64, sample)
    values = {"s0": nominal, "s1": delayed, "s2": delayed}

    def curve() -> dict[str, Any]:
        result: dict[str, Any] = telemetry_delay(plan, rows, values)["curves"][0]
        return result

    assert curve()["status"] == "all_levels_observed"
    values["s0"] = replace(nominal, half_delivery=True)
    assert curve()["points"][0]["eligibility"] == "unqualified"
    values["s0"] = replace(nominal, context_sha256="d" * 64)
    assert curve()["status"] == "mismatched_non_delay_inputs"
    assert all(p["change_from_nominal"] is None for p in curve()["points"])
    values["s0"] = nominal
    values["s2"] = replace(delayed, raw_semantic_sha256="d" * 64)
    point = curve()["points"][1]
    assert point["eligibility"] == "discordant_repeats" and point["observed"] is None
    assert point["change_from_nominal"] is None
    del values["s2"]
    assert curve()["points"][1]["eligibility"] == "unqualified"
    rows[2]["status"] = "INVALID"
    assert curve()["points"][1]["status_counts"] == {"COMPLETED": 1, "INVALID": 1}
    rows[1]["status"] = "INVALID"
    assert curve()["points"][1]["observed"] is None
    with pytest.raises(ValueError, match="prospective"):
        telemetry_delay(plan, rows[::-1], values)
    with pytest.raises(ValueError):
        telemetry_delay(plan, rows[1:], values)
