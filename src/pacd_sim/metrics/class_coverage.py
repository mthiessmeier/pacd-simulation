"""Coverage, diversity and switching costs for authenticated guarded episodes."""

import json
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Final, TypedDict, cast, get_args

from pacd_sim.configuration import ProfileProbePair
from pacd_sim.metrics.dispositions import fraction
from pacd_sim.schema import OperatorCategory

# Only concrete operators with a governed, verifiable variation have a class here.
_ACTION_CLASSES: Final[Mapping[str, OperatorCategory]] = {"switch_sensing_profile": "sensing"}


@dataclass
class _VerifiedAction:
    action_type: str
    request_digest: str
    action_id: str
    execution_id: str
    tick: int
    bound_price: float | None
    target_id: str | None
    restored_tick: int | None = None


def _verified_actions(
    rows: Iterable[Mapping[str, object]], *, include_restorations: bool
) -> Collection[_VerifiedAction]:
    """Match retained bindings and outcomes after the caller has verified the complete stream."""
    pending: dict[tuple[str, str], tuple[str, float | None, str | None]] = {}
    verified: dict[tuple[str, str, str], _VerifiedAction] = {}
    outcomes = (
        ("pending", "verified", "rolled_back") if include_restorations else ("pending", "verified")
    )
    for row in rows:
        if row["event_type"] != "guarded_review" or row["outcome"] not in outcomes:
            continue
        outcome = row["outcome"]
        payload = json.loads(cast(str, row["payload_json"]))
        digest = payload["request_digest"]
        if outcome == "pending":
            action = payload["binding"]["action"]
            if action["action_type"] in _ACTION_CLASSES:
                pending[digest, action["id"]] = (
                    action["action_type"],
                    action.get("mission_cost"),
                    action.get("target_id"),
                )
        elif outcome == "verified":
            verification = payload["verification"]
            action_id = verification["action_id"]
            binding = pending.pop((digest, action_id), None)
            if binding is not None:
                action_type, price, target_id = binding
                execution_id = verification["execution_id"]
                verified[digest, action_id, execution_id] = _VerifiedAction(
                    action_type,
                    digest,
                    action_id,
                    execution_id,
                    int(cast(float, row["tick"])),
                    price,
                    target_id,
                )
        else:
            rollback = payload["rollback"]
            use = verified.get((digest, rollback["action_id"], rollback["execution_id"]))
            if use is not None:
                use.restored_tick = int(cast(float, row["tick"]))
    return verified.values()


def _class_coverage(actions: Collection[_VerifiedAction]) -> dict[str, object]:
    counts = dict.fromkeys(get_args(OperatorCategory.__value__), 0)
    records = []
    for action in actions:
        category = _ACTION_CLASSES[action.action_type]
        counts[category] += 1
        records.append(
            {
                "class": category,
                "request_digest": action.request_digest,
                "action_id": action.action_id,
                "execution_id": action.execution_id,
                "tick": action.tick,
            }
        )
    return {
        "format": "pacd-polymorphism-class-coverage-v1",
        "metric_id": "POL-001",
        "verified_executions_by_class": counts,
        "verified_actions": records,
        "coverage": fraction(
            sum(count > 0 for count in counts.values()),
            len(counts),
            "fraction_of_polymorphism_classes",
        ),
    }


def _action_diversity(actions: Collection[_VerifiedAction]) -> dict[str, object]:
    counts = Counter(action.action_type for action in actions)
    executions = len(actions)
    pairs = executions**2
    different_type_pairs = pairs - sum(count**2 for count in counts.values())
    restorations = sum(action.restored_tick is not None for action in actions)
    return {
        "format": "pacd-action-diversity-v1",
        "metric_id": "POL-002",
        "verified_executions_by_action_type": dict(sorted(counts.items())),
        "gini_simpson": fraction(
            different_type_pairs, pairs, "different_type_ordered_pair_fraction"
        ),
        "churn": {
            "verified_executions": executions,
            "repeat_executions_by_type": executions - len(counts),
            "verified_restorations": restorations,
            "state_transitions": executions + restorations,
        },
    }


class _SwitchCharge(TypedDict):
    request_digest: str
    action_id: str
    execution_id: str
    tick: int
    operational_cost: float | None
    mission_cost: float | None


def _cost_total(values: Iterable[float | None]) -> float | None:
    total = Fraction()
    for value in values:
        if value is None:
            return None
        total += Fraction(str(value))
    return float(total)


