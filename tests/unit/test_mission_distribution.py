"""Exercise the distribution contract independently of the execution layer."""

from copy import deepcopy
from typing import Any

import pytest

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.metrics.mission_distribution import planned_mission_distributions
from pacd_sim.metrics.native_mission import native_mission
from pacd_sim.reproducibility.canonical import canonical_sha256

from .test_mission_discrepancies import _study

type Row = dict[str, Any]


def _plan(size: int = 1) -> ComparisonPlan:
    return ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v3",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "attempts": [
                {
                    "attempt_id": f"slot-{i}",
                    "invocation_id": f"{i:032x}",
                    "cell_id": f"alias-{i}",
                    "comparison_mode": "controlled",
                    "seed": 424242,
                    "expected": {
                        "scenario": "synthetic",
                        "condition": "static",
                        "code_commit": "a" * 40,
                        "config_sha256": "b" * 64,
                        "events_sha256": "c" * 64,
                        "seed_registry_sha256": "d" * 64,
                    },
                }
                for i in range(size)
            ],
        }
    )


def _row(plan: ComparisonPlan, index: int, metric: Row) -> Row:
    attempt = plan.attempts[index]
    return attempt.model_dump() | {
        "observed_plan_sha256": canonical_sha256(plan),
        "observed_seed": attempt.seed,
        "observed_invocation_id": attempt.invocation_id,
        "observed": attempt.expected.model_dump(),
        "status": "COMPLETED",
        "retained_status": "COMPLETED",
        "reason": "verified_completion",
        "metrics": metric,
        "metrics_sha256": canonical_sha256(metric),
        **(
            {"metric_dictionary_sha256": attempt.expected.metric_dictionary_sha256}
            if attempt.expected.metric_dictionary_sha256 is not None
            else {}
        ),
    }


def _cell(metric: Row) -> Row:
    plan = _plan()
    report: Row = planned_mission_distributions(plan, [_row(plan, 0, metric)])
    (cell,) = report["cells"]
    assert isinstance(cell, dict)
    return cell


def _study_profile(**options: Any) -> Row:
    source = _study(**options)
    reference = source["reference_loss"]
    weights = {m["mission_id"]: m["criticality"] for m in reference["per_mission"]}
    native = native_mission(weights, [(0, ())], reference["horizon_ticks"])
    return {
        "mission_measurements": native.model_dump(),
        "mission_model_sensitivity": source,
    }


def test_outlier_and_all_ties_survive_exact_histograms() -> None:
    weights = {"a": 0.25, "b": 0.25, "c": 0.25, "d": 0.25}
    names = tuple(weights)
    native = native_mission(weights, [(0, names), (1, names[:3]), (9, names)], 10)
    metric = {"mission_measurements": native.model_dump()}
    original = deepcopy(metric)
    data = _cell(metric)["distribution"]
    assert metric == original
    loss = data["weighted_loss"]
    assert loss["unit"] == "criticality_weighted_mission_ticks"
    assert loss["observed_missions"] == loss["total_missions"] == 4
    assert loss["unobserved_missions"] == 0
    assert loss["sum_exact"] == "2" and loss["mean_exact"] == "1/2"
    assert loss["minimum_mission_ids"] == ["a", "b", "c"]
    assert loss["maximum_exact"] == "2" and loss["maximum_mission_ids"] == ["d"]
    assert loss["frequencies"] == [
        {"value_exact": "0", "missions": 3, "fraction_exact": "3/4"},
        {"value_exact": "2", "missions": 1, "fraction_exact": "1/4"},
    ]
    down = data["unavailable_ticks"]
    assert down["sum_exact"] == down["maximum_exact"] == "8"
    assert down["mean_exact"] == "2"
    assert data["recovery"]["completed_observations"] == [
        {"mission_id": "d", "spell": 1, "ticks": 8}
    ]


