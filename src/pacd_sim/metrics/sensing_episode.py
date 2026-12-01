"""Raw-reproducible source-conflict and evidence-age counts for enrolled sensor episodes."""

from fractions import Fraction
from typing import Any, Literal, Self, cast

from pydantic import model_validator

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.metrics.sensing_freshness import sensing_freshness_metrics
from pacd_sim.metrics.source_conflict import source_conflict
from pacd_sim.polymorphism.selection import CONTEXTUAL, SCHEDULED
from pacd_sim.schema import Signed64Count, StrictFrozenModel


class ObservedShare(StrictFrozenModel):
    numerator: Signed64Count
    denominator: Signed64Count
    exact: str | None

    @model_validator(mode="after")
    def _valid_share(self) -> Self:
        expected = str(Fraction(self.numerator, self.denominator)) if self.denominator else None
        if self.numerator > self.denominator or self.exact != expected:
            raise ValueError("Observed share differs from its counted population")
        return self

    @classmethod
    def from_counts(cls, numerator: int, denominator: int) -> Self:
        return cls(
            numerator=numerator,
            denominator=denominator,
            exact=str(Fraction(numerator, denominator)) if denominator else None,
        )


class ConflictCounts(StrictFrozenModel):
    rule: Literal["pacd-passive-source-conflict-v1"]
    source_events: Signed64Count
    insufficient_events: Signed64Count
    delivered_origins: Signed64Count
    normalized_references: Signed64Count
    lost: Signed64Count
    censored: Signed64Count
    not_covered: Signed64Count
    contrary_events: ObservedShare
    contrary_pairs: ObservedShare

    @model_validator(mode="after")
    def _counted_events(self) -> Self:
        if (
            self.contrary_events.denominator + self.insufficient_events != self.source_events
            or self.contrary_events.numerator > self.contrary_pairs.numerator
            or self.contrary_events.denominator > self.contrary_pairs.denominator
            or self.delivered_origins < 2 * self.contrary_events.denominator
            or self.normalized_references < self.delivered_origins
        ):
            raise ValueError("Conflict counts disagree with their event and source populations")
        return self


class StageFreshness(StrictFrozenModel):
    total: Signed64Count
    fresh: Signed64Count
    unknown: Signed64Count
    stale: ObservedShare

    @model_validator(mode="after")
    def _counted_actions(self) -> Self:
        if (
            self.stale.numerator + self.fresh != self.stale.denominator
            or self.unknown + self.stale.denominator != self.total
        ):
            raise ValueError("Freshness partitions must reconcile to observed stage actions")
        return self

    @classmethod
    def from_stage(cls, stage: dict[str, Any]) -> Self:
        return cls(
            total=stage["total_count"],
            fresh=stage["fresh_count"],
            unknown=stage["unknown_count"],
            stale=ObservedShare.from_counts(
                stage["stale_count"], stage["stale_fraction"]["denominator"]
            ),
        )


class ActionFreshness(StrictFrozenModel):
    policy: Literal["evidence_context_v1"]
    max_age_ticks: Signed64Count
    condition: Literal["sensing_contextual_v1", "sensing_scheduled_v1"]
    candidate: StageFreshness
    execution: StageFreshness


class SensingEpisode(StrictFrozenModel):
    format: Literal["diagnostic-sensing-episode-v1"] = "diagnostic-sensing-episode-v1"
    conflict: ConflictCounts | None
    freshness: ActionFreshness | None

    @model_validator(mode="after")
    def _enrolled_measure(self) -> Self:
        if (self.conflict is None) == (self.freshness is None):
            raise ValueError("Sensing evidence requires one enrolled measurement population")
        return self


def sensing_evidence_kind(
    scenario: ScenarioConfig, condition: str
) -> Literal["conflict", "freshness"]:
    if scenario.observation_sources is not None and condition == "static_signal_review_v1":
        return "conflict"
    if condition in (CONTEXTUAL, SCHEDULED) and scenario.sensing_operator is not None:
        return "freshness"
    raise ValueError("Native sensing evidence requires a governed passive or selection episode")


def native_sensing(
    rows: tuple[dict[str, object], ...], scenario: ScenarioConfig, condition: str
) -> SensingEpisode:
    """Project independently replayed raw facts using the same versioned public rules."""
    if sensing_evidence_kind(scenario, condition) == "conflict":
        result = cast(dict[str, Any], source_conflict(rows, scenario))
        counts = result["opportunity_counts"]
        events, pairs = result["contrary_event_fraction"], result["contrary_pair_fraction"]
        return SensingEpisode(
            conflict=ConflictCounts(
                rule=result["format"],
                source_events=result["source_event_count"],
                insufficient_events=result["insufficient_events"],
                delivered_origins=result["distinct_delivered_origins"],
                normalized_references=result["linked_normalized_references"],
                lost=counts["lost"],
                censored=counts["censored"],
                not_covered=counts["not_covered"],
                contrary_events=ObservedShare.from_counts(
                    events["numerator"], events["denominator"]
                ),
                contrary_pairs=ObservedShare.from_counts(pairs["numerator"], pairs["denominator"]),
            ),
            freshness=None,
        )
    view = cast(dict[str, Any], sensing_freshness_metrics(rows, condition))
    return SensingEpisode(
        conflict=None,
        freshness=ActionFreshness(
            policy=view["freshness_policy"],
            max_age_ticks=view["max_age_ticks"],
            condition=view["condition"],
            candidate=StageFreshness.from_stage(view["candidate"]),
            execution=StageFreshness.from_stage(view["execution"]),
        ),
    )
