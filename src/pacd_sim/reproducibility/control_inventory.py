"""Evaluator-only declaration of original benign case ordinals for native raw regeneration."""

from typing import Annotated, Self

from pydantic import Field, model_validator

from pacd_sim.configuration import Array, ScenarioConfig
from pacd_sim.schema import Sha256Digest, Signed64Count, StableId, StrictFrozenModel


class DeclaredControl(StrictFrozenModel):
    id: StableId
    tick: Signed64Count
    identity_id: StableId | None


class ControlInventory(StrictFrozenModel):
    scenario: StableId
    scenario_sha256: Sha256Digest
    passive_sources: bool
    cases: Annotated[Array[DeclaredControl], Field(max_length=100)]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Declared benign controls require distinct event identifiers")
        return self

    @classmethod
    def from_scenario(cls, scenario: ScenarioConfig, digest: str) -> Self:
        return cls(
            scenario=scenario.name,
            scenario_sha256=digest,
            passive_sources=scenario.observation_sources is not None,
            cases=tuple(
                DeclaredControl(id=e.id, tick=e.tick, identity_id=e.identity_id)
                for e in scenario.events
                if e.kind == "benign_administrative"
            ),
        )
