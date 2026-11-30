"""Development model-error series on a fixed, independently verified state history."""

from collections.abc import Sequence
from fractions import Fraction

from pacd_sim.configuration import MissionModelStudy, MissionModelVariant, ScenarioConfig
from pacd_sim.environment.availability import evaluate_availability
from pacd_sim.environment.model import EnvironmentState
from pacd_sim.metrics.mission_impact import MissionSnapshot, mission_loss
from pacd_sim.reproducibility.canonical import canonical_sha256


def _project(
    states: Sequence[EnvironmentState],
    reference_weights: dict[str, float],
    horizon: int,
    variant: MissionModelVariant | None,
) -> tuple[dict[str, object], list[MissionSnapshot]]:
    omitted = set(variant.omitted_dependencies) if variant else set()
    weights = reference_weights.copy()
    if variant:
        weights.update({w.mission_id: w.weight for w in variant.changed_weights})
    snapshots: list[MissionSnapshot] = []
    for state in states:
        # Delete only governed edges in an evaluator-side copy. Intrinsic state,
        # external changes, actions and the original graph remain bound to this tick.
        viewed = (
            state.model_copy(
                update={"dependencies": tuple(d for d in state.dependencies if d.id not in omitted)}
            )
            if omitted
            else state
        )
        snapshots.append((state.tick, evaluate_availability(viewed).operational_mission_ids))
    return mission_loss(weights, snapshots, horizon), snapshots


def mission_model_sensitivity(
    study: MissionModelStudy,
    scenario: ScenarioConfig,
    source_sha256: str,
    states: Sequence[EnvironmentState],
    horizon: int,
) -> dict[str, object]:
    """Measure the stated alternatives without feeding their observations back to the simulation."""
    study.bind(scenario, source_sha256)
    weights = {m.id: m.criticality for m in scenario.missions}
    reference, truth = _project(states, weights, horizon, None)
    cases = []
    for variant in study.variants:
        loss, series = _project(states, weights, horizon, variant)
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
                "tick": tick,
                "state_sha256": canonical_sha256(state),
                "operational_missions": list(missions),
            }
            for i, (state, (tick, missions)) in enumerate(zip(states, truth, strict=True))
        ],
        "variants": cases,
    }
