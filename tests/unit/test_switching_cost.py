"""Independent charge and missing-attribution controls for POL-004."""

from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from pacd_sim.metrics.class_coverage import polymorphism_action_metrics

from .test_class_coverage import row


def pending(
    request: str, action: str, price: float, kind: str = "switch_sensing_profile"
) -> dict[str, object]:
    return row(
        "pending",
        request,
        binding={"action": {"id": action, "action_type": kind, "mission_cost": price}},
    )


def verified(request: str, action: str, execution: str) -> dict[str, object]:
    return row("verified", request, verification={"action_id": action, "execution_id": execution})


def collateral_row(request: str, action: str, execution: str, cost: float) -> dict[str, object]:
    return dict(
        request_digest=request, action_id=action, execution_id=execution, weighted_cost=cost
    )


EXPOSURE = dict(alternate_profile_ticks=3, horizon_ticks=8, expected_known_profile_ticks=5.75)


def switching_cost(
    rows: Sequence[Mapping[str, object]],
    sensing: Mapping[str, object] | None,
    collateral: Mapping[str, object] | None,
) -> dict[str, Any]:
    projections = polymorphism_action_metrics(
        iter(rows),
        include_class_coverage=False,
        include_action_diversity=False,
        include_switching_cost=True,
        sensing_metrics=sensing,
        mission_collateral=collateral,
    )
    assert set(projections) == {"switching_cost"}
    return projections["switching_cost"]


def test_each_verified_switch_retains_its_bound_price_and_own_mission_loss() -> None:
    first = verified("r1", "switch", "e1")
    second = dict(verified("r2", "switch", "e2"), tick=7)
    restore = row("rolled_back", "r1", rollback={"action_id": "switch", "execution_id": "e1"})
    rows = [
        pending("r1", "switch", 0.25),
        pending("r2", "switch", 0.95),
        verified("r1", "wrong-id", "unbound"),
        first,
        first,
        restore,
        restore,
        pending("r3", "failed", 0.60),
        row("executed", "r3"),
        row("verification_failed", "r3"),
        pending("r4", "contain", 0.80, "isolate_session"),
        verified("r4", "contain", "e4"),
        pending("r5", "no-change", 0.20, "noop"),
        verified("r5", "no-change", "e5"),
        pending("r6", "no-change", 0.20, "noop"),
        verified("r6", "no-change", "e6"),
        second,
    ]
    # Deliberately reverse the charge order. The episode also has isolation and background loss.
    collateral = {
        "per_action": [
            collateral_row("r2", "switch", "e2", 2.5),
            collateral_row("r4", "contain", "e4", 3.0),
            collateral_row("r1", "switch", "e1", 0.5),
        ],
        "weighted_cost": 6.0,
        "unattributed_weighted_loss": 4.0,
    }
    view = switching_cost(rows, EXPOSURE, collateral)
    assert view == {
        "format": "pacd-switching-cost-v1",
        "metric_id": "POL-004",
        "charges": [
            dict(
                request_digest="r1",
                action_id="switch",
                execution_id="e1",
                tick=4,
                operational_cost=0.25,
                mission_cost=0.5,
            ),
            dict(
                request_digest="r2",
                action_id="switch",
                execution_id="e2",
                tick=7,
                operational_cost=0.95,
                mission_cost=2.5,
            ),
        ],
        "operational_cost": {"unit": "normalized_switch_cost", "value": 1.2},
        "mission_cost": {"unit": "criticality_weighted_mission_ticks", "value": 3.0},
        "sensing_exposure": EXPOSURE,
    }


@pytest.mark.parametrize("key", ["request_digest", "action_id", "execution_id"])
def test_missing_any_part_of_one_join_withholds_the_mission_total(key: str) -> None:
    rows = [
        pending("r1", "switch", 0.25),
        verified("r1", "switch", "e1"),
        pending("r2", "switch", 0.95),
        verified("r2", "switch", "e2"),
    ]
    mismatch = collateral_row("r2", "switch", "e2", 2.5)
    mismatch[key] = "mismatch"
    costs = switching_cost(
        rows, EXPOSURE, {"per_action": [collateral_row("r1", "switch", "e1", 0.0), mismatch]}
    )
    assert [charge["mission_cost"] for charge in costs["charges"]] == [0.0, None]
    assert costs["operational_cost"]["value"] == 1.2
    assert costs["mission_cost"]["value"] is None


def test_verified_zero_price_survives_absent_mission_model() -> None:
    rows = [pending("r1", "switch", 0.0), verified("r1", "switch", "e1")]
    cost = switching_cost(rows, EXPOSURE, None)
    (charge,) = cost["charges"]
    assert charge["operational_cost"] == cost["operational_cost"]["value"] == 0.0
    assert charge["mission_cost"] is cost["mission_cost"]["value"] is None


@pytest.mark.parametrize("with_sensing", [False, True])
@pytest.mark.parametrize("with_missions", [False, True])
def test_zero_actions_distinguish_measured_zero_from_missing_models(
    with_sensing: bool, with_missions: bool
) -> None:
    exposure = dict(alternate_profile_ticks=0, horizon_ticks=8, expected_known_profile_ticks=8.0)
    cost = switching_cost(
        [], exposure if with_sensing else None, {"per_action": []} if with_missions else None
    )
    assert cost["charges"] == []
    assert cost["operational_cost"]["value"] == (0.0 if with_sensing else None)
    assert cost["mission_cost"]["value"] == (0.0 if with_missions else None)
    assert cost["sensing_exposure"] == (exposure if with_sensing else None)
