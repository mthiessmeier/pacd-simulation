"""Polymorphism classes exercised in an authenticated guarded episode."""

import json
from collections.abc import Iterable, Mapping
from typing import Final, cast, get_args

from pacd_sim.metrics.dispositions import fraction
from pacd_sim.schema import OperatorCategory

# Only concrete operators with a governed, verifiable variation have a class here.
_ACTION_CLASSES: Final[Mapping[str, OperatorCategory]] = {"switch_sensing_profile": "sensing"}


def polymorphism_class_coverage(rows: Iterable[Mapping[str, object]]) -> dict[str, object]:
    """Measure historical use after the caller has verified the complete event stream."""
    counts = dict.fromkeys(get_args(OperatorCategory.__value__), 0)
    pending: dict[tuple[str, str], OperatorCategory] = {}
    actions = []
    for row in rows:
        if row["event_type"] != "guarded_review" or row["outcome"] not in ("pending", "verified"):
            continue
        payload = json.loads(cast(str, row["payload_json"]))
        digest = payload["request_digest"]
        if row["outcome"] == "pending":
            action = payload["binding"]["action"]
            category = _ACTION_CLASSES.get(action["action_type"])
            if category is not None:
                pending[digest, action["id"]] = category
        else:
            verification = payload["verification"]
            action_id = verification["action_id"]
            category = pending.pop((digest, action_id), None)
            if category is not None:
                counts[category] += 1
                actions.append(
                    {
                        "class": category,
                        "request_digest": digest,
                        "action_id": action_id,
                        "execution_id": verification["execution_id"],
                        "tick": int(cast(float, row["tick"])),
                    }
                )

    return {
        "format": "pacd-polymorphism-class-coverage-v1",
        "metric_id": "POL-001",
        "verified_executions_by_class": counts,
        "verified_actions": actions,
        "coverage": fraction(
            sum(count > 0 for count in counts.values()),
            len(counts),
            "fraction_of_polymorphism_classes",
        ),
    }
