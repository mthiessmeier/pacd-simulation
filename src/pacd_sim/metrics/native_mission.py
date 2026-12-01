"""Physical episode fields for time-weighted binary mission availability and recovery."""

from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Literal, Self

from pydantic import Field, model_validator

from pacd_sim.metrics.mission_impact import MissionSnapshot, function_availability, mission_loss
from pacd_sim.metrics.mission_recovery import mission_recovery
from pacd_sim.schema import Signed64Count, StableId, StrictFrozenModel


class RecoverySpell(StrictFrozenModel):
    onset_tick: Signed64Count | None
    restored_tick: Signed64Count | None
    observed_ticks: Signed64Count
    recovery_ticks: Signed64Count | None


class MissionMeasure(StrictFrozenModel):
    mission_id: StableId
    criticality: float = Field(ge=0, le=1)
    available_ticks: Signed64Count
    unavailable_ticks: Signed64Count
    weighted_loss: float = Field(ge=0)
    recovery_spells: list[RecoverySpell]


class MissionTotals(StrictFrozenModel):
    available_function_ticks: Signed64Count
    possible_function_ticks: Signed64Count
    weighted_loss: float
    possible_weighted_ticks: float
    completed_recovery_count: Signed64Count
    completed_recovery_sum_ticks: Signed64Count
    mean_completed_recovery_ticks: float | None


class NativeMission(StrictFrozenModel):
    format: Literal["binary-mission-episode-v1"] = "binary-mission-episode-v1"
    status: Literal["measured", "not_modeled"]
    horizon_ticks: Signed64Count
    totals: MissionTotals | None
    missions: list[MissionMeasure] | None
    loss_fraction_exact: str | None

    @model_validator(mode="after")
    def _check_intervals(self) -> Self:
        if self.status == "not_modeled":
            if any(
                value is not None
                for value in (self.missions, self.totals, self.loss_fraction_exact)
            ):
                raise ValueError("An unmodeled episode cannot supply mission measurements")
            return self
        if not self.missions or self.totals is None:
            raise ValueError("Measured episodes require governed missions")
        ids = [m.mission_id for m in self.missions]
        if ids != sorted(set(ids)):
            raise ValueError("Mission measurements require unique ordered identifiers")
        total = possible = Fraction()
        available = completed = duration = 0
        for mission in self.missions:
            last_tick = down = 0
            for index, spell in enumerate(mission.recovery_spells):
                start = 0 if spell.onset_tick is None else spell.onset_tick
                end = self.horizon_ticks if spell.restored_tick is None else spell.restored_tick
                if (
                    not last_tick <= start <= end <= self.horizon_ticks
                    or (spell.onset_tick is None and index != 0)
                    or (spell.restored_tick is None and index + 1 != len(mission.recovery_spells))
                ):
                    raise ValueError("Mission recovery interval exceeds its observed bounds")
                elapsed = end - start
                exact = (
                    elapsed
                    if spell.onset_tick is not None and spell.restored_tick is not None
                    else None
                )
                if (spell.observed_ticks, spell.recovery_ticks) != (elapsed, exact):
                    raise ValueError(
                        "Mission recovery duration differs from its observed endpoints"
                    )
                if exact is not None:
                    completed += 1
                    duration += exact
                last_tick = end
                down += elapsed
            weight = Fraction(str(mission.criticality))
            if (
                down != mission.unavailable_ticks
                or mission.available_ticks + down != self.horizon_ticks
                or mission.weighted_loss != float(weight * down)
            ):
                raise ValueError(
                    "Mission exposure or weighted loss differs from its recovery spells"
                )
            available += mission.available_ticks
            total += weight * down
            possible += weight * self.horizon_ticks
        if self.totals != MissionTotals(
            available_function_ticks=available,
            possible_function_ticks=len(ids) * self.horizon_ticks,
            weighted_loss=float(total),
            possible_weighted_ticks=float(possible),
            completed_recovery_count=completed,
            completed_recovery_sum_ticks=duration,
            mean_completed_recovery_ticks=duration / completed if completed else None,
        ):
            raise ValueError(
                "Mission totals differ from the included missions and observed recoveries"
            )
        if self.loss_fraction_exact != (str(total / possible) if possible else None):
            raise ValueError("Mission loss fraction differs from the governed exposure")
        return self


def native_mission(
    weights: Mapping[str, float] | None,
    snapshots: Sequence[MissionSnapshot],
    horizon: int,
) -> NativeMission:
    if weights is None:
        return NativeMission(
            status="not_modeled",
            horizon_ticks=horizon,
            missions=None,
            totals=None,
            loss_fraction_exact=None,
        )
    availability = function_availability(weights.keys(), snapshots, horizon)
    loss = mission_loss(weights, snapshots, horizon)
    recovery = mission_recovery(weights.keys(), snapshots, horizon)
    av, costs, spells = availability["per_mission"], loss["per_mission"], recovery["per_mission"]
    if not isinstance(av, list) or not isinstance(costs, list) or not isinstance(spells, list):
        raise ValueError("Invalid mission projection")
    missions = []
    for uptime, impact, group in zip(av, costs, spells, strict=True):
        if not uptime["mission_id"] == impact["mission_id"] == group["mission_id"]:
            raise ValueError("Mission projections refer to different functions")
        missions.append(
            MissionMeasure(
                **impact,
                available_ticks=uptime["available_ticks"],
                recovery_spells=[
                    RecoverySpell(
                        onset_tick=s["onset_tick"],
                        restored_tick=s["restored_tick"],
                        observed_ticks=s["observed_ticks"],
                        recovery_ticks=s["recovery_ticks"],
                    )
                    for s in group["spells"]
                ],
            )
        )
    totals = {**availability, **loss, **recovery}
    return NativeMission.model_validate(
        {
            "status": "measured",
            "horizon_ticks": horizon,
            "missions": missions,
            "totals": {key: totals[key] for key in MissionTotals.model_fields},
            "loss_fraction_exact": loss["loss_fraction_exact"],
        }
    )
