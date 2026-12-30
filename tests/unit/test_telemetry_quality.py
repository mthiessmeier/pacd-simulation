"""Pressure the matching and denominator rules independently of the CLI enrollment."""

from copy import deepcopy
from dataclasses import replace
from typing import Any

import pytest
from pydantic import ValidationError

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.metrics.telemetry_delay import passive_measurement
from pacd_sim.metrics.telemetry_quality import (
    QualityDesign,
    QualityInput,
    matched_quality_input,
    quality_design,
    telemetry_quality,
)
from pacd_sim.reproducibility.canonical import canonical_sha256

from .test_passive_delay import _config

_CLEAR = "diagnostic_sensor_clear"
_NOISY = "diagnostic_sensor_noisy"


def _slots() -> tuple[ComparisonPlan, list[dict[str, Any]], dict[str, QualityInput]]:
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
                        "scenario": name,
                        "condition": "static_signal_review_v1",
                        "code_commit": "a" * 40,
                        "config_sha256": ("a" if i == 0 else "b") * 64,
                        "seed_registry_sha256": "c" * 64,
                        "events_sha256": "d" * 64,
                    },
                }
                for i, name in enumerate((_CLEAR, _NOISY, _NOISY, "diagnostic_sensor_fabric"))
            ],
        }
    )
    rows = []
    inputs = {}
    for a in plan.attempts:
        row = dict(
            a.model_dump(),
            status="COMPLETED",
            run_id="run-" + a.attempt_id,
            metrics={},
            observed=a.expected.model_dump(),
            observed_seed=a.seed,
            observed_invocation_id=a.invocation_id,
            observed_plan_sha256=canonical_sha256(plan),
            reason="verified",
        )
        rows.append(row)
        inputs[a.attempt_id] = QualityInput(
            a.expected.scenario,
            a.seed,
            a.expected.config_sha256,
            "7" * 64,
            "8" * 64,
            "9" * 64,
            passive_measurement((), 8) | {"by_sensor": []},
        )
    return plan, rows, inputs


def test_repeat_disagreement_failed_retry_and_distinct_provenance() -> None:
    plan, rows, inputs = _slots()

    def group() -> dict[str, Any]:
        report = telemetry_quality(plan, rows, inputs)
        assert report["declared_slots"] == 4
        assert report["outside_grid"] == [{"attempt_id": "s3", "status": "COMPLETED"}]
        result: dict[str, Any] = report["comparisons"][0]
        assert result["points"]["diagnostic_sensor_lossy"]["eligibility"] == "not_enrolled"
        return result

    assert group()["contrasts"][_NOISY]["status"] == "matched"
    inputs["s2"] = replace(inputs["s2"], raw_semantic_sha256="f" * 64)
    discordant = group()
    point = discordant["points"][_NOISY]
    assert point["eligibility"] == "discordant_repeats" and point["observed"] is None
    assert point["declared"] == point["distinct_verified_results"] == 2
    assert discordant["contrasts"][_NOISY]["change"] is None
    rows[1].update(status="FAILED", reason="retained_failure", metrics=None)
    retry = group()
    assert retry["contrasts"][_NOISY]["status"] == "matched"
    second = retry["points"][_NOISY]
    assert second["status_counts"] == {"COMPLETED": 1, "FAILED": 1}
    assert second["attempts"][0]["measurement_sha256"] is None
    value = inputs["s2"]
    inputs["s2"] = replace(value, streams_sha256="2" * 64)
    assert group()["contrasts"][_NOISY] == {"status": "different_sensor_streams", "change": None}
    inputs["s2"] = replace(value, common_sha256="3" * 64)
    assert group()["contrasts"][_NOISY] == {"status": "different_common_inputs", "change": None}
    rows[2].update(status="TIMED_OUT", reason="retained_timeout", metrics=None)
    assert group()["points"][_NOISY]["eligibility"] == "unobserved"


@pytest.mark.negative
def test_completed_but_unqualified_repeat_withholds_the_whole_point() -> None:
    plan, rows, inputs = _slots()

    def check() -> None:
        group = telemetry_quality(plan, rows, inputs)["comparisons"][0]
        point = group["points"][_NOISY]
        assert point["eligibility"] == "unqualified" and point["observed"] is None
        assert point["distinct_verified_results"] == 1
        assert group["contrasts"][_NOISY]["change"] is None
        assert point["attempts"][1]["reason"] == "unqualified_quality_input"

    for field in (
        "metrics",
        "observed",
        "observed_invocation_id",
        "observed_seed",
        "observed_plan_sha256",
    ):
        prior = rows[2][field]
        rows[2][field] = None
        check()
        rows[2][field] = prior
    value = inputs.pop("s2")
    check()
    for wrong in (
        replace(value, name=_CLEAR),
        replace(value, seed=2),
        replace(value, config_sha256="5" * 64),
    ):
        inputs["s2"] = wrong
        check()
    for key in ("attempt_id", "invocation_id", "seed", "expected", "comparison_mode"):
        wrong_rows = deepcopy(rows)
        wrong_rows[2][key] = None
        with pytest.raises(ValueError, match="prospective slot"):
            telemetry_quality(plan, wrong_rows, inputs)
    with pytest.raises(ValueError):
        telemetry_quality(plan, rows[:-1], inputs)


def test_matching_retains_every_non_intervention_input_and_stream_seed() -> None:
    def project(config: dict[str, Any], seed: int = 424242) -> QualityDesign:
        value = quality_design(config, seed)
        assert value is not None
        return value

    with pytest.raises(ValueError, match="census"):
        matched_quality_input(_config("clear"), 424242, "a" * 64, ())
    clear = project(_config("clear"))
    altered = _config("inverted")
    frozen = deepcopy(altered)
    assert project(altered).common_sha256 == clear.common_sha256 and altered == frozen
    assert project(altered).streams_sha256 == clear.streams_sha256
    assert project(altered, 424243).streams_sha256 != clear.streams_sha256
    for section, field, value in (
        ("safety_policy", "version", "different"),
        ("scenario", "default_seed", 424243),
        ("baseline_definition", "threshold", 0.9),
        ("metric_definition", "metrics", ["extra"]),
    ):
        modified = deepcopy(altered)
        modified[section][field] = value
        assert project(modified).common_sha256 != clear.common_sha256
    for key, change in (("signal_mean", 0.65), ("event_ids", ["event-a"])):
        modified = deepcopy(altered)
        modified["scenario"]["observation_sources"][0][key] = change
        current = project(modified)
        assert current.common_sha256 != clear.common_sha256
        if key == "event_ids":
            assert current.streams_sha256 != clear.streams_sha256
    altered["scenario"]["guarded_review"]["capacity"] = 1
    assert project(altered).common_sha256 != clear.common_sha256
    altered["scenario"]["observation_sources"][0]["delay_ticks"] = 1
    with pytest.raises(ValidationError):
        project(altered)
    assert matched_quality_input(_config("fabric"), 424242, "a" * 64, ()) is None
    nonstatic = _config("clear")
    nonstatic["baseline_definition"]["name"] = "other"
    assert matched_quality_input(nonstatic, 424242, "a" * 64, ()) is None