def test_censored_and_known_empty_recoveries_are_distinct_from_observed_zero() -> None:
    weights = {"a": 0.5, "b": 0.5}
    both = tuple(weights)

    def census(points: list[tuple[int, tuple[str, ...]]]) -> Row:
        native = native_mission(weights, points, 9)
        result: Row = _cell({"mission_measurements": native.model_dump()})["distribution"][
            "recovery"
        ]
        return result

    empty = census([(0, both)])
    assert empty["total_spells"] == 0 and empty["completed_observations"] == []
    assert empty["sum_completed_ticks"] is empty["maximum_all_spells_lower_bound_ticks"] is None
    zero = census([(0, both), (3, ()), (3, both)])
    assert zero["sum_completed_ticks"] == zero["maximum_all_spells_exact_ticks"] == 0
    assert zero["completed_duration_histogram"] == [
        {"ticks": 0, "spells": 2, "fraction_exact": "1"}
    ]
    assert len(zero["longest_completed_spells"]) == 2 and zero["mean_completed_ticks_exact"] == "0"
    partial = census([(0, ()), (2, ("a",)), (4, ())])
    assert partial["total_spells"] == 3 and partial["completed_spells"] == 0
    assert partial["censored_counts"] == {"left": 1, "right": 1, "both": 1}
    assert [s["observed_lower_bound_ticks"] for s in partial["censored_spells"]] == [2, 5, 9]
    assert partial["sum_completed_ticks"] is partial["mean_completed_ticks_exact"] is None
    assert partial["maximum_all_spells_exact_ticks"] is None
    assert partial["maximum_all_spells_lower_bound_ticks"] == 9


@pytest.mark.parametrize(
    ("options", "weighted"),
    [({"horizon": 0}, "0"), ({"zero_reference": True}, "9/10"), ({"zero_variant": True}, "-3")],
)
def test_unobserved_denominators_retain_the_absolute_signed_error(
    options: Row, weighted: str
) -> None:
    cell = _cell(_study_profile(**options))
    (variant,) = cell["distribution"]["model_errors"]["variants"]
    assert variant["weighted_loss_error"]["sum_exact"] == weighted
    missing = variant["loss_fraction_contribution_error"]
    assert missing["observed_missions"] == 0 and missing["unobserved_missions"] == 2
    assert (
        missing["frequencies"]
        == missing["minimum_mission_ids"]
        == missing["maximum_mission_ids"]
        == []
    )
    assert missing["mean_exact"] is missing["sum_exact"] is None
    assert missing["maximum_exact"] is missing["minimum_exact"] is None
    assert missing["observations"] == [
        {"mission_id": name, "value_exact": None} for name in ("mission-a", "mission-b")
    ]


def test_unequal_weighted_denominators_and_numeric_order() -> None:
    (variant,) = _cell(_study_profile())["distribution"]["model_errors"]["variants"]
    assert variant["variant_possible_weighted_ticks_exact"] == "12/5"
    shares = variant["loss_fraction_contribution_error"]
    assert shares["sum_exact"] == "0" and shares["mean_exact"] == "0"
    assert shares["minimum_exact"] == "-1/8" and shares["maximum_exact"] == "1/8"
    assert variant["weighted_loss_error"]["sum_exact"] == "-3/5"
    native = native_mission({"a": 0.1, "b": 0.9}, [(0, ()), (2, ("a",))], 10)
    down = _cell({"mission_measurements": native.model_dump()})["distribution"]["unavailable_ticks"]
    assert [row["value_exact"] for row in down["frequencies"]] == ["2", "10"]


def test_absent_and_unmodeled_missions_keep_the_slot_visible() -> None:
    unmodeled = native_mission(None, [], 3).model_dump()
    for metric, reason in (
        ({}, "native_mission_profile_absent"),
        ({"mission_measurements": unmodeled}, "not_modeled"),
    ):
        cell = _cell(metric)
        assert cell["status_counts"] == {"COMPLETED": 1} and cell["status"] == reason
        assert cell["mission_slots"] == cell["model_error_slots"] == {"observed": 0, "withheld": 1}
        assert cell["distribution"] is None and cell["slots"][0]["native_status"] == reason
        assert cell["distinct_verified_profiles"] == (1 if metric else 0)


