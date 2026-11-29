"""Prove explicit pair membership, direction and endpoint-specific denominators."""

from typing import Any

import pytest

from pacd_sim.comparison import ComparisonPlan, coordinated_config_sha256
from pacd_sim.constants import MATCHED_REVIEW_NAMES
from pacd_sim.metrics.coordination import CoordinationEvidence, paired_coordination_report
from pacd_sim.metrics.registered import Outcome
from pacd_sim.reproducibility.canonical import canonical_sha256


def document() -> dict[str, Any]:
    attempts = []
    for ordinal, role in enumerate(MATCHED_REVIEW_NAMES, 1):
        attempts.append(
            dict(
                attempt_id=f"a{ordinal}",
                invocation_id=f"{ordinal:032x}",
                seed=424242,
                cell_id=f"c{ordinal}",
                comparison_mode="controlled",
                expected=dict(
                    scenario="diagnostic_guarded_benign",
                    condition=role,
                    code_commit="a" * 40,
                    config_sha256=str(ordinal) * 64,
                    seed_registry_sha256="3" * 64,
                    events_sha256="4" * 64,
                ),
                coordination_pair=dict(pair_id="pair", coordinated_config_sha256="1" * 64),
            )
        )
    return dict(
        format="pacd-development-comparison-plan-v2",
        evidence_label="NON_REPORTABLE_DIAGNOSTIC",
        attempts=attempts,
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("seed", 424243),
        ("comparison_mode", "system_level"),
        ("attempt_id", "a1"),
        ("invocation_id", f"{1:032x}"),
        ("expected.scenario", "diagnostic_guarded_adverse"),
        ("expected.condition", MATCHED_REVIEW_NAMES[0]),
        ("expected.condition", "static_signal_review_v1"),
        ("expected.code_commit", "b" * 40),
        ("expected.config_sha256", "1" * 64),
        ("expected.seed_registry_sha256", "5" * 64),
        ("expected.events_sha256", "6" * 64),
        ("coordination_pair.pair_id", "another"),
        ("coordination_pair.coordinated_config_sha256", "7" * 64),
        ("coordination_pair", None),
    ],
)
def test_bad_pair_rejected(field: str, value: object) -> None:
    doc = document()
    path = field.split(".")
    obj = doc["attempts"][1]
    for part in path[:-1]:
        obj = obj[part]
    obj[path[-1]] = value
    with pytest.raises(ValueError):
        ComparisonPlan.model_validate(doc)


def test_plan_versions_and_membership() -> None:
    doc = document()
    doc["attempts"].reverse()
    assert [
        a.attempt_id for a in ComparisonPlan.model_validate(doc).coordination_pairs()["pair"]
    ] == ["a1", "a2"]
    doc["format"] = "pacd-development-comparison-plan-v1"
    with pytest.raises(ValueError):
        ComparisonPlan.model_validate(doc)
    for row in doc["attempts"]:
        del row["coordination_pair"]
    assert canonical_sha256(ComparisonPlan.model_validate(doc)) == canonical_sha256(doc)
    assert all(
        "coordination_pair" not in a
        for a in ComparisonPlan.model_validate(doc).model_dump()["attempts"]
    )
    doc["format"] = "pacd-development-comparison-plan-v2"
    with pytest.raises(ValueError):
        ComparisonPlan.model_validate(doc)


def test_only_condition_name_is_normalized() -> None:
    base = {
        "scenario": {"delay": 1},
        "baseline_definition": {"name": MATCHED_REVIEW_NAMES[0], "actions": "review"},
    }
    peer = {**base, "baseline_definition": {"name": MATCHED_REVIEW_NAMES[1], "actions": "review"}}
    assert coordinated_config_sha256(base) == coordinated_config_sha256(peer)
    assert coordinated_config_sha256(base) != coordinated_config_sha256(
        {**peer, "scenario": {"delay": 2}}
    )
    assert coordinated_config_sha256(base) != coordinated_config_sha256(
        {**peer, "baseline_definition": {"name": MATCHED_REVIEW_NAMES[1], "actions": "other"}}
    )


@pytest.mark.parametrize("status", ["FAILED", "TIMED_OUT", "INCOMPLETE", "INVALID"])
def test_endpoint_values_require_comparable_completions(status: Any) -> None:
    pairs = ComparisonPlan.model_validate(document()).coordination_pairs()

    def complete(
        trace: str, forwarded: int | None, mission: int | None, config: str = "1" * 64
    ) -> Outcome:
        return Outcome(
            "COMPLETED",
            "verified_completion",
            coordination_evidence=CoordinationEvidence(config, trace, forwarded, mission),
        )

    left = complete("x", 2, 5)
    right = complete("x", 1, None)

    def report(b: Outcome) -> dict[str, Any]:
        return paired_coordination_report(pairs, {"a1": left, "a2": b})

    good = report(right)
    assert good["matched_fraction"]["value"] == 1
    assert good["mean_independent_minus_coordinated"] == {
        "forwarded_referrals": dict(
            numerator=-1, denominator=1, value=-1.0, unit="forwarded_referrals_per_measured_pair"
        ),
        "unavailable_mission_ticks": dict(
            numerator=0,
            denominator=0,
            value=None,
            unit="unavailable_mission_ticks_per_measured_pair",
        ),
    }
    assert report(complete("x", 2, 8))["pairs"][0]["independent_minus_coordinated"] == {
        "forwarded_referrals": 0,
        "unavailable_mission_ticks": 3,
    }
    for outcome, why in (
        (Outcome(status, "retained"), "partner_not_completed"),
        (complete("y", 1, 4), "decision_inputs_mismatch"),
        (complete("x", 1, 4, "b" * 64), "controlled_inputs_mismatch"),
    ):
        result = report(outcome)
        row = result["pairs"][0]
        assert row["status"] == why and row["independent"]["status"] == outcome.status
        assert (
            result["matched_fraction"]["value"] == 0
            and row["coordinated"]["forwarded_referrals"] == 2
        )
        assert all(v is None for v in row["independent_minus_coordinated"].values())
        assert all(
            v["value"] is None for v in result["mean_independent_minus_coordinated"].values()
        )
