"""Endpoint selection, verified transition boundaries, and switch-specific costs."""

from typing import Any, cast

import pytest
from pydantic import ValidationError

from pacd_sim.configuration import PassiveProfileBeliefs, ProfileProbePair
from pacd_sim.metrics.class_coverage import polymorphism_action_metrics

from .test_class_coverage import row
from .test_profile_reliability import probe, script
from .test_switching_cost import EXPOSURE, collateral_row


@pytest.mark.parametrize(
    "pair",
    [
        None,
        {},
        {"before_tick": 0, "after_tick": 1},
        {"before_tick": 2, "after_tick": 0},
        {"before_tick": 2, "after_tick": 2},
    ],
)
def test_pair_requires_two_ordered_existing_probes(pair: object) -> None:
    with pytest.raises(ValidationError):
        PassiveProfileBeliefs.model_validate(
            {**script(probe(0, 0), probe(2, 2)), "decay_pair": pair}
        )


def switches(action: str, target: str, start: int, restore: int | None) -> list[dict[str, object]]:
    kind = "switch_sensing_profile"
    identity = {"action_id": action, "execution_id": "exec-" + action}
    events = [
        dict(
            row(
                "pending",
                action,
                binding={
                    "action": {
                        "action_type": kind,
                        "target_id": target,
                        "id": action,
                        "mission_cost": 0.25,
                    }
                },
            ),
            tick=start,
        ),
        dict(row("verified", action, verification=identity), tick=start),
    ]
    if restore is not None:
        events.append(dict(row("rolled_back", action, rollback=identity), tick=restore))
    return events


@pytest.mark.parametrize(
    "prior,later,loss,count",
    [
        (True, False, 1, 1),
        (False, True, -1, 1),
        (False, False, 0, 1),
        (None, True, None, 0),
        (False, None, None, 0),
        (None, None, None, 0),
    ],
)
def test_matched_probes_and_interval_charges(
    prior: bool | None, later: bool | None, loss: int | None, count: int
) -> None:
    events = (
        switches("left", "target", 2, 3)
        + switches("right", "target", 5, 6)
        + switches("early", "target", 0, 2)
        + switches("other", "another", 4, 4)
    )
    script_data = {
        "observer_model": "test",
        "session_id": "target",
        "max_age_ticks": 1,
        "samples": [{"tick": 2, "correct": prior}, {"tick": 5, "correct": later}],
    }
    verified = sorted(events, key=lambda event: cast(int, event["tick"]))
    kwargs: dict[str, Any] = dict(
        include_class_coverage=False,
        include_action_diversity=False,
        decay_pair=ProfileProbePair(before_tick=2, after_tick=5),
        reliability=script_data,
        sensing_metrics=EXPOSURE,
    )
    view: dict[str, Any] = polymorphism_action_metrics(
        verified,
        **kwargs,
        mission_collateral={
            "per_action": [
                collateral_row(k, k, "exec-" + k, cost)
                for k, cost in (("left", 9), ("right", 2.5), ("other", 8))
            ]
        },
    )["profile_decay"]
    assert (
        view["agreement_loss"]["value"] == loss and view["agreement_loss"]["denominator"] == count
    )
    assert view["observed_variation"]
    assert [
        (x["action_id"], x["applied_tick"], x["restored_tick"])
        for x in view["transitions_by_execution"]
    ] == [("left", None, 3), ("right", 5, None)]
    assert [x["action_id"] for x in view["switch_cost"]["charges"]] == ["right"]
    assert view["switch_cost"]["operational_cost"]["value"] == 0.25
    assert view["switch_cost"]["mission_cost"]["value"] == 2.5
    unknown: dict[str, Any] = polymorphism_action_metrics(
        verified, **kwargs, mission_collateral={"per_action": []}
    )["profile_decay"]
    assert unknown["switch_cost"]["mission_cost"]["value"] is None
