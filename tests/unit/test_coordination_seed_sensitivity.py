"""Verify the sampling unit, missingness and leave-one-seed-out arithmetic of POL-007."""

from typing import Any

import pytest

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import MATCHED_REVIEW_NAMES
from pacd_sim.metrics.coordination import CoordinationEvidence, paired_coordination_report
from pacd_sim.metrics.registered import Outcome
from pacd_sim.reproducibility.canonical import canonical_sha256

type Arm = tuple[int | None, int | None] | None


class Comparison:
    def __init__(self) -> None:
        self.attempts: list[dict[str, Any]] = []
        self.outcomes: dict[str, Outcome] = {}

    def add(
        self,
        pair: str,
        seed: int,
        left: Arm,
        right: Arm,
        *,
        trace: str = "observations",
        change: str = "",
    ) -> None:
        for role, arm in zip(MATCHED_REVIEW_NAMES, (left, right), strict=True):
            joint = canonical_sha256(("coordinated", change == "coordinated_config"))
            individual = canonical_sha256(("independent", change == "independent_config"))
            config = joint if role == MATCHED_REVIEW_NAMES[0] else individual
            expected = dict(
                scenario="diagnostic_guarded_adverse"
                if change == "scenario"
                else "diagnostic_guarded_benign",
                condition=role,
                code_commit=("b" if change == "revision" else "a") * 40,
                config_sha256=config,
                seed_registry_sha256=canonical_sha256(("registry", change == "registry")),
                events_sha256=canonical_sha256(("events", change == "events")),
            )
            attempt = f"a{len(self.attempts)}"
            self.attempts.append(
                dict(
                    attempt_id=attempt,
                    cell_id=attempt,
                    comparison_mode="controlled",
                    seed=seed,
                    invocation_id=f"{len(self.attempts):032x}",
                    expected=expected,
                    coordination_pair=dict(pair_id=pair, coordinated_config_sha256=joint),
                )
            )
            self.outcomes[attempt] = (
                Outcome(
                    "COMPLETED",
                    "verified_completion",
                    coordination_evidence=CoordinationEvidence(joint, trace, *arm),
                )
                if arm is not None
                else Outcome("INCOMPLETE", "unlaunched")
            )

    def report(self) -> dict[str, Any]:
        plan = ComparisonPlan.model_validate(
            dict(
                format="pacd-development-comparison-plan-v2",
                evidence_label="NON_REPORTABLE_DIAGNOSTIC",
                attempts=self.attempts,
            )
        )
        return paired_coordination_report(
            plan.coordination_pairs(), self.outcomes, include_seed_sensitivity=True
        )


def test_repeats_count_once_and_omissions_use_measured_endpoint_denominators() -> None:
    sample = Comparison()
    sample.add("replay", 14, (2, 3), (9, 3))
    sample.add("first", 14, (2, 3), (9, 3))
    sample.add("partial", 14, (2, 3), None)
    sample.add("negative", 25, (6, 5), (3, None))
    sample.add("missing", 36, None, None)
    report = sample.report()
    assert report["mean_independent_minus_coordinated"]["forwarded_referrals"]["numerator"] == 11
    result = report["seed_sensitivity"]
    (group,) = result["groups"]
    assert group["inputs_sha256"] == canonical_sha256(group["inputs"])
    one, two, three = group["seeds"]
    assert (one["seed"], one["pair_ids"], one["matched_pair_count"]) == (
        14,
        ["first", "partial", "replay"],
        2,
    )
    assert one["endpoints"]["forwarded_referrals"] == dict(
        status="measured", measured_pair_count=2, difference=7
    )
    assert two["endpoints"]["forwarded_referrals"]["difference"] == -3
    assert three["endpoints"]["forwarded_referrals"]["status"] == "unmeasured"
    referrals = group["endpoints"]["forwarded_referrals"]
    assert referrals["all_seeds"] == dict(
        measured_seed_count=2,
        unmeasured_seed_count=1,
        conflicting_seed_count=0,
        sum_difference=4,
        mean_difference=2.0,
    )
    assert [(r["omitted_seed"], r["mean_difference"]) for r in referrals["leave_one_seed_out"]] == [
        (14, -3),
        (25, 7),
        (36, 2),
    ]
    mission = group["endpoints"]["unavailable_mission_ticks"]
    assert mission["all_seeds"] == dict(
        measured_seed_count=1,
        unmeasured_seed_count=2,
        conflicting_seed_count=0,
        sum_difference=0,
        mean_difference=0.0,
    )
    assert [r["mean_difference"] for r in mission["leave_one_seed_out"]] == [None, 0, 0]
    sample.attempts.reverse()
    assert sample.report()["seed_sensitivity"] == result


def test_conflicting_repeats_withhold_the_affected_estimate_even_for_equal_deltas() -> None:
    sample = Comparison()
    sample.add("base", 1, (2, 9), (4, 5))
    sample.add("shift", 1, (3, 9), (5, 5))
    sample.add("clean", 2, (7, 0), (8, 1))
    (group,) = sample.report()["seed_sensitivity"]["groups"]
    first = group["seeds"][0]["endpoints"]
    assert first["forwarded_referrals"] == dict(
        status="conflicting_repeats", measured_pair_count=2, difference=None
    )
    assert first["unavailable_mission_ticks"]["difference"] == -4
    totals = group["endpoints"]["forwarded_referrals"]
    assert totals["all_seeds"] == dict(
        measured_seed_count=1,
        unmeasured_seed_count=0,
        conflicting_seed_count=1,
        sum_difference=None,
        mean_difference=None,
    )
    assert [r["mean_difference"] for r in totals["leave_one_seed_out"]] == [1, None]
    assert group["endpoints"]["unavailable_mission_ticks"]["all_seeds"]["mean_difference"] == -1.5
    sample.add("newtrace", 1, (2, 9), (4, 5), trace="different")
    (group,) = sample.report()["seed_sensitivity"]["groups"]
    assert all(
        end["all_seeds"]["conflicting_seed_count"] == 1 for end in group["endpoints"].values()
    )


def test_missing_halves_are_never_recombined() -> None:
    sample = Comparison()
    sample.add("left", 10, (1, None), (None, 6))
    sample.add("right", 10, (None, 5), (2, None))
    (group,) = sample.report()["seed_sensitivity"]["groups"]
    for endpoint in group["endpoints"].values():
        assert endpoint["all_seeds"]["unmeasured_seed_count"] == 1
        assert endpoint["all_seeds"]["mean_difference"] is None
        (omitted,) = endpoint["leave_one_seed_out"]
        assert omitted["measured_seed_count"] == omitted["unmeasured_seed_count"] == 0
        assert omitted["sum_difference"] is None


@pytest.mark.parametrize(
    "change",
    ["revision", "scenario", "events", "registry", "coordinated_config", "independent_config"],
)
def test_changed_planned_inputs_keep_groups_separate(change: str) -> None:
    sample = Comparison()
    sample.add("a", 42, (0, 0), (2, 0))
    sample.add("b", 42, (4, 4), (1, 1), change=change)
    groups = sample.report()["seed_sensitivity"]["groups"]
    assert len(groups) == 2
    assert {
        g["endpoints"]["forwarded_referrals"]["all_seeds"]["mean_difference"] for g in groups
    } == {2, -3}
    assert all(
        g["endpoints"]["forwarded_referrals"]["leave_one_seed_out"][0]["mean_difference"] is None
        for g in groups
    )
    sample.attempts.reverse()
    assert sample.report()["seed_sensitivity"]["groups"] == groups
