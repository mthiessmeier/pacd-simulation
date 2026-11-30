"""Time integrals of binary mission availability, loss and critical-function outages."""

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import chain, pairwise
from typing import Literal

type MissionSnapshot = tuple[int, tuple[str, ...]]


def membership_intervals(
    entity_ids: Collection[str],
    snapshots: Sequence[MissionSnapshot],
    horizon: int,
    *,
    kind: str = "mission",
) -> Iterator[tuple[int, set[str]]]:
    """Yield interval lengths and membership in force, including zero-length transitions."""
    entities = set(entity_ids)
    if len(entities) != len(entity_ids):
        raise ValueError(f"duplicate governed {kind}")
    if not snapshots or snapshots[0][0] != 0:
        raise ValueError(f"{kind} measure requires initial availability at tick zero")
    # The end marker closes the last interval without supplying a new measurement.
    for (start, members), (stop, _) in pairwise(chain(snapshots, [(horizon, ())])):
        if type(start) is not int or type(stop) is not int or stop < start:
            raise ValueError(f"invalid replayed {kind} clock")
        present = set(members)
        if len(present) != len(members) or not present.issubset(entities):
            raise ValueError(f"invalid replayed {kind} membership")
        yield stop - start, present


def _unavailable_ticks(
    mission_ids: Collection[str], snapshots: Sequence[MissionSnapshot], horizon: int
) -> dict[str, int]:
    unavailable = dict.fromkeys(mission_ids, 0)
    for duration, up in membership_intervals(mission_ids, snapshots, horizon):
        for mission in unavailable.keys() - up:
            unavailable[mission] += duration
    return unavailable


def function_availability(
    mission_ids: Collection[str], snapshots: Sequence[MissionSnapshot], horizon: int
) -> dict[str, object]:
    """Measure the operational share of the observed clock for each governed mission."""
    if not mission_ids:
        raise ValueError("mission availability requires at least one governed mission")
    unavailable = _unavailable_ticks(mission_ids, snapshots, horizon)
    possible = horizon * len(unavailable)
    available = possible - sum(unavailable.values())
    return {
        "format": "pacd-function-availability-v1",
        "metric_id": "MIS-001",
        "clock_unit": "simulation_ticks",
        "dependency_model": "required_dependencies_v1",
        "horizon_ticks": horizon,
        "per_mission": [
            {
                "mission_id": mission,
                "available_ticks": horizon - down,
                "possible_ticks": horizon,
                "availability_fraction": (horizon - down) / horizon if horizon else None,
            }
            for mission, down in sorted(unavailable.items())
        ],
        "available_function_ticks": available,
        "possible_function_ticks": possible,
        "availability_fraction": available / possible if possible else None,
    }


def mission_loss(
    weights: Mapping[str, float], snapshots: Sequence[MissionSnapshot], horizon: int
) -> dict[str, object]:
    """Integrate the membership in force on each half-open interval from tick zero."""
    unavailable = _unavailable_ticks(weights, snapshots, horizon)

    per_mission = []
    total_loss = Fraction()
    possible = Fraction()
    for mission, criticality in sorted(weights.items()):
        weight = Fraction(str(criticality))
        loss = weight * unavailable[mission]
        total_loss += loss
        possible += weight * horizon
        per_mission.append(
            {
                "mission_id": mission,
                "criticality": criticality,
                "unavailable_ticks": unavailable[mission],
                "weighted_loss": float(loss),
            }
        )
    ratio = total_loss / possible if possible else None
    return {
        "format": "pacd-mission-loss-v1",
        "metric_id": "MIS-002",
        "horizon_ticks": horizon,
        "per_mission": per_mission,
        "weighted_loss": float(total_loss),
        "possible_weighted_ticks": float(possible),
        "loss_fraction": float(ratio) if ratio is not None else None,
        "loss_fraction_exact": str(ratio) if ratio is not None else None,
    }


def critical_outage(
    mission_ids: Collection[str],
    critical_ids: Collection[str],
    snapshots: Sequence[MissionSnapshot],
    horizon: int,
) -> dict[str, object]:
    """Measure time below operational state for the scenario's designated missions."""
    missions = set(mission_ids)
    critical = set(critical_ids)
    if not critical or len(critical) != len(critical_ids) or not critical.issubset(missions):
        raise ValueError("critical missions must be a nonempty, unique set of governed missions")

    ticks = dict.fromkeys(critical, 0)
    any_outage = 0
    for duration, up in membership_intervals(mission_ids, snapshots, horizon):
        down = critical - up
        if down:
            any_outage += duration
        for mission in down:
            ticks[mission] += duration

    final_up = set(snapshots[-1][1])
    return {
        "format": "pacd-critical-outage-v1",
        "metric_id": "MIS-003",
        "clock_unit": "simulation_ticks",
        "threshold_rule": "binary_unavailable",
        "horizon_ticks": horizon,
        "per_mission": [
            {
                "mission_id": mission,
                "outage_ticks": ticks[mission],
                "unavailable_at_horizon": mission not in final_up,
            }
            for mission in sorted(critical)
        ],
        "outage_function_ticks": sum(ticks.values()),
        "possible_function_ticks": len(critical) * horizon,
        "any_outage_ticks": any_outage,
        "any_outage_fraction": any_outage / horizon if horizon else None,
    }