def test_incompatible_identities_do_not_pool_and_aliased_disagreement_is_withheld() -> None:
    metric = _study_profile()
    plan = _plan(2)
    for alternate in (
        _study_profile(horizon=4),
        _study_profile(zero_reference=True),
        _study_profile(zero_variant=True),
        {"mission_measurements": metric["mission_measurements"]},
        {},
    ):
        rows = [_row(plan, 0, metric), _row(plan, 1, alternate)]
        report: Row = planned_mission_distributions(plan, rows)
        (cell,) = report["cells"]
        assert (
            cell["distinct_verified_profiles"] == (2 if alternate else 1)
            and cell["status"] == "discordant_verified_replays"
        )
        assert cell["distribution"] is None and cell["mission_slots"] == {
            "observed": 0,
            "withheld": 2,
        }
    for key, value in (
        ("condition", "changed"),
        ("code_commit", "f" * 40),
        ("config_sha256", "1" * 64),
        ("metric_dictionary_sha256", "2" * 64),
        ("events_sha256", "3" * 64),
        ("seed_registry_sha256", "4" * 64),
    ):
        separate = plan.model_dump(mode="json")
        separate["attempts"][1]["expected"][key] = value
        split = ComparisonPlan.model_validate(separate)
        split_report: Row = planned_mission_distributions(
            split, [_row(split, i, metric) for i in range(2)]
        )
        assert split_report["distinct_input_seed_groups"] == 2
        assert all(
            c["status"] == "measured" and c["declared_slots"] == 1 for c in split_report["cells"]
        )


@pytest.mark.negative
def test_omitted_reordered_rehashed_and_foreign_attempts_are_refused() -> None:
    plan = _plan(2)
    first, second = [_row(plan, i, _study_profile()) for i in range(2)]
    for rows in ([first], [second, first], [first, first], [first, second, second]):
        with pytest.raises(ValueError):
            planned_mission_distributions(plan, rows)
    for key, value in (
        ("reason", None),
        ("reason", "completion_verification_failed"),
        ("retained_status", "FAILED"),
        ("status", "FAILED"),
        ("status", "TIMED_OUT"),
        ("status", "INVALID"),
        ("status", "INCOMPLETE"),
        ("metrics_sha256", "0" * 64),
        ("metric_dictionary_sha256", "1" * 64),
        ("observed_plan_sha256", "2" * 64),
        ("observed_seed", 424243),
        ("observed_seed", 424242.0),
        ("observed_invocation_id", second["invocation_id"]),
        ("observed", {}),
        ("expected", {}),
        ("comparison_mode", "system_level"),
        ("cell_id", second["cell_id"]),
    ):
        with pytest.raises(ValueError):
            planned_mission_distributions(plan, [first | {key: value}, second])
    for status in ("FAILED", "TIMED_OUT", "INVALID", "INCOMPLETE"):
        interrupted = first | {"status": status, "reason": "unresolved", "retained_status": status}
        with pytest.raises(ValueError, match="Unqualified slot"):
            planned_mission_distributions(plan, [interrupted, second])
        interrupted.update(metrics=None, metrics_sha256=None)
        view: Row = planned_mission_distributions(plan, [interrupted, second])
        (cell,) = view["cells"]
        assert cell["status_counts"] == {status: 1, "COMPLETED": 1}
        assert cell["model_error_slots"] == {"observed": 1, "withheld": 1}


@pytest.mark.negative
def test_crossbound_native_history_and_unverified_alternatives_are_refused() -> None:
    metric = _study_profile()
    native = metric["mission_measurements"]
    # Equal marginal losses and weights. Both actual spells now end at the horizon,
    # changing censoring without changing the duration of either outage.
    weights = {"mission-a": 0.5, "mission-b": 0.5}
    shifted = native_mission(weights, [(0, ()), (3, tuple(weights))], 3).model_dump()
    assert shifted["totals"] == native["totals"] and shifted["missions"] != native["missions"]
    modified = deepcopy(metric)
    modified["mission_model_sensitivity"]["variants"][0]["definition_sha256"] = "0" * 64
    for invalid in (
        modified,
        metric | {"mission_measurements": shifted},
        metric | {"mission_measurements": native_mission(None, [], 3).model_dump()},
        metric | {"mission_measurements": {k: v for k, v in native.items() if k != "format"}},
        metric | {"mission_measurements": native | {"horizon_ticks": 4}},
        metric | {"mission_model_sensitivity": None},
        {"mission_model_sensitivity": metric["mission_model_sensitivity"]},
    ):
        with pytest.raises(ValueError):
            _cell(invalid)
