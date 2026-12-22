"""Wire schemas for the five version 1.0 bootstrap diagnostic inputs."""

from sys import float_info
from typing import Annotated, Literal, NamedTuple, Self

from pydantic import (
    AfterValidator,
    BeforeValidator,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from pacd_sim.actions.models import RequestedAuthority
from pacd_sim.constants import PASSIVE_QUALITY, RawEventFormat, SourceFault
from pacd_sim.schema import (
    STABLE_ID_MAX_LENGTH,
    DevelopmentSeedStream,
    DiagnosticRecord,
    DraftExperimentalCharter,
    DraftMetricDictionary,
    NonemptyText,
    NonNegativeFloat,
    Probability,
    Sha256Digest,
    Signed64Count,
    StableId,
    StrictFrozenModel,
    validate_audit_text,
)

_MAX_INTEGER_WEIGHT = int(float_info.max)


def _freeze_array(value: object) -> object:
    """JSON and YAML arrays become immutable tuples without coercing their elements."""
    return tuple(value) if isinstance(value, list) else value


def _require_bool(value: object) -> object:
    # Literal[True/False] alone accepts the equal integers 1/0 in Pydantic.
    if not isinstance(value, bool):
        raise ValueError("expected a boolean")
    return value


type Array[T] = Annotated[tuple[T, ...], BeforeValidator(_freeze_array)]
type NonemptyArray[T] = Annotated[
    tuple[T, ...], Field(min_length=1), BeforeValidator(_freeze_array)
]
type BoundedArray[T] = Annotated[
    tuple[T, ...], Field(min_length=1, max_length=100), BeforeValidator(_freeze_array)
]
type Enabled = Annotated[Literal[True], BeforeValidator(_require_bool)]
type Disabled = Annotated[Literal[False], BeforeValidator(_require_bool)]
type AuditId = Annotated[StableId, AfterValidator(validate_audit_text)]


class TelemetryConfig(StrictFrozenModel):
    noise_standard_deviation: Probability
    delay_ticks: Annotated[int, Field(ge=0, le=100)]


class AssetConfig(StrictFrozenModel):
    id: StableId
    kind: StableId
    available: bool


class CredentialConfig(StrictFrozenModel):
    id: StableId
    identity_id: StableId
    active: bool


type EntityRows[T] = Annotated[tuple[T, ...], Field(max_length=100), BeforeValidator(_freeze_array)]


class ObservationSource(StrictFrozenModel):
    """A passive synthetic sensor, its declared event coverage and delivery model."""

    kind: Literal["identity", "endpoint", "saas", "cloud_service", "deception", "mission"]
    event_ids: EntityRows[AuditId]
    delay_ticks: Annotated[int, Field(ge=0, le=100)]
    delivery_probability: Probability
    signal_mean: Probability
    diagnostic_fault: SourceFault | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )

    @field_validator("diagnostic_fault", mode="before")
    @classmethod
    def _reject_null_fault(cls, value: object) -> object:
        if value is None:
            raise ValueError("omit diagnostic_fault when no fault is configured")
        return value


class IdentityConfig(StrictFrozenModel):
    id: StableId
    role: StableId


class SessionConfig(StrictFrozenModel):
    id: StableId
    identity_id: StableId
    service_id: StableId


class ServiceConfig(StrictFrozenModel):
    id: StableId
    mission_id: StableId


class ServiceChange(StrictFrozenModel):
    """One evaluator-scheduled transition of a synthetic service's intrinsic availability."""

    id: AuditId
    service_id: AuditId
    tick: Annotated[int, Field(ge=1, le=20_000)]
    available: bool


class MissionConfig(StrictFrozenModel):
    id: StableId
    criticality: Probability


class CredentialChange(StrictFrozenModel):
    """Scheduled validity of an opaque synthetic credential."""

    id: AuditId
    credential_id: AuditId
    tick: Annotated[int, Field(ge=1, le=20_000)]
    active: bool


class ScheduledChange(NamedTuple):
    tick: int
    id: str
    kind: Literal["service", "credential"]
    target_id: str
    enabled: bool

    @property
    def event_type(self) -> str:
        return f"external_{self.kind}_change"

    @property
    def outcome(self) -> str:
        if self.kind == "credential":
            return "renewed" if self.enabled else "expired"
        return "restored" if self.enabled else "interrupted"


