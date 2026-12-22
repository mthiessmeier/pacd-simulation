"""Signed component errors on a verified, fixed-trajectory mission-model study."""

from collections.abc import Mapping
from fractions import Fraction
from typing import Literal

from pacd_sim.configuration import MissionModelStudy, MissionModelVariant
from pacd_sim.metrics.mission_impact import MissionSnapshot, mission_loss
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import (
    NonNegativeFloat,
    Probability,
    Sha256Digest,
    Signed64Count,
    StableId,
    StrictFrozenModel,
)


class _Component(StrictFrozenModel):
    mission_id: StableId
    criticality: Probability
    unavailable_ticks: Signed64Count
    weighted_loss: NonNegativeFloat

    @property
    def exact(self) -> Fraction:
        return Fraction(str(self.criticality)) * self.unavailable_ticks


class _Loss(StrictFrozenModel):
    format: Literal["pacd-mission-loss-v1"]
    metric_id: Literal["MIS-002"]
    horizon_ticks: Signed64Count
    per_mission: list[_Component]
    weighted_loss: NonNegativeFloat
    possible_weighted_ticks: NonNegativeFloat
    loss_fraction: Probability | None
    loss_fraction_exact: str | None

    @property
    def exposure(self) -> Fraction:
        weights = (Fraction(str(m.criticality)) for m in self.per_mission)
        return self.horizon_ticks * sum(weights, Fraction())

    def check(self, weights: dict[str, float], points: list[MissionSnapshot], horizon: int) -> None:
        if not weights or mission_loss(weights, points, horizon) != self.model_dump():
            raise ValueError("Mission losses must match the declared weights and observations")


class _Point(StrictFrozenModel):
    index: Signed64Count
    tick: Signed64Count
    state_sha256: Sha256Digest
    operational_missions: list[StableId]


class _Variant(StrictFrozenModel):
    name: StableId
    definition: MissionModelVariant
    definition_sha256: Sha256Digest
    mission_loss: _Loss
    loss_fraction_error_exact: str | None
    operational_missions_by_observation: list[list[StableId]]


class _Source(StrictFrozenModel):
    format: Literal["pacd-mission-model-error-v1"]
    metric_id: Literal["GEN-004"]
    scope: Literal["evaluator_only_fixed_realized_trajectory"]
    study_sha256: Sha256Digest
    truth_scenario_sha256: Sha256Digest
    reference_loss: _Loss
    reference_observations: list[_Point]
    variants: list[_Variant]


def _cancellation(errors: list[Fraction]) -> str:
    if min(errors) < 0 < max(errors):
        return "partial" if sum(errors) else "complete"
    return "none"


def _compare(reference: _Loss, case: _Variant) -> dict[str, object]:
    variant = case.mission_loss
    possible, alternate = reference.exposure, variant.exposure
    weighted, shares, rows = [], [], []
    for base, other in zip(reference.per_mission, variant.per_mission, strict=True):
        weighted.append(other.exact - base.exact)
        if possible and alternate:
            shares.append(other.exact / alternate - base.exact / possible)
        rows.append(
            {
                "mission_id": base.mission_id,
                "unavailable_ticks_error": other.unavailable_ticks - base.unavailable_ticks,
                "weighted_loss_error_exact": str(weighted[-1]),
                "loss_fraction_contribution_error_exact": str(shares[-1]) if shares else None,
            }
        )
    net = str(sum(shares)) if shares else None
    if case.loss_fraction_error_exact != net:
        raise ValueError("Component contributions do not reconcile to the signed fraction error")
    return {
        "name": case.name,
        "definition_sha256": case.definition_sha256,
        "variant_possible_weighted_ticks_exact": str(alternate),
        "variant_loss_fraction_exact": variant.loss_fraction_exact,
        "per_mission": rows,
        "weighted_loss_error_exact": str(sum(weighted)),
        "weighted_loss_cancellation": _cancellation(weighted),
        "loss_fraction_error_exact": net,
        "loss_fraction_cancellation": _cancellation(shares) if shares else None,
    }


def mission_discrepancies(sensitivity: Mapping[str, object]) -> dict[str, object]:
    """Reconcile the verified study's component losses without access to the simulator."""
    source = _Source.model_validate(sensitivity)
    study = MissionModelStudy(
        format="diagnostic_mission_model_error_v1",
        truth_scenario_sha256=source.truth_scenario_sha256,
        variants=tuple(case.definition for case in source.variants),
    )
    if canonical_sha256(study) != source.study_sha256:
        raise ValueError("Mission model definitions differ from the verified study")
    reference = source.reference_loss
    weights = {m.mission_id: m.criticality for m in reference.per_mission}
    horizon = reference.horizon_ticks
    points = source.reference_observations
    if any(p.index != i for i, p in enumerate(points)):
        raise ValueError("Reference observations must retain their original order")
    truth = [(p.tick, tuple(p.operational_missions)) for p in points]
    reference.check(weights, truth, horizon)
    variants = []
    for case in source.variants:
        definition = case.definition
        if case.name != definition.name or canonical_sha256(definition) != case.definition_sha256:
            raise ValueError("Mission alternative differs from its declared identity")
        changes = {w.mission_id: w.weight for w in definition.changed_weights}
        if any(name not in weights or value == weights[name] for name, value in changes.items()):
            raise ValueError("Mission alternative requires a changed weight on a known mission")
        observations = zip(points, case.operational_missions_by_observation, strict=True)
        snapshots = [(p.tick, tuple(members)) for p, members in observations]
        if not definition.omitted_dependencies and snapshots != truth:
            raise ValueError("A weight-only alternative cannot change mission membership")
        case.mission_loss.check(weights | changes, snapshots, horizon)
        variants.append(_compare(reference, case))
    return {
        "format": "pacd-mission-discrepancies-v1",
        "scope": source.scope,
        "source_sha256": canonical_sha256(sensitivity),
        "study_sha256": source.study_sha256,
        "truth_scenario_sha256": source.truth_scenario_sha256,
        "direction": "variant_minus_reference",
        "clock_unit": "simulation_ticks",
        "weighted_loss_unit": "criticality_weighted_mission_ticks",
        "horizon_ticks": horizon,
        "reference_possible_weighted_ticks_exact": str(reference.exposure),
        "reference_loss_fraction_exact": reference.loss_fraction_exact,
        "variants": variants,
    }
