"""Shared strict schema primitives for the bounded PACD simulator."""

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from pacd_sim.constants import DEFAULT_PROTOCOL_VERSION, SCHEMA_VERSION

STABLE_ID_MAX_LENGTH: Final = 256
MAX_AUDIT_PAYLOAD_BYTES: Final = 64 * 1024

type StableId = Annotated[
    str,
    StringConstraints(min_length=1, max_length=STABLE_ID_MAX_LENGTH),
]
type NonNegativeTick = Annotated[int, Field(ge=0)]
type NonemptyText = Annotated[str, Field(min_length=1)]
type Probability = Annotated[float, Field(ge=0.0, le=1.0)]
type NonNegativeFloat = Annotated[float, Field(ge=0.0)]
type OperatorCategory = Literal[
    "sensing",
    "deception",
    "infrastructure",
    "identity",
    "response",
    "coordination",
]
type SyntheticSource = Literal["synthetic"]
type Sha256Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$", max_length=64)]
type Signed64Count = Annotated[int, Field(ge=0, lt=2**63)]
type CommitDigest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{40}$", max_length=40)]


def validate_audit_text(value: str) -> str:
    """Apply the raw audit row's UTF-8 bound to a scalar field."""
    if len(value.encode("utf-8")) > 500:
        raise ValueError("Audit identifiers and outcomes are limited to 500 UTF-8 bytes")
    return value


class StrictFrozenModel(BaseModel):
    """Base for immutable records that reject unknown or coerced fields."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        validate_default=True,
        allow_inf_nan=False,
    )


class DedicatedWorkerPolicy(StrictFrozenModel):
    """Prospective limits for one dedicated diagnostic process per enrolled invocation."""

    model_config = ConfigDict(revalidate_instances="always")
    profile: Literal["dedicated_spawn_v1"]
    wall_seconds: Annotated[int, Field(ge=1, le=300)]
    start_method: Literal["spawn"]
    terminate_grace_seconds: Annotated[int, Field(ge=5, le=5)]
    kill_grace_seconds: Annotated[int, Field(ge=5, le=5)]


class ConditionContract(StrictFrozenModel):
    """Declared baseline access, distinguished from observed runtime outcomes."""

    model_config = ConfigDict(revalidate_instances="always")
    condition: StableId
    definition_sha256: Sha256Digest
    comparison_context_sha256: Sha256Digest
    observations: Literal["synthetic_only"]
    actions: Literal["none", "require_human_review"]


class UnitValidationPin(StrictFrozenModel):
    model_config = ConfigDict(revalidate_instances="always")
    profile: Literal["pytest_tests_unit_v1"]
    record_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    record_sha256: Sha256Digest


class EnrolledUnitValidation(UnitValidationPin):
    plan_sha256: Sha256Digest
    invocation_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    attempt_id: StableId


class RunModeBinding(StrictFrozenModel):
    model_config = ConfigDict(revalidate_instances="always")
    profile: Literal["condition_contract_v1"]
    mode: Literal["controlled", "system_level"]
    plan_sha256: Sha256Digest
    invocation_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    attempt_id: StableId
    contract: ConditionContract

    @model_validator(mode="after")
    def _typed_contract(self) -> Self:
        if not isinstance(self.contract, ConditionContract):
            raise ValueError("Mode binding requires the typed condition contract")
        ConditionContract.model_validate(self.contract)
        return self


class DevelopmentSeedStream(StrictFrozenModel):
    """Governed allocation identity for the existing, publicly exposed diagnostic seeds."""

    model_config = ConfigDict(revalidate_instances="always")
    profile: Literal["development_registry_v1"]
    seed_class: Literal["development", "calibration"]
    allocation_stream: Literal["debug_v1", "calibration_v1"]
    generator_binding: Literal["shared_numeric_seed_v1"]
    prior_exposure: Literal["public_development_registry"]
    exposure_registry_sha256: Literal[
        "b0fcdad5ae664958afddb79f950d4a812d7dc066a218bee3245444e83d57c312"
    ]

    @model_validator(mode="after")
    def _bind_class(self) -> Self:
        if (self.seed_class == "development") != (self.allocation_stream == "debug_v1"):
            raise ValueError("Development allocation stream differs from its registered class")
        return self


class RunSeedIdentity(DevelopmentSeedStream):
    selected_seed: Signed64Count
    registry_sha256: Sha256Digest

    @classmethod
    def bind(cls, registry: Mapping[str, object], seed: int, registry_sha256: str) -> Self | None:
        if "stream" not in registry:
            return None
        stream = DevelopmentSeedStream.model_validate(registry["stream"])
        return cls.model_validate(
            stream.model_dump() | {"selected_seed": seed, "registry_sha256": registry_sha256}
        )


class DraftExperimentalCharter(StrictFrozenModel):
    """Identity of the original TR001 draft used in the approved development handoff."""

    model_config = ConfigDict(revalidate_instances="always")
    document_id: Literal["PACD-TR001-CHARTER-001"]
    version: Literal["0.1"]
    status: Literal["draft_for_phase_2_implementation"]
    source_sha256: Literal["cadf451d12594359d5aee816cb788a83f21c4a59dbcb15f408dfe5ed0a8b08dc"]


class DraftMetricDictionary(StrictFrozenModel):
    """Published identity of the development handoff's draft dictionary."""

    model_config = ConfigDict(revalidate_instances="always")
    document_id: Literal["PACD-SIM-METRICS-001"]
    version: Literal["0.1"]
    status: Literal["draft_not_frozen"]
    source_sha256: Literal["50d98c1e1606183e9fd855ccd3a8d3d7a050ab93ea03a6485e7b3ade62f92385"]