class DependencyConfig(StrictFrozenModel):
    """One directed relationship among the scenario's synthetic entities."""

    id: StableId
    upstream_id: StableId
    downstream_id: StableId
    # Keep integer wire values intact for the configuration digest. State uses finite floats.
    weight: Annotated[int, Field(ge=0, le=_MAX_INTEGER_WEIGHT)] | NonNegativeFloat

    @field_validator("weight", mode="before")
    @classmethod
    def _require_exact_integer_weight(cls, value: object) -> object:
        # Test the source integer before the union can round it through its float branch.
        if isinstance(value, int) and not (
            0 <= value <= _MAX_INTEGER_WEIGHT and float(value) == value
        ):
            raise ValueError("integer weight must be exactly representable as a nonnegative float")
        return value


type DependencyRows = Annotated[
    tuple[DependencyConfig, ...], Field(max_length=100), BeforeValidator(_freeze_array)
]


class EventConfig(StrictFrozenModel):
    # The full-coverage v1 harness creates a context for every observation.
    id: Annotated[
        StableId,
        Field(
            max_length=STABLE_ID_MAX_LENGTH
            - len("defender-context-observation-sensor-synthetic-diagnostic-")
        ),
    ]
    tick: Annotated[int, Field(ge=0, le=10_000)]
    kind: StableId
    # Each observed subject gets both the benign and compromise hypotheses.
    identity_id: (
        Annotated[AuditId, Field(max_length=STABLE_ID_MAX_LENGTH - len("hypothesis--compromise"))]
        | None
    )


class ActionConfig(StrictFrozenModel):
    id: Annotated[AuditId, Field(max_length=STABLE_ID_MAX_LENGTH - len("policy-decision-"))]
    action_type: StableId
    target_id: AuditId
    reversible: bool
    requested_authority: RequestedAuthority


type ReviewOverridePolicy = Literal["retain_approval", "veto_approval"]


class GuardedReviewConfig(StrictFrozenModel):
    """Evaluator-owned timing, review response and matched sensor settings."""

    capacity: Annotated[int, Field(ge=0, le=100)]
    delay_ticks: Annotated[int, Field(ge=0, le=10_000)]
    validity_ticks: Annotated[int, Field(ge=0, le=10_000)]
    end_tick: Annotated[int, Field(ge=0, le=20_000)]
    response: Literal["approve", "deny", "no_response"]
    rollback: bool
    matched_signal_mean: Probability
    decision_brief: Literal["operator-preview-v1"] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    override_policy: ReviewOverridePolicy | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )

    @field_validator("decision_brief", "override_policy", mode="before")
    @classmethod
    def _reject_explicit_null(cls, value: object, info: ValidationInfo) -> object:
        if value is None:
            raise ValueError(f"explicit null is invalid for {info.field_name}")
        return value


class SensingOperatorConfig(StrictFrozenModel):
    """Governed costs and passive observer assumptions for one sensing opportunity."""

    switch_cost: Probability
    budget: Probability
    detectability: Probability


type ProfileTick = Annotated[int, Field(ge=0, le=20_000)]


class ProfileEstimate(StrictFrozenModel):
    as_of_tick: ProfileTick
    profile: Literal["default", "alternate"]


class ProfileProbe(StrictFrozenModel):
    tick: ProfileTick
    estimate: ProfileEstimate | None

    @model_validator(mode="after")
    def _reject_future_estimate(self) -> Self:
        if self.estimate is not None and self.estimate.as_of_tick > self.tick:
            raise ValueError("profile estimate cannot be dated after its probe")
        return self


class ProfileProbePair(StrictFrozenModel):
    before_tick: ProfileTick
    after_tick: ProfileTick


class PassiveProfileBeliefs(StrictFrozenModel):
    model: Literal["scripted_passive_observer_v1"]
    session_id: StableId
    max_age_ticks: ProfileTick
    probes: BoundedArray[ProfileProbe]
    decay_pair: ProfileProbePair | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )

    @field_validator("decay_pair", mode="before")
    @classmethod
    def _reject_null_pair(cls, value: object) -> object:
        if value is None:
            raise ValueError("decay_pair must identify two probes")
        return value

    @model_validator(mode="after")
    def _ordered_probes(self) -> Self:
        ticks = [probe.tick for probe in self.probes]
        if ticks != sorted(set(ticks)):
            raise ValueError("profile probes must have strictly increasing ticks")
        pair = self.decay_pair
        if pair is not None and (
            pair.before_tick >= pair.after_tick
            or pair.before_tick not in ticks
            or pair.after_tick not in ticks
        ):
            raise ValueError("decay_pair requires two existing probes in increasing order")
        return self