@dataclass(frozen=True)
class MissionAction:
    """Identifiers of one independently replayed, verified defensive dispatch."""

    request_digest: str
    action_id: str
    execution_id: str


@dataclass(frozen=True)
class MissionPoint:
    """Mission membership at reset or after a replayed defensive or external transition."""

    tick: int
    operational: tuple[str, ...]
    action: MissionAction | None = None
    rollback: bool = False
    external_event_id: str | None = None
    external_kind: Literal["service", "credential"] = "service"


def mission_collateral(
    weights: Mapping[str, float], timeline: Sequence[MissionPoint], horizon: int
) -> dict[str, object]:
    """Charge each outage to its opening transition, for as long as it stays open."""
    snapshots = [(point.tick, point.operational) for point in timeline]
    rates = {mission: Fraction(str(weight)) for mission, weight in weights.items()}
    unattributed = dict.fromkeys(weights, 0)
    ticks_by_action: dict[MissionAction, dict[str, int]] = {}
    rolled_back: set[MissionAction] = set()
    external_ticks: dict[str, dict[str, int]] = {}
    external_groups: dict[str, list[str]] = {}
    owners: dict[str, MissionAction | str | None] = {}
    intervals = membership_intervals(weights, snapshots, horizon)
    for index, (point, (duration, up)) in enumerate(zip(timeline, intervals, strict=True)):
        action = point.action
        external = point.external_event_id
        reset = action is None and external is None
        if reset != (index == 0) or (action is not None and external is not None):
            raise ValueError("mission timeline requires reset followed by bound transitions")
        if point.rollback and action is None:
            raise ValueError("rollback requires a defensive execution")
        if external is not None:
            if not external or external in external_ticks:
                raise ValueError("external changes require distinct event IDs")
            external_ticks[external] = {}
            external_groups.setdefault(point.external_kind, []).append(external)
        if action is not None:
            if point.rollback:
                if action not in ticks_by_action or action in rolled_back:
                    raise ValueError("rollback requires a preceding execution")
                rolled_back.add(action)
            else:
                if action in ticks_by_action:
                    raise ValueError("duplicate mission execution")
                ticks_by_action[action] = {}
        for mission in up:
            owners.pop(mission, None)
        for mission in rates.keys() - up:
            owner = owners.setdefault(mission, action or external)
            if not isinstance(owner, MissionAction):
                unattributed[mission] += duration
            if owner is not None:
                ticks = external_ticks[owner] if isinstance(owner, str) else ticks_by_action[owner]
                ticks[mission] = ticks.get(mission, 0) + duration

    attributed = dict.fromkeys(weights, 0)
    per_action = []
    total = Fraction()
    for action, ticks in ticks_by_action.items():
        cost = Fraction()
        for mission, duration in ticks.items():
            attributed[mission] += duration
            cost += rates[mission] * duration
        total += cost
        per_action.append(
            {
                "action_id": action.action_id,
                "execution_id": action.execution_id,
                "request_digest": action.request_digest,
                "rolled_back": action in rolled_back,
                "attributed_ticks_by_mission": dict(sorted(ticks.items())),
                "weighted_cost": float(cost),
            }
        )
    possible = sum(rates.values(), Fraction()) * horizon
    unassigned_cost = sum((rates[m] * n for m, n in unattributed.items()), Fraction())
    return {
        "format": "pacd-mission-collateral-v1",
        "metric_id": "MIS-005",
        "attribution_model": "guarded_and_external_outage_onset_v1"
        if external_ticks
        else "guarded_outage_onset_v1",
        **{
            f"scripted_{kind}_events": [
                {
                    "event_id": key,
                    "unavailable_ticks_by_mission": dict(sorted(external_ticks[key].items())),
                    "weighted_loss": float(
                        sum((rates[m] * n for m, n in external_ticks[key].items()), Fraction())
                    ),
                }
                for key in keys
            ]
            for kind, keys in external_groups.items()
        },
        "clock_unit": "simulation_ticks",
        "horizon_ticks": horizon,
        "per_action": per_action,
        "per_mission": [
            {
                "mission_id": mission,
                "criticality": weights[mission],
                "attributed_ticks": attributed[mission],
                "unattributed_ticks": unattributed[mission],
            }
            for mission in sorted(weights)
        ],
        "weighted_cost": float(total),
        "unattributed_weighted_loss": float(unassigned_cost),
        "possible_weighted_ticks": float(possible),
        "cost_fraction_exact": str(total / possible) if possible else None,
    }
