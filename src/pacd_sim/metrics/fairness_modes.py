"""Attribute registered development observations to the mode enrolled by the original plan."""

from collections import Counter
from collections.abc import Iterable
from types import MappingProxyType
from typing import cast

from pacd_sim.comparison import PlannedAttempt
from pacd_sim.metrics.dispositions import EpisodeDispositions

MODE_IDENTIFIERS = MappingProxyType(
    {
        "controlled": "controlled_equivalence_v1",
        "system_level": "authentic_system_v1",
    }
)


def mode_binding(attempt: PlannedAttempt, verified: bool, plan_sha256: str) -> dict[str, object]:
    identifier = MODE_IDENTIFIERS[attempt.comparison_mode]
    return {
        "declared_id": identifier,
        "verified_id": identifier if verified else None,
        "plan_sha256": plan_sha256,
        "verified_invocation_id": attempt.invocation_id if verified else None,
    }


def fairness_modes(
    pairs: Iterable[dict[str, object]],
    attempts: Iterable[PlannedAttempt],
    rows: list[dict[str, object]],
    plan_sha256: str,
) -> dict[str, object]:
    groups: dict[str, list[dict[str, object]]] = {mode: [] for mode in MODE_IDENTIFIERS}
    for attempt, row in zip(attempts, rows, strict=True):
        groups[attempt.comparison_mode].append(row)
    modes = []
    for mode, slots in groups.items():
        observed = [
            cast(EpisodeDispositions, row["metrics"])
            for row in slots
            if row["status"] == "COMPLETED"
        ]
        counts: Counter[str] = Counter()
        for metric in observed:
            counts.update(metric["counts"])
        modes.append(
            {
                "mode": mode,
                "id": MODE_IDENTIFIERS[mode],
                "registered_attempts": len(slots),
                "verified_attempts": len(observed),
                "withheld_attempts": len(slots) - len(observed),
                "observed_counts": dict(counts) if observed else None,
            }
        )
    # The existing pair validator permits only two controlled conditions; reuse its eligibility.
    controlled = [{"pair_id": pair["pair_id"], "status": pair["status"]} for pair in pairs]
    return {
        "format": "pacd-development-fairness-modes-v1",
        "plan_sha256": plan_sha256,
        "modes": modes,
        "controlled_pairs": controlled,
        "eligible_controlled_pairs": sum(pair["status"] == "matched" for pair in controlled),
        "system_level_asymmetry_record": "not_collected_in_this_plan_format",
    }
