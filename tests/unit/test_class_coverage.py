"""The six-class denominator is stable across repeated and withheld actions."""

import json

from pacd_sim.metrics.class_coverage import polymorphism_class_coverage


def row(outcome: str, digest: str, **payload: object) -> dict[str, object]:
    return {
        "event_type": "guarded_review",
        "outcome": outcome,
        "tick": 4.0,
        "payload_json": json.dumps({"request_digest": digest, **payload}),
    }


def test_only_distinct_verified_classes_contribute_to_the_fraction() -> None:
    switch = {"action_type": "switch_sensing_profile", "id": "switch"}
    isolation = {"action_type": "isolate_session", "id": "contain"}
    rows = [
        row("pending", "r1", binding={"action": switch}),
        row("approved", "r1"),
        row("pending", "r2", binding={"action": switch}),
        row("verified", "r2", verification={"action_id": "switch", "execution_id": "e2"}),
        row("rolled_back", "r2"),
        row("verified", "r1", verification={"action_id": "switch", "execution_id": "e1"}),
        row("pending", "r3", binding={"action": isolation}),
        row("verified", "r3", verification={"action_id": "contain", "execution_id": "e3"}),
        row("pending", "r4", binding={"action": switch}),
        row("verification_failed", "r4"),
    ]
    view = polymorphism_class_coverage(iter(rows))
    assert view["metric_id"] == "POL-001"
    assert view["verified_executions_by_class"] == {
        "sensing": 2,
        "deception": 0,
        "infrastructure": 0,
        "identity": 0,
        "response": 0,
        "coordination": 0,
    }
    assert view["coverage"] == dict(
        numerator=1, denominator=6, value=1 / 6, unit="fraction_of_polymorphism_classes"
    )
    assert view["verified_actions"] == [
        {
            "class": "sensing",
            "request_digest": request,
            "action_id": "switch",
            "execution_id": execution,
            "tick": 4,
        }
        for request, execution in (("r2", "e2"), ("r1", "e1"))
    ]