def _switching_cost(
    actions: Collection[_VerifiedAction],
    sensing: Mapping[str, object] | None,
    collateral: Mapping[str, object] | None,
) -> dict[str, object]:
    # MIS-005 already assigns each outage to the verified execution that opened it.
    mission_costs = {}
    if collateral is not None:
        for row in cast(list[Mapping[str, object]], collateral["per_action"]):
            key = (row["request_digest"], row["action_id"], row["execution_id"])
            mission_costs[key] = cast(float, row["weighted_cost"])

    charges: list[_SwitchCharge] = []
    for action in actions:
        if action.action_type == "switch_sensing_profile":
            key = (action.request_digest, action.action_id, action.execution_id)
            charges.append(
                _SwitchCharge(
                    request_digest=action.request_digest,
                    action_id=action.action_id,
                    execution_id=action.execution_id,
                    tick=action.tick,
                    operational_cost=action.bound_price if sensing is not None else None,
                    mission_cost=mission_costs.get(key),
                )
            )
    return {
        "format": "pacd-switching-cost-v1",
        "metric_id": "POL-004",
        "charges": charges,
        "operational_cost": {
            "unit": "normalized_switch_cost",
            "value": _cost_total(c["operational_cost"] for c in charges)
            if sensing is not None
            else None,
        },
        "mission_cost": {
            "unit": "criticality_weighted_mission_ticks",
            "value": _cost_total(c["mission_cost"] for c in charges)
            if collateral is not None
            else None,
        },
        "sensing_exposure": (
            {
                k: sensing[k]
                for k in (
                    "alternate_profile_ticks",
                    "horizon_ticks",
                    "expected_known_profile_ticks",
                )
            }
            if sensing is not None
            else None
        ),
    }


def _profile_decay(
    pair: ProfileProbePair,
    reliability: Mapping[str, object],
    actions: Collection[_VerifiedAction],
    sensing: Mapping[str, object] | None,
    collateral: Mapping[str, object] | None,
) -> dict[str, object]:
    samples = {row["tick"]: row for row in cast(list[Mapping[str, object]], reliability["samples"])}
    before, after = samples[pair.before_tick], samples[pair.after_tick]
    prior, later = before["correct"], after["correct"]
    comparable = isinstance(prior, bool) and isinstance(later, bool)
    applications = []
    events = []
    for action in actions:
        if (
            action.action_type != "switch_sensing_profile"
            or action.target_id != reliability["session_id"]
        ):
            continue
        applied = pair.before_tick < action.tick <= pair.after_tick
        restored = (
            action.restored_tick is not None
            and pair.before_tick < action.restored_tick <= pair.after_tick
        )
        if applied:
            applications.append(action)
        if applied or restored:
            events.append(
                {
                    "request_digest": action.request_digest,
                    "action_id": action.action_id,
                    "execution_id": action.execution_id,
                    "applied_tick": action.tick if applied else None,
                    "restored_tick": action.restored_tick if restored else None,
                }
            )
    cost = _switching_cost(applications, sensing, collateral)
    return {
        "format": "pacd-profile-decay-v1",
        "metric_id": "POL-006",
        "observer_model": reliability["observer_model"],
        "session_id": reliability["session_id"],
        "max_age_ticks": reliability["max_age_ticks"],
        "before": before,
        "after": after,
        "agreement_loss": fraction(
            int(prior is True) - int(later is True) if comparable else 0,
            int(comparable),
            "prior_minus_later_agreement",
        ),
        "observed_variation": bool(events),
        "transitions_by_execution": events,
        "switch_cost": {key: cost[key] for key in ("charges", "operational_cost", "mission_cost")},
    }


def polymorphism_action_metrics(
    rows: Iterable[Mapping[str, object]],
    *,
    include_class_coverage: bool,
    include_action_diversity: bool,
    include_switching_cost: bool = False,
    decay_pair: ProfileProbePair | None = None,
    reliability: Mapping[str, object] | None = None,
    sensing_metrics: Mapping[str, object] | None = None,
    mission_collateral: Mapping[str, object] | None = None,
) -> dict[str, dict[str, object]]:
    actions = _verified_actions(
        rows, include_restorations=include_action_diversity or decay_pair is not None
    )
    result = {}
    if decay_pair is not None and reliability is not None:
        result["profile_decay"] = _profile_decay(
            decay_pair, reliability, actions, sensing_metrics, mission_collateral
        )
    if include_class_coverage:
        result["polymorphism_class_coverage"] = _class_coverage(actions)
    if include_action_diversity:
        result["action_diversity"] = _action_diversity(actions)
    if include_switching_cost:
        result["switching_cost"] = _switching_cost(actions, sensing_metrics, mission_collateral)
    return result


def polymorphism_class_coverage(rows: Iterable[Mapping[str, object]]) -> dict[str, object]:
    """Measure historical use after the caller has verified the complete event stream."""
    return _class_coverage(_verified_actions(rows, include_restorations=False))
