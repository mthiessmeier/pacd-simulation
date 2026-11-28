"""Diagnostic session-isolation and service-interruption exposure in verified replay."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Self

from pacd_sim.environment.availability import AvailabilityReport
from pacd_sim.environment.model import EnvironmentState
from pacd_sim.metrics.mission_impact import (
    MissionAction,
    MissionPoint,
    MissionSnapshot,
    membership_intervals,
)


@dataclass(frozen=True, kw_only=True)
class GuardedStatePoint(MissionPoint):
    """Mission, session and service membership from one replayed state."""

    isolated_sessions: tuple[str, ...]
    unavailable_services: tuple[str, ...]

    @classmethod
    def from_state(
        cls,
        state: EnvironmentState,
        availability: AvailabilityReport,
        action: MissionAction | None = None,
        *,
        rollback: bool = False,
    ) -> Self:
        return cls(
            state.tick,
            availability.operational_mission_ids,
            action,
            rollback,
            isolated_sessions=tuple(session.id for session in state.sessions if session.isolated),
            unavailable_services=tuple(
                sorted(set(availability.service_ids) - set(availability.available_service_ids))
            ),
        )


@dataclass
class _Exposure:
    initially_affected: bool = False
    onsets: int = 0
    recoveries: int = 0
    ticks: int = 0


def _exposure(
    entity_ids: Collection[str],
    snapshots: Sequence[MissionSnapshot],
    horizon: int,
    kind: str,
) -> tuple[int, list[dict[str, object]]]:
    rows = {entity: _Exposure() for entity in entity_ids}
    previous: set[str] = set()
    for index, (duration, affected) in enumerate(
        membership_intervals(entity_ids, snapshots, horizon, kind=kind)
    ):
        for entity in affected:
            rows[entity].ticks += duration
        for entity in affected - previous:
            if index == 0:
                rows[entity].initially_affected = True
            else:
                rows[entity].onsets += 1
        for entity in previous - affected:
            rows[entity].recoveries += 1
        previous = affected
    return sum(row.ticks for row in rows.values()), [
        {
            f"{kind}_id": entity,
            "initially_affected": row.initially_affected,
            "onset_count": row.onsets,
            "recovery_count": row.recoveries,
            "affected_ticks": row.ticks,
            "affected_at_horizon": entity in previous,
        }
        for entity, row in sorted(rows.items())
    ]


def user_service_friction(
    session_ids: Collection[str],
    service_ids: Collection[str],
    timeline: Sequence[GuardedStatePoint],
    horizon: int,
) -> dict[str, object]:
    """Integrate both entity classes at equal diagnostic weight over the verified horizon."""
    isolation, sessions = _exposure(
        session_ids, [(p.tick, p.isolated_sessions) for p in timeline], horizon, "session"
    )
    interruption, services = _exposure(
        service_ids, [(p.tick, p.unavailable_services) for p in timeline], horizon, "service"
    )
    friction = isolation + interruption
    possible = horizon * (len(session_ids) + len(service_ids))
    return {
        "format": "pacd-user-service-friction-v1",
        "metric_id": "MIS-006",
        "clock_unit": "simulation_ticks",
        "horizon_ticks": horizon,
        "weights": {"isolated_session_tick": 1, "unavailable_service_tick": 1},
        "per_session": sessions,
        "per_service": services,
        "isolated_session_ticks": isolation,
        "unavailable_service_ticks": interruption,
        "weighted_friction_ticks": friction,
        "possible_weighted_ticks": possible,
        "friction_fraction_exact": str(Fraction(friction, possible)) if possible else None,
        "unmeasured_components": ["reauthentication", "access_denial"],
    }
