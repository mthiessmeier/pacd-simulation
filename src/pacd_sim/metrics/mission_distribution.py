"""Within-episode mission consequences for verified slots of a pinned development plan."""

from collections import Counter
from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any, cast

from pacd_sim.comparison import ComparisonPlan, PlannedAttempt
from pacd_sim.metrics.mission_discrepancies import mission_discrepancies
from pacd_sim.metrics.native_mission import NativeMission, native_mission
from pacd_sim.metrics.recovery_distribution import recovery_distribution
from pacd_sim.reproducibility.canonical import canonical_sha256


def _mission_values(values: Mapping[str, Fraction | None], unit: str) -> dict[str, object]:
    """Retain each mission and both extrema. Signed model errors can cancel in the mean."""
    frequencies = Counter(value for value in values.values() if value is not None)
    n = frequencies.total()
    total = sum((value * count for value, count in frequencies.items()), Fraction())
    low, high = min(frequencies, default=None), max(frequencies, default=None)
    return {
        "unit": unit,
        "total_missions": len(values),
        "observed_missions": n,
        "unobserved_missions": len(values) - n,
        "observations": [
            {"mission_id": mission, "value_exact": str(value) if value is not None else None}
            for mission, value in values.items()
        ],
        "frequencies": [
            {
                "value_exact": str(value),
                "missions": count,
                "fraction_exact": str(Fraction(count, n)),
            }
            for value, count in sorted(frequencies.items())
        ],
        "sum_exact": str(total) if n else None,
        "mean_exact": str(total / n) if n else None,
        "minimum_exact": str(low) if low is not None else None,
        "minimum_mission_ids": [m for m, v in values.items() if v is not None and v == low],
        "maximum_exact": str(high) if high is not None else None,
        "maximum_mission_ids": [m for m, v in values.items() if v is not None and v == high],
    }


def _model_errors(
    source: Mapping[str, Any], native: NativeMission, weights: dict[str, float]
) -> dict[str, object]:
    comparison: dict[str, Any] = mission_discrepancies(source)
    # The same marginal loss could arise from a different sequence of interruptions.
    history = [
        (p["tick"], tuple(p["operational_missions"])) for p in source["reference_observations"]
    ]
    if {
        m["mission_id"]: m["criticality"] for m in source["reference_loss"]["per_mission"]
    } != weights or native_mission(weights, history, comparison["horizon_ticks"]) != native:
        raise ValueError("Mission study and native recovery history differ")

    alternatives = []
    for variant, original in zip(comparison["variants"], source["variants"], strict=True):
        components = variant["per_mission"]
        shares = {m["mission_id"]: m["loss_fraction_contribution_error_exact"] for m in components}
        alternatives.append(
            {
                "name": variant["name"],
                "definition_sha256": variant["definition_sha256"],
                "variant_possible_weighted_ticks_exact": variant[
                    "variant_possible_weighted_ticks_exact"
                ],
                "criticality_exact": {
                    m["mission_id"]: str(Fraction(str(m["criticality"])))
                    for m in original["mission_loss"]["per_mission"]
                },
                "unavailable_ticks_error": _mission_values(
                    {m["mission_id"]: Fraction(m["unavailable_ticks_error"]) for m in components},
                    "simulation_ticks",
                ),
                "weighted_loss_error": _mission_values(
                    {m["mission_id"]: Fraction(m["weighted_loss_error_exact"]) for m in components},
                    "criticality_weighted_mission_ticks",
                ),
                "loss_fraction_contribution_error": _mission_values(
                    {name: Fraction(v) if v is not None else None for name, v in shares.items()},
                    "fraction_of_possible_weighted_ticks",
                ),
            }
        )
    return {
        "study_sha256": comparison["study_sha256"],
        "source_sha256": comparison["source_sha256"],
        "truth_scenario_sha256": comparison["truth_scenario_sha256"],
        "reference_possible_weighted_ticks_exact": comparison[
            "reference_possible_weighted_ticks_exact"
        ],
        "direction": comparison["direction"],
        "variants": alternatives,
    }


def _consequences(native: NativeMission, source: Mapping[str, Any] | None) -> dict[str, object]:
    if native.missions is None or native.totals is None:
        raise ValueError("Mission distributions require measured episodes")
    weights = {m.mission_id: m.criticality for m in native.missions}
    down = {m.mission_id: Fraction(m.unavailable_ticks) for m in native.missions}
    exact = {name: Fraction(str(weight)) for name, weight in weights.items()}
    durations = recovery_distribution(native)
    recovery = cast(dict[str, Any], durations["census"])
    return {
        "horizon_ticks": native.horizon_ticks,
        "criticality_exact": {name: str(weight) for name, weight in exact.items()},
        "unavailable_ticks": _mission_values(down, "simulation_ticks"),
        "weighted_loss": _mission_values(
            {name: value * exact[name] for name, value in down.items()},
            "criticality_weighted_mission_ticks",
        ),
        "recovery": {
            **recovery,
            "unit": durations["unit"],
            "population": durations["population"],
            "completed_duration_histogram": [
                entry
                | {"fraction_exact": str(Fraction(entry["spells"], recovery["completed_spells"]))}
                for entry in recovery["completed_duration_histogram"]
            ],
            "sum_completed_ticks": native.totals.completed_recovery_sum_ticks
            if native.totals.completed_recovery_count
            else None,
            "completed_observations": [
                {"mission_id": m.mission_id, "spell": i, "ticks": spell.recovery_ticks}
                for m in native.missions
                for i, spell in enumerate(m.recovery_spells, 1)
                if spell.recovery_ticks is not None
            ],
        },
        "model_errors": _model_errors(source, native, weights) if source is not None else None,
    }


