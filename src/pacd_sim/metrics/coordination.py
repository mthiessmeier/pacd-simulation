"""POL-007 differences for prospectively matched diagnostic review episodes."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pacd_sim.comparison import PlannedAttempt, coordinated_config_sha256
from pacd_sim.metrics.dispositions import fraction
from pacd_sim.metrics.paired_inputs import ControlledInputs, input_parity
from pacd_sim.metrics.resource_pairs import (
    ResourceDifference,
    ResourceRuntime,
    pair_resource_observations,
    resource_denominators,
)
from pacd_sim.reproducibility.canonical import canonical_sha256

if TYPE_CHECKING:
    from pacd_sim.metrics.registered import Outcome


def _count(view: object, key: str) -> int | None:
    value = view.get(key) if isinstance(view, Mapping) else None
    return value if type(value) is int else None


@dataclass(frozen=True)
class CoordinationEvidence:
    coordinated_config_sha256: str
    decision_inputs_sha256: str
    forwarded_referrals: int | None
    unavailable_mission_ticks: int | None
    resource_runtime: ResourceRuntime | None = None
    inputs: ControlledInputs | None = None

    @classmethod
    def from_verified(
        cls,
        config: Mapping[str, object],
        rows: Iterable[Mapping[str, object]],
        guarded: Mapping[str, object],
        *,
        resource_runtime: ResourceRuntime | None = None,
        inputs: ControlledInputs | None = None,
    ) -> CoordinationEvidence:
        """Project the pre-arbitration evidence from the verifier's authenticated rows."""
        trace = []
        for row in rows:
            if row["event_type"] == "baseline_decision":
                decision = json.loads(str(row["payload_json"]))
                ballot = decision["specialist_review"]
                trace.append(
                    {
                        "tick": row["tick"],
                        "subject": row["entity_id"],
                        "observation_id": decision["observation_id"],
                        "observation_sha256": decision["observation_sha256"],
                        **{
                            key: ballot[key]
                            for key in (
                                "opportunity",
                                "role_action_ids",
                                "previous_elevated_tick",
                                "corroboration_outcome",
                                "offered_action_ids",
                            )
                        },
                    }
                )
        return cls(
            coordinated_config_sha256(config),
            canonical_sha256(trace),
            _count(guarded.get("proposal_arbitration"), "forwarded"),
            _count(guarded.get("mission_availability"), "unavailable_mission_ticks"),
            resource_runtime,
            inputs,
        )


def _member(attempt: PlannedAttempt, outcome: Outcome) -> dict[str, object]:
    data = outcome.coordination_evidence if outcome.status == "COMPLETED" else None
    return {
        "attempt_id": attempt.attempt_id,
        "invocation_id": attempt.invocation_id,
        "run_id": outcome.run_id,
        "status": outcome.status,
        "reason": outcome.reason,
        "decision_inputs_sha256": data.decision_inputs_sha256 if data else None,
        "observed_coordinated_config_sha256": data.coordinated_config_sha256 if data else None,
        "forwarded_referrals": data.forwarded_referrals if data else None,
        "unavailable_mission_ticks": data.unavailable_mission_ticks if data else None,
    }


def paired_coordination_report(
    pairs: Mapping[str, tuple[PlannedAttempt, PlannedAttempt]],
    outcomes: Mapping[str, Outcome],
    *,
    include_resources: bool = False,
    include_inputs: bool = False,
) -> dict[str, object]:
    rows = []
    resource_observations: list[dict[str, ResourceDifference]] = []
    matched = 0
    differences: dict[str, list[int]] = {"forwarded_referrals": [], "unavailable_mission_ticks": []}
    for pair_id, (coordinated, independent) in pairs.items():
        coordinated_member = _member(coordinated, outcomes[coordinated.attempt_id])
        independent_member = _member(independent, outcomes[independent.attempt_id])
        left = outcomes[coordinated.attempt_id].coordination_evidence
        right = outcomes[independent.attempt_id].coordination_evidence
        left_inputs = left.inputs if left and coordinated_member["status"] == "COMPLETED" else None
        right_inputs = (
            right.inputs if right and independent_member["status"] == "COMPLETED" else None
        )
        if (
            coordinated_member["status"] != "COMPLETED"
            or independent_member["status"] != "COMPLETED"
        ):
            status = "partner_not_completed"
        elif (
            coordinated.coordination_pair is None
            or coordinated_member["observed_coordinated_config_sha256"]
            != coordinated.coordination_pair.coordinated_config_sha256
            or independent_member["observed_coordinated_config_sha256"]
            != coordinated_member["observed_coordinated_config_sha256"]
        ):
            status = "controlled_inputs_mismatch"
        elif (
            coordinated_member["decision_inputs_sha256"] is None
            or coordinated_member["decision_inputs_sha256"]
            != independent_member["decision_inputs_sha256"]
        ):
            status = "decision_inputs_mismatch"
        elif include_inputs and (
            left_inputs is None or right_inputs is None or left_inputs.common != right_inputs.common
        ):
            status = "controlled_inputs_mismatch"
        else:
            status = "matched"
            matched += 1
        delta: dict[str, int | None] = {}
        for key, values in differences.items():
            independent_value = independent_member[key]
            coordinated_value = coordinated_member[key]
            if (
                status == "matched"
                and type(independent_value) is int
                and type(coordinated_value) is int
            ):
                value = independent_value - coordinated_value
                values.append(value)
                delta[key] = value
            else:
                delta[key] = None
        extensions: dict[str, object] = {}
        if include_inputs:
            extensions["input_parity"] = input_parity(status, left_inputs, right_inputs)
        if include_resources:
            pair_resources, observed = pair_resource_observations(
                status, outcomes[coordinated.attempt_id], outcomes[independent.attempt_id]
            )
            extensions["worker_resources"] = pair_resources
            resource_observations.append(observed)
        rows.append(
            {
                "pair_id": pair_id,
                "seed": coordinated.seed,
                "status": status,
                "coordinated": coordinated_member,
                "independent": independent_member,
                "independent_minus_coordinated": delta,
                **extensions,
            }
        )
    return {
        "format": "pacd-paired-coordination-v1",
        "metric_id": "POL-007",
        "treatment_difference": "duplicate_arbitration_before_shared_episode_gate",
        "pairs": rows,
        **(
            {"worker_resource_denominators": resource_denominators(resource_observations)}
            if include_resources
            else {}
        ),
        "matched_fraction": fraction(matched, len(rows), "fraction_of_enrolled_pairs"),
        "mean_independent_minus_coordinated": {
            key: fraction(sum(values), len(values), f"{key}_per_measured_pair")
            for key, values in differences.items()
        },
    }
