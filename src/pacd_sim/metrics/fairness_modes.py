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
    enrolled_contracts = []
    compared: dict[tuple[str, str, int, str], set[tuple[str, str, str]]] = {}
    for attempt, row in zip(attempts, rows, strict=True):
        groups[attempt.comparison_mode].append(row)
        contract = attempt.expected.condition_contract
        if attempt.comparison_mode == "system_level":
            observed = row.get("mode_binding") if row["status"] == "COMPLETED" else None
            enrolled_contracts.append(
                {
                    "attempt_id": attempt.attempt_id,
                    "invocation_id": attempt.invocation_id,
                    "declared": contract.model_dump() if contract is not None else None,
                    "observed": observed,
                }
            )
            if contract is not None and observed is not None:
                key = (
                    contract.comparison_context_sha256,
                    attempt.expected.code_commit,
                    attempt.seed,
                    attempt.expected.seed_registry_sha256,
                )
                compared.setdefault(key, set()).add(
                    (contract.condition, contract.actions, contract.observations)
                )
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
    result: dict[str, object] = {
        "format": "pacd-development-fairness-modes-v1",
        "plan_sha256": plan_sha256,
        "modes": modes,
        "controlled_pairs": controlled,
        "eligible_controlled_pairs": sum(pair["status"] == "matched" for pair in controlled),
        "system_level_asymmetry_record": "not_collected_in_this_plan_format",
    }
    if any(slot["declared"] is not None for slot in enrolled_contracts):
        result["system_level_asymmetry_record"] = {
            "profile": "condition_contract_v1",
            "slots": enrolled_contracts,
            "comparisons": [
                {
                    "comparison_context_sha256": key[0],
                    "code_commit": key[1],
                    "seed": key[2],
                    "seed_registry_sha256": key[3],
                    "conditions": [
                        {"name": name, "actions": actions, "observations": obs}
                        for name, actions, obs in sorted(members)
                    ],
                    "differing_fields": [
                        field
                        for field, pos in (("actions", 1), ("observations", 2))
                        if len({m[pos] for m in members}) > 1
                    ],
                }
                for key, members in sorted(compared.items())
                if len(members) > 1
            ],
        }
    return result