def _profile(
    attempt: PlannedAttempt, row: Mapping[str, Any], plan_sha256: str
) -> tuple[str, str | None, dict[str, object] | None]:
    declared = attempt.model_dump(exclude={"unit_validation"})
    if canonical_sha256({k: row.get(k) for k in declared}) != canonical_sha256(declared):
        raise ValueError("Mission observation differs from its declared slot")
    if (
        not isinstance(row.get("reason"), str)
        or not row["reason"]
        or (row["reason"] == "verified_completion") != (row.get("status") == "COMPLETED")
    ):
        raise ValueError("Missing or inconsistent disposition for a declared mission slot")
    metric = row.get("metrics")
    if row.get("status") != "COMPLETED":
        if (
            row.get("status") not in ("FAILED", "TIMED_OUT", "INVALID", "INCOMPLETE")
            or metric is not None
            or row.get("metrics_sha256") is not None
        ):
            raise ValueError("Unqualified slot cannot contribute mission measurements")
        return "excluded", None, None
    if (
        row.get("retained_status") != "COMPLETED"
        or not isinstance(metric, Mapping)
        or canonical_sha256(metric) != row.get("metrics_sha256")
        or row.get("observed_plan_sha256") != plan_sha256
        or row.get("observed_invocation_id") != attempt.invocation_id
        or type(row.get("observed_seed")) is not int
        or row["observed_seed"] != attempt.seed
        or row.get("observed") != attempt.expected.model_dump()
        or row.get("metric_dictionary_sha256") != attempt.expected.metric_dictionary_sha256
    ):
        raise ValueError("Completion does not bind its mission inputs")
    source = metric.get("mission_model_sensitivity")
    if "mission_model_sensitivity" in metric and not isinstance(source, Mapping):
        raise ValueError("Mission study must be an observed mapping")
    if "mission_measurements" not in metric:
        if source is not None:
            raise ValueError("Mission model errors require a native reference")
        return "native_mission_profile_absent", None, None
    wire = metric["mission_measurements"]
    if not isinstance(wire, Mapping) or "format" not in wire:
        raise ValueError("Mission measurements require a versioned record")
    native = NativeMission.model_validate(wire)
    digest = canonical_sha256({"native": native, "study": source})
    if native.status == "not_modeled":
        if source is not None:
            raise ValueError("An unmodeled slot cannot supply a mission study")
        return native.status, digest, None
    return native.status, digest, _consequences(native, source)


def planned_mission_distributions(
    plan: ComparisonPlan, rows: Sequence[Mapping[str, Any]]
) -> dict[str, object]:
    """Describe one profile per exact input and seed, retaining every original slot."""
    plan_sha256 = canonical_sha256(plan)
    groups: dict[str, list[tuple[PlannedAttempt, Mapping[str, Any]]]] = {}
    for attempt, row in zip(plan.attempts, rows, strict=True):
        key = canonical_sha256(
            {
                "expected": attempt.expected,
                "comparison_mode": attempt.comparison_mode,
                "seed": attempt.seed,
            }
        )
        groups.setdefault(key, []).append((attempt, row))

    cells = []
    for key, members in groups.items():
        first = members[0][0]
        slots = []
        counts: Counter[str] = Counter()
        profiles: dict[str | None, tuple[str, dict[str, object] | None]] = {}
        for attempt, row in members:
            eligibility, digest, distribution = _profile(attempt, row, plan_sha256)
            counts[row["status"]] += 1
            if row["status"] == "COMPLETED":
                profiles[digest] = (eligibility, distribution)
            slots.append(
                {
                    "attempt_id": attempt.attempt_id,
                    "invocation_id": attempt.invocation_id,
                    "cell_id": attempt.cell_id,
                    "status": row["status"],
                    "reason": row["reason"],
                    "native_status": eligibility,
                    "profile_sha256": digest,
                }
            )
        if len(profiles) == 1:
            status, result = next(iter(profiles.values()))
        else:
            status = "discordant_verified_replays" if profiles else "no_verified_completion"
            result = None
        contributing = counts["COMPLETED"] if result is not None else 0
        with_study = (
            contributing if result is not None and result["model_errors"] is not None else 0
        )
        cells.append(
            {
                "input_and_seed_sha256": key,
                "seed": first.seed,
                "comparison_mode": first.comparison_mode,
                "expected": first.expected.model_dump(),
                "declared_slots": len(members),
                "status_counts": dict(counts),
                "slots": slots,
                "distinct_verified_profiles": len(profiles.keys() - {None}),
                "status": status,
                "mission_slots": {
                    "observed": contributing,
                    "withheld": len(members) - contributing,
                },
                "model_error_slots": {
                    "observed": with_study,
                    "withheld": len(members) - with_study,
                },
                "distribution": result,
            }
        )
    return {
        "format": "pacd-planned-mission-distributions-v1",
        "plan_sha256": plan_sha256,
        "declared_slots": len(plan.attempts),
        "distinct_input_seed_groups": len(cells),
        "sampling": "descriptive_within_episode",
        "cells": cells,
    }
