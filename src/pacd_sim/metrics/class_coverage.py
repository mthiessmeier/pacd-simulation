"""Class coverage and action diversity for authenticated guarded episodes."""

import json
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Final, cast, get_args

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
    restored: bool = False


def _verified_actions(
    rows: Iterable[Mapping[str, object]], *, include_restorations: bool
) -> Collection[_VerifiedAction]:
    """Match retained bindings and outcomes after the caller has verified the complete stream."""
    pending: dict[tuple[str, str], str] = {}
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
                pending[digest, action["id"]] = action["action_type"]
        elif outcome == "verified":
            verification = payload["verification"]
            action_id = verification["action_id"]
            action_type = pending.pop((digest, action_id), None)
            if action_type is not None:
                execution_id = verification["execution_id"]
                verified[digest, action_id, execution_id] = _VerifiedAction(
                    action_type, digest, action_id, execution_id, int(cast(float, row["tick"]))
                )
        else:
            rollback = payload["rollback"]
            use = verified.get((digest, rollback["action_id"], rollback["execution_id"]))
            if use is not None:
                use.restored = True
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
    restorations = sum(action.restored for action in actions)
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


def polymorphism_action_metrics(
    rows: Iterable[Mapping[str, object]],
    *,
    include_class_coverage: bool,
    include_action_diversity: bool,
) -> dict[str, dict[str, object]]:
    actions = _verified_actions(rows, include_restorations=include_action_diversity)
    result = {}
    if include_class_coverage:
        result["polymorphism_class_coverage"] = _class_coverage(actions)
    if include_action_diversity:
        result["action_diversity"] = _action_diversity(actions)
    return result


def polymorphism_class_coverage(rows: Iterable[Mapping[str, object]]) -> dict[str, object]:
    """Measure historical use after the caller has verified the complete event stream."""
    return _class_coverage(_verified_actions(rows, include_restorations=False))
