"""Applicability of governed synthetic models in one observed episode."""

from collections.abc import Mapping
from typing import Literal, Self

from pydantic import ConfigDict

from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import Sha256Digest, Signed64Count, StableId, StrictFrozenModel


class FixtureScope(StrictFrozenModel):
    model_config = ConfigDict(revalidate_instances="always")
    profile: Literal["fixture_scope_v1"]
    run_id: StableId
    config_sha256: Sha256Digest
    raw_semantic_sha256: Sha256Digest
    scenario: StableId
    scenario_sha256: Sha256Digest
    condition: StableId
    condition_sha256: Sha256Digest
    terminal_tick: Signed64Count
    observed_readings: Signed64Count
    verification: Literal["local_cooperative_content_and_execution_binding"]
    observation_basis: Literal[
        "scripted_synthetic_readings", "bounded_synthetic_source_opportunities"
    ]
    mission_model: Literal[
        "required_dependency_binary_availability", "no_mission_availability_series"
    ]
    review_model: Literal["simulated_guarded_review", "no_simulated_guarded_review"]
    sensing_profile_model: bool
    passive_profile_belief_model: bool
    empirical_calibration: Literal["unavailable"]
    beyond_episode_horizon: Literal["unobserved"]

    @classmethod
    def from_episode(
        cls, run_id: str, config: Mapping[str, object], raw_hash: str, tick: int, readings: int
    ) -> Self:
        scenario = config["scenario"]
        baseline = config["baseline_definition"]
        if not isinstance(scenario, Mapping) or not isinstance(baseline, Mapping):
            raise ValueError("Fixture scope requires governed scenario and condition definitions")
        availability = scenario.get("availability_model")
        if (
            availability not in (None, "required_dependencies_v1")
            or scenario.get("synthetic") is not True
        ):
            raise ValueError("Unrecognized fixture model")
        return cls.model_validate(
            {
                "profile": "fixture_scope_v1",
                "run_id": run_id,
                "config_sha256": canonical_sha256(config),
                "raw_semantic_sha256": raw_hash,
                "scenario": scenario["name"],
                "scenario_sha256": canonical_sha256(scenario),
                "condition": baseline["name"],
                "condition_sha256": canonical_sha256(baseline),
                "terminal_tick": tick,
                "observed_readings": readings,
                "verification": "local_cooperative_content_and_execution_binding",
                "observation_basis": "bounded_synthetic_source_opportunities"
                if "observation_sources" in scenario
                else "scripted_synthetic_readings",
                "mission_model": "required_dependency_binary_availability"
                if availability
                else "no_mission_availability_series",
                "review_model": "simulated_guarded_review"
                if "guarded_review" in scenario
                else "no_simulated_guarded_review",
                "sensing_profile_model": "sensing_operator" in scenario,
                "passive_profile_belief_model": "profile_beliefs" in scenario,
                "empirical_calibration": "unavailable",
                "beyond_episode_horizon": "unobserved",
            }
        )