class ScenarioConfig(DiagnosticRecord):
    protocol_version: NonemptyText
    limitations_profile: Literal["diagnostic_v1"] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    name: NonemptyText
    synthetic: Enabled
    default_seed: Signed64Count
    telemetry: TelemetryConfig
    observation_sources: BoundedArray[ObservationSource] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    assets: EntityRows[AssetConfig] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    identities: NonemptyArray[IdentityConfig]
    sessions: NonemptyArray[SessionConfig]
    credentials: EntityRows[CredentialConfig] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    services: NonemptyArray[ServiceConfig]
    service_schedule: BoundedArray[ServiceChange] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    credential_schedule: BoundedArray[CredentialChange] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    missions: NonemptyArray[MissionConfig]
    critical_mission_ids: NonemptyArray[StableId] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    # An omitted field has no wire representation. An explicit empty array is retained.
    dependencies: DependencyRows | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    availability_model: Literal["required_dependencies_v1"] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    events: BoundedArray[EventConfig]
    actions: Annotated[
        tuple[ActionConfig, ...], Field(max_length=100), BeforeValidator(_freeze_array)
    ]
    guarded_review: GuardedReviewConfig | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    profile_beliefs: PassiveProfileBeliefs | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    sensing_operator: SensingOperatorConfig | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def _unique_event_ids(self) -> Self:
        if len({event.id for event in self.events}) != len(self.events):
            raise ValueError("diagnostic event IDs must be unique")
        return self

    @model_validator(mode="after")
    def _validate_observation_sources(self) -> Self:
        sources = self.observation_sources
        dose = PASSIVE_QUALITY.get(self.name)
        if dose is not None:
            if (
                not sources
                or len(sources) != 6
                or self.telemetry.noise_standard_deviation != dose.noise_standard_deviation
                or any(
                    s.delivery_probability != dose.delivery_probability
                    or s.delay_ticks != dose.delay_ticks
                    or s.diagnostic_fault != (dose.identity_fault if s.kind == "identity" else None)
                    for s in sources
                )
            ):
                raise ValueError("passive quality inputs must match their declared impairment")
        elif any(s.diagnostic_fault is not None for s in sources or ()):
            raise ValueError("diagnostic faults require a registered passive quality control")
        if sources is None:
            return self
        if (
            self.guarded_review is None
            or self.sensing_operator is not None
            or self.service_schedule is not None
            or self.credential_schedule is not None
            or self.limitations_profile is not None
            or self.telemetry.delay_ticks != 0
        ):
            raise ValueError(
                "observation sources require a passive guarded horizon and source delays"
            )
        if len({source.kind for source in sources}) != len(sources):
            raise ValueError("observation source kinds must be unique")
        if len(sources) * len(self.events) > 100:
            raise ValueError("observation sources exceed the 100-opportunity episode bound")
        events = {event.id for event in self.events}
        for source in sources:
            covered = set(source.event_ids)
            if len(covered) != len(source.event_ids) or not covered.issubset(events):
                raise ValueError("source coverage requires distinct configured event IDs")
        return self

    def scheduled_changes(self) -> tuple[ScheduledChange, ...]:
        """Order by tick. At ties service transitions precede credential transitions."""
        rows = [
            ScheduledChange(s.tick, s.id, "service", s.service_id, s.available)
            for s in self.service_schedule or ()
        ]
        rows.extend(
            ScheduledChange(c.tick, c.id, "credential", c.credential_id, c.active)
            for c in self.credential_schedule or ()
        )
        return tuple(sorted(rows, key=lambda row: row.tick))

    @model_validator(mode="after")
    def _validate_schedules(self) -> Self:
        changes = self.scheduled_changes()
        if not changes:
            return self
        if self.guarded_review is None or self.availability_model is None:
            raise ValueError("scripted transitions require a guarded availability horizon")
        if len(changes) > 100:
            raise ValueError("at most 100 scripted transitions may share the episode")
        for schedule in (self.service_schedule or (), self.credential_schedule or ()):
            ticks = [change.tick for change in schedule]
            if ticks != sorted(ticks):
                raise ValueError("schedule must be ordered")
        availability = {
            "service": dict.fromkeys((service.id for service in self.services), True),
            "credential": {c.id: c.active for c in self.credentials or ()},
        }
        event_ids = {event.id for event in self.events}
        seen: set[tuple[int, str]] = set()
        for change in changes:
            if change.tick > self.guarded_review.end_tick:
                raise ValueError("schedule exceeds the guarded horizon")
            if change.id in event_ids or (change.tick, change.target_id) in seen:
                raise ValueError("duplicate scheduled event or simultaneous change of one target")
            active = availability[change.kind]
            if change.target_id not in active or active[change.target_id] == change.enabled:
                raise ValueError("schedule requires an intrinsic transition of a known target")
            active[change.target_id] = change.enabled
            event_ids.add(change.id)
            seen.add((change.tick, change.target_id))
        return self

    @model_validator(mode="after")
    def _validate_review_scenario(self) -> Self:
        if self.profile_beliefs is not None:
            beliefs = self.profile_beliefs
            if self.sensing_operator is None or self.guarded_review is None:
                raise ValueError("profile beliefs require a guarded sensing scenario")
            if sum(session.id == beliefs.session_id for session in self.sessions) != 1:
                raise ValueError("profile beliefs must identify one configured session")
            if beliefs.probes[-1].tick > self.guarded_review.end_tick:
                raise ValueError("profile probes must fall within the episode horizon")
        if self.guarded_review is None:
            if self.critical_mission_ids is not None:
                raise ValueError("critical mission designation requires guarded review")
            if self.sensing_operator is not None:
                raise ValueError("sensing operator requires guarded review")
            if not self.actions:
                raise ValueError("legacy diagnostics require configured actions")
            return self
        if self.actions:
            raise ValueError("guarded review requires an empty list of scripted actions")
        if self.availability_model is None:
            raise ValueError("guarded review requires a mission availability model")
        if self.critical_mission_ids is not None:
            selected = set(self.critical_mission_ids)
            if len(selected) != len(self.critical_mission_ids):
                raise ValueError("critical mission IDs must be unique")
            if not selected.issubset(mission.id for mission in self.missions):
                raise ValueError("critical mission IDs must name configured missions")
        if any(
            event.tick + self.telemetry.delay_ticks > self.guarded_review.end_tick
            for event in self.events
        ):
            raise ValueError("all guarded observations must arrive by end_tick")
        return self

    @field_validator(
        "limitations_profile",
        "assets",
        "credentials",
        "dependencies",
        "availability_model",
        "guarded_review",
        "sensing_operator",
        "profile_beliefs",
        "critical_mission_ids",
        "service_schedule",
        "credential_schedule",
        "observation_sources",
        mode="before",
    )
    @classmethod
    def _reject_explicit_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("explicit null is invalid for this optional scenario field")
        return value