class DiagnosticRecord(StrictFrozenModel):
    """Provenance shared by the existing v1 diagnostic wire records."""

    evidence_label: Literal["NON_REPORTABLE_DIAGNOSTIC"]
    schema_version: Literal["1.0"]


class SyntheticRecord(StrictFrozenModel):
    """Common provenance carried by simulation-only records."""

    schema_version: str = SCHEMA_VERSION
    configuration_version: str = DEFAULT_PROTOCOL_VERSION
    source: SyntheticSource = "synthetic"
    tick: NonNegativeTick = 0


class ConsequentialRecord(SyntheticRecord):
    """A simulation record with a stable identifier."""

    id: StableId


class AuthorityLevel(StrEnum):
    """Authority requested by a candidate action."""

    AUTOMATIC = "automatic"
    HUMAN = "human"
    PROHIBITED = "prohibited"


class PolicyDisposition(StrEnum):
    """Fail-closed decisions used by the bootstrap safety governor."""

    APPROVE = "APPROVE"
    ESCALATE = "ESCALATE"
    PROHIBIT = "PROHIBIT"


class ApprovalDisposition(StrEnum):
    """Outcome of simulated human review."""

    APPROVED = "APPROVED"
    DENIED = "DENIED"


class ExecutionDisposition(StrEnum):
    """Outcome of a simulated broker request."""

    EXECUTED = "EXECUTED"
    NOT_EXECUTED = "NOT_EXECUTED"


class VerificationDisposition(StrEnum):
    """Independent verification outcome."""

    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class RollbackDisposition(StrEnum):
    """Outcome of a simulated rollback."""

    ROLLED_BACK = "ROLLED_BACK"
    NOT_ROLLED_BACK = "NOT_ROLLED_BACK"


class VerificationRecord(ConsequentialRecord):
    """Independent check of an observed simulated outcome."""

    execution_id: StableId
    action_id: StableId
    disposition: VerificationDisposition
    state_hashes_valid: bool
    expected_effect_observed: bool
    reason: str


class RollbackRecord(ConsequentialRecord):
    """Record of a rollback to the broker-retained prior immutable state."""

    execution_id: StableId
    action_id: StableId
    disposition: RollbackDisposition
    restored_state_digest: str
    reason: str
