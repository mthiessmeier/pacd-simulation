"""Development model-error series on a fixed, independently verified state history."""

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from pacd_sim.configuration import MissionModelStudy, ScenarioConfig
from pacd_sim.metrics.mission_impact import MissionSnapshot, mission_loss
from pacd_sim.reproducibility.canonical import canonical_sha256


@dataclass(frozen=True)
class ModelObservation:
    """Read-only membership facts. Every alternative refers to this same observed tick."""

    tick: int
    state_sha256: str
    reference: tuple[str, ...]
    alternatives: tuple[tuple[str, tuple[str, ...]], ...]


def mission_model_sensitivity(
    study: MissionModelStudy,
    scenario: ScenarioConfig,
    source_sha256: str,
    observations: Sequence[ModelObservation],
    horizon: int,
) -> dict[str, object]:
    """Measure the stated alternatives without feeding their observations back to the simulation."""
    study.bind(scenario, source_sha256)
    weights = {m.id: m.criticality for m in scenario.missions}
    truth = [(point.tick, point.reference) for point in observations]
    reference = mission_loss(weights, truth, horizon)
    names = tuple(v.name for v in study.variants)
    if not observations or any(
        tuple(name for name, _ in p.alternatives) != names for p in observations
    ):
        raise ValueError("Each model observation must include every declared alternative in order")
    cases = []
    for index, variant in enumerate(study.variants):
        variant_weights = weights | {w.mission_id: w.weight for w in variant.changed_weights}
        series: list[MissionSnapshot] = [(p.tick, p.alternatives[index][1]) for p in observations]
        loss = mission_loss(variant_weights, series, horizon)
        estimated = loss["loss_fraction_exact"]
        actual = reference["loss_fraction_exact"]
        difference = (
            str(Fraction(estimated) - Fraction(actual))
            if isinstance(estimated, str) and isinstance(actual, str)
            else None
        )
        cases.append(
            {
                "name": variant.name,
                "definition": variant.model_dump(mode="json"),
                "definition_sha256": canonical_sha256(variant),
                "mission_loss": loss,
                "loss_fraction_error_exact": difference,
                "operational_missions_by_observation": [list(missions) for _, missions in series],
            }
        )
    return {
        "format": "pacd-mission-model-error-v1",
        "metric_id": "GEN-004",
        "scope": "evaluator_only_fixed_realized_trajectory",
        "study_sha256": canonical_sha256(study),
        "truth_scenario_sha256": source_sha256,
        "reference_loss": reference,
        "reference_observations": [
            {
                "index": i,
                "tick": point.tick,
                "state_sha256": point.state_sha256,
                "operational_missions": list(point.reference),
            }
            for i, point in enumerate(observations)
        ],
        "variants": cases,
    }