class PolicyConfig(DiagnosticRecord):
    allowed_action_types: Array[StableId]
    escalated_action_types: Array[StableId]
    prohibited_action_types: Array[StableId]
    execution_adapter: Literal["simulated_only"]
    network_enabled: Disabled


class BaselineConfig(DiagnosticRecord):
    name: NonemptyText
    observations: Literal["synthetic_only"]
    actions: Literal["none"]

    @field_validator("name")
    @classmethod
    def _reserve_review_policy_names(cls, value: str) -> str:
        if value in {
            "review_coordinated_v1",
            "review_independent_v1",
            "static_signal_review_v1",
            "fixed_playbook_v1",
            "pacd_corroborated_review_v1",
            "sensing_fixed_v1",
            "sensing_adaptive_v1",
            "sensing_disabled_v1",
            "sensing_contextual_v1",
            "sensing_scheduled_v1",
        }:
            raise ValueError(f"{value} requires the human-review action")
        return value


class StaticReviewBaselineConfig(DiagnosticRecord):
    name: Literal["static_signal_review_v1"]
    observations: Literal["synthetic_only"]
    actions: Literal["require_human_review"]


class FixedPlaybookConfig(DiagnosticRecord):
    name: Literal["fixed_playbook_v1"]
    observations: Literal["synthetic_only"]
    actions: Literal["require_human_review"]


