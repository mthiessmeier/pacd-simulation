"""Descriptive recovery durations within verified episodes and exactly matched plan repeats."""

from collections import Counter
from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.metrics.native_mission import NativeMission
from pacd_sim.reproducibility.canonical import canonical_sha256


def recovery_distribution(mission: NativeMission) -> dict[str, object]:
    result: dict[str, object] = {
        "format": "pacd-recovery-duration-distribution-v1",
        "unit": "simulation_ticks",
        "population": "mission_outage_spells_within_one_verified_episode",
        "status": mission.status,
        "horizon_ticks": mission.horizon_ticks,
        "census": None,
    }
    if mission.missions is None:
        return result
    completed: list[tuple[int, str, int, int, int]] = []
    censored = []
    lower_bounds: list[int] = []
    censor_counts: Counter[str] = Counter()
    for m in mission.missions:
        for ordinal, spell in enumerate(m.recovery_spells, 1):
            if spell.recovery_ticks is not None:
                if spell.onset_tick is None or spell.restored_tick is None:
                    raise ValueError("Completed recovery requires two observed endpoints")
                completed.append(
                    (
                        spell.recovery_ticks,
                        m.mission_id,
                        ordinal,
                        spell.onset_tick,
                        spell.restored_tick,
                    )
                )
                continue
            kind = (
                "both"
                if spell.onset_tick is None and spell.restored_tick is None
                else "left"
                if spell.onset_tick is None
                else "right"
            )
            censor_counts[kind] += 1
            lower_bounds.append(spell.observed_ticks)
            censored.append(
                {
                    "mission_id": m.mission_id,
                    "spell": ordinal,
                    "censoring": kind,
                    "onset_tick": spell.onset_tick,
                    "restored_tick": spell.restored_tick,
                    "observed_lower_bound_ticks": spell.observed_ticks,
                }
            )
    completed.sort()
    durations = [spell[0] for spell in completed]
    histogram = Counter(durations)
    count = len(completed)
    longest = durations[-1] if count else None
    median = (
        str(Fraction(durations[(count - 1) // 2] + durations[count // 2], 2)) if count else None
    )
    observed_lower_bound = max([*durations, *lower_bounds], default=None)
    result["census"] = {
        "mission_count": len(mission.missions),
        "total_spells": count + len(censored),
        "completed_spells": count,
        "censored_counts": {key: censor_counts[key] for key in ("left", "right", "both")},
        "completed_duration_histogram": [{"ticks": d, "spells": n} for d, n in histogram.items()],
        "mean_completed_ticks_exact": str(Fraction(sum(durations), count)) if count else None,
        "median_completed_ticks_exact": median,
        "minimum_completed_ticks": durations[0] if count else None,
        "maximum_completed_ticks": longest,
        "longest_completed_spells": [
            {"mission_id": m, "spell": ordinal, "onset_tick": onset, "restored_tick": restored}
            for duration, m, ordinal, onset, restored in completed
            if duration == longest
        ],
        "censored_spells": censored,
        "maximum_all_spells_lower_bound_ticks": observed_lower_bound,
        "maximum_all_spells_exact_ticks": None if censored else longest,
    }
    return result


def planned_recovery_distributions(
    plan: ComparisonPlan, rows: Sequence[Mapping[str, Any]]
) -> dict[str, object]:
    """Repetitions remain attempts in the denominator and have one cell-level description."""
    if len(rows) != len(plan.attempts):
        raise ValueError("Recovery slot population differs from the pinned plan")
    groups: dict[str, list[int]] = {}
    for index, attempt in enumerate(plan.attempts):
        key = canonical_sha256(
            {
                "expected": attempt.expected,
                "seed": attempt.seed,
                "comparison_mode": attempt.comparison_mode,
            }
        )
        groups.setdefault(key, []).append(index)

    cells = []
    for key, indices in groups.items():
        profiles: dict[str, dict[str, object]] = {}
        slots = []
        counts: Counter[str] = Counter()
        for index in indices:
            attempt, row = plan.attempts[index], rows[index]
            if row["attempt_id"] != attempt.attempt_id:
                raise ValueError("Recovery observation does not match its declared slot")
            metrics = row["metrics"]
            identity = None
            eligibility = row["reason"]
            if row["status"] == "COMPLETED":
                if metrics is None or "recovery_distribution" not in metrics:
                    eligibility = "native_mission_profile_absent"
                else:
                    description = metrics["recovery_distribution"]
                    eligibility = description["status"]
                    identity = canonical_sha256(metrics["mission_measurements"])
                    profiles[identity] = description
            counts[row["status"]] += 1
            slots.append(
                {
                    "attempt_id": attempt.attempt_id,
                    "cell_id": attempt.cell_id,
                    "status": row["status"],
                    "eligibility": eligibility,
                    "native_mission_sha256": identity,
                }
            )
        first = plan.attempts[indices[0]]
        status = (
            "discordant_verified_replays"
            if len(profiles) > 1
            else "verified_native_profile"
            if profiles
            else "no_verified_native_profile"
        )
        cells.append(
            {
                "input_and_seed_sha256": key,
                "seed": first.seed,
                "expected": first.expected.model_dump(),
                "comparison_mode": first.comparison_mode,
                "slots": slots,
                "status_counts": dict(counts),
                "distinct_native_results": len(profiles),
                "status": status,
                "distribution": next(iter(profiles.values())) if len(profiles) == 1 else None,
            }
        )
    return {
        "format": "pacd-planned-recovery-distributions-v1",
        "declared_slots": len(plan.attempts),
        "distinct_input_seed_groups": len(cells),
        "sampling": "descriptive_within_episode",
        "cells": cells,
    }