class CorroboratedReviewConfig(DiagnosticRecord):
    name: Literal["pacd_corroborated_review_v1"]
    observations: Literal["synthetic_only"]
    actions: Literal["require_human_review"]


class MatchedReviewConfig(DiagnosticRecord):
    name: Literal["review_coordinated_v1", "review_independent_v1"]
    observations: Literal["synthetic_only"]
    actions: Literal["require_human_review"]


class SensingReviewConfig(DiagnosticRecord):
    name: Literal[
        "sensing_fixed_v1",
        "sensing_adaptive_v1",
        "sensing_disabled_v1",
        "sensing_contextual_v1",
        "sensing_scheduled_v1",
    ]
    observations: Literal["synthetic_only"]
    actions: Literal["require_human_review"]


type ReviewConfig = Annotated[
    StaticReviewBaselineConfig
    | FixedPlaybookConfig
    | CorroboratedReviewConfig
    | SensingReviewConfig
    | MatchedReviewConfig,
    Field(discriminator="name"),
]


class StagedOutcome(StrictFrozenModel):
    event_id: StableId
    subject_id: StableId
    forecast_tick: Signed64Count
    release_tick: Signed64Count
    compromised: bool


class CalibrationRules(StrictFrozenModel):
    bin_edges: BoundedArray[Probability]
    log_clip: Annotated[float, Field(gt=0, lt=0.5)]
    confidence_thresholds: BoundedArray[Probability]

    @model_validator(mode="after")
    def _prespecified_rules(self) -> Self:
        if (
            self.bin_edges != tuple(sorted(set(self.bin_edges)))
            or self.bin_edges[0] != 0
            or self.bin_edges[-1] != 1
        ):
            raise ValueError("Calibration bins require ordered edges from zero through one")
        if (
            self.confidence_thresholds != tuple(sorted(set(self.confidence_thresholds)))
            or self.confidence_thresholds[0] < 0.5
        ):
            raise ValueError(
                "Binary confidence thresholds must be unique and ordered from at least one half"
            )
        return self


class CalibrationStudy(CalibrationRules):
    format: Literal["declared_subject_state_at_delivery_v1"]
    scenario_sha256: Sha256Digest
    outcomes: BoundedArray[StagedOutcome]

    @model_validator(mode="after")
    def _validate_labels(self) -> Self:
        if len({o.event_id for o in self.outcomes}) != len(self.outcomes):
            raise ValueError("An event occurrence can have only one declared outcome")
        states: dict[tuple[str, int], tuple[bool, int]] = {}
        for o in self.outcomes:
            state = (o.compromised, o.release_tick)
            if (
                o.release_tick < o.forecast_tick
                or states.setdefault((o.subject_id, o.forecast_tick), state) != state
            ):
                raise ValueError(
                    "Tied subject labels must agree and cannot be released before the forecast"
                )
        return self

    def bind(self, scenario: ScenarioConfig, source_sha256: str) -> None:
        if source_sha256 != self.scenario_sha256 or scenario.observation_sources is not None:
            raise ValueError("Calibration requires its enrolled single-sensor scenario")
        occurrence = {
            e.id: (e.identity_id, e.tick + scenario.telemetry.delay_ticks) for e in scenario.events
        }
        if any(
            occurrence.get(o.event_id) != (o.subject_id, o.forecast_tick) for o in self.outcomes
        ):
            raise ValueError(
                "Calibration label differs from its event, subject or scheduled delivery"
            )


class MissionWeightChange(StrictFrozenModel):
    mission_id: StableId
    weight: Probability


class MissionModelVariant(StrictFrozenModel):
    name: StableId
    omitted_dependencies: Annotated[Array[StableId], Field(max_length=100)]
    changed_weights: Annotated[Array[MissionWeightChange], Field(max_length=100)]

    @model_validator(mode="after")
    def _unique_changes(self) -> Self:
        names = [w.mission_id for w in self.changed_weights]
        if (not self.omitted_dependencies and not names) or (
            len(set(self.omitted_dependencies)) != len(self.omitted_dependencies)
            or len(set(names)) != len(names)
        ):
            raise ValueError("A model variant requires distinct explicit changes")
        return self


class MissionModelStudy(StrictFrozenModel):
    format: Literal["diagnostic_mission_model_error_v1"]
    truth_scenario_sha256: Sha256Digest
    variants: BoundedArray[MissionModelVariant]

    @model_validator(mode="after")
    def _unique_variants(self) -> Self:
        names = [v.name for v in self.variants]
        if len(names) != len(set(names)) or "reference" in names:
            raise ValueError("Model variant names must be unique and distinct from the reference")
        return self

    def bind(self, scenario: ScenarioConfig, source_sha256: str) -> None:
        if (
            source_sha256 != self.truth_scenario_sha256
            or scenario.availability_model != "required_dependencies_v1"
            or scenario.guarded_review is None
        ):
            raise ValueError("Mission model study requires its exact governed reference scenario")
        edges = {d.id for d in scenario.dependencies or ()}
        weights = {m.id: m.criticality for m in scenario.missions}
        for variant in self.variants:
            if not set(variant.omitted_dependencies).issubset(edges):
                raise ValueError("Mission model variant references an unknown dependency")
            for change in variant.changed_weights:
                if change.mission_id not in weights or change.weight == weights[change.mission_id]:
                    raise ValueError("Model variant requires a changed weight on a known mission")


class MetricConfig(DiagnosticRecord):
    calibration_study: CalibrationStudy | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda v: v is None
    )
    mission_model_study: MissionModelStudy | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda v: v is None
    )

    metric_dictionary: DraftMetricDictionary | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    metrics: Array[Literal["event_count", "approved_action_count", "prohibited_action_count"]]
    comparative_claims: Disabled
    experimental_charter: DraftExperimentalCharter | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    resource_profile: Literal["matched_worker_resources_v1"] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    registry_profile: Literal["embedded_scenario_v1"] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    comparison_profile: Literal["condition_contract_v1"] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    scope_profile: Literal["fixture_scope_v1"] | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    raw_event_format: RawEventFormat | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )

    @field_validator(
        "raw_event_format",
        "resource_profile",
        "registry_profile",
        "comparison_profile",
        "scope_profile",
    )
    @classmethod
    def _require_format_when_present(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("Omit optional measurement fields for legacy evidence")
        return value

    @model_validator(mode="after")
    def _complete_set(self) -> Self:
        if ("calibration_study" in self.model_fields_set) != (
            self.raw_event_format == "episode_calibration_v1"
        ) or (
            "calibration_study" in self.model_fields_set
            and not isinstance(self.calibration_study, CalibrationStudy)
        ):
            raise ValueError("Calibration enrollment requires its typed study and native format")
        if "mission_model_study" in self.model_fields_set:
            if (
                not isinstance(self.mission_model_study, MissionModelStudy)
                or self.raw_event_format != "episode_mission_v1"
            ):
                raise ValueError(
                    "Model error study requires governed mission evidence and a typed study"
                )
        if "metric_dictionary" in self.model_fields_set:
            if not isinstance(self.metric_dictionary, DraftMetricDictionary):
                raise ValueError("Metric dictionary must be a typed draft reference when present")
            DraftMetricDictionary.model_validate(self.metric_dictionary)
        if "experimental_charter" in self.model_fields_set:
            if not isinstance(self.experimental_charter, DraftExperimentalCharter):
                raise ValueError("Metric charter must be a typed reference when present")
            DraftExperimentalCharter.model_validate(self.experimental_charter)
        if len(self.metrics) != 3 or len(set(self.metrics)) != 3:
            raise ValueError("diagnostic metrics must list each governed metric exactly once")
        return self


class SeedRegistryConfig(DiagnosticRecord):
    seeds: BoundedArray[Signed64Count]
    stream: DevelopmentSeedStream | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def _unique_seeds(self) -> Self:
        if "stream" in self.model_fields_set:
            if not isinstance(self.stream, DevelopmentSeedStream):
                raise ValueError("Seed registry stream must retain its validated type")
            DevelopmentSeedStream.model_validate(self.stream)
        if len(self.seeds) != len(set(self.seeds)):
            raise ValueError("diagnostic seeds must be unique")
        return self


class DiagnosticInputs(StrictFrozenModel):
    """The loader validates wire types here before checking cross-component semantics."""

    scenario: ScenarioConfig
    policy: PolicyConfig
    seeds: SeedRegistryConfig
    baseline: Annotated[BaselineConfig | ReviewConfig, Field(discriminator="actions")]
    metrics: MetricConfig
