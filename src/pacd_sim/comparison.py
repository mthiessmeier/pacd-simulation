"""Evaluator-owned, ordered development comparison plans."""

from collections.abc import Mapping
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from pacd_sim.configuration import BoundedArray
from pacd_sim.constants import MATCHED_REVIEW_FILES, MATCHED_REVIEW_NAMES, diagnostic_pair_supported
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.metric_definition import enrollment_definition
from pacd_sim.schema import (
    ConditionContract,
    DedicatedWorkerPolicy,
    EnrolledUnitValidation,
    RunModeBinding,
    Sha256Digest,
    Signed64Count,
    StrictFrozenModel,
    UnitValidationPin,
)

type PlanId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]


class RegisteredAttempt(StrictFrozenModel):
    attempt_id: PlanId
    invocation_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    seed: Signed64Count


class ComparisonInputs(StrictFrozenModel):
    scenario: PlanId
    condition: PlanId
    code_commit: Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
    config_sha256: Sha256Digest
    seed_registry_sha256: Sha256Digest
    events_sha256: Sha256Digest
    metric_dictionary_sha256: Sha256Digest | None = Field(
        default=None, validate_default=False, exclude_if=lambda value: value is None
    )
    condition_contract: ConditionContract | None = Field(
        default=None, validate_default=False, exclude_if=lambda value: value is None
    )

    @field_validator("metric_dictionary_sha256", "condition_contract", mode="before")
    @classmethod
    def _require_declared_digest(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit optional declarations for an unversioned input")
        return value

    @classmethod
    def from_inputs(
        cls, config: Mapping[str, object], seed_registry: object, code_commit: str
    ) -> Self:
        """Identify actual governed input content, including the ordered exogenous script."""
        scenario = config["scenario"]
        baseline = config["baseline_definition"]
        metric_input = config.get("metric_definition")
        if not isinstance(scenario, Mapping) or not isinstance(baseline, Mapping):
            raise ValueError("Missing governed scenario or condition")
        fields: dict[str, object] = {
            "scenario": scenario["name"],
            "condition": baseline["name"],
            "code_commit": code_commit,
            "config_sha256": canonical_sha256(config),
            "seed_registry_sha256": canonical_sha256(seed_registry),
            "events_sha256": canonical_sha256(scenario["events"]),
        }
        if isinstance(metric_input, Mapping):
            fields.update(enrollment_definition(metric_input))
            if "comparison_profile" in metric_input:
                fields["condition_contract"] = condition_contract(config)
        return cls.model_validate(fields)


def condition_contract(config: Mapping[str, object]) -> ConditionContract:
    """Identify the selected condition and independently pin all other governed inputs."""
    baseline = config["baseline_definition"]
    if not isinstance(baseline, Mapping):
        raise ValueError("Comparison mode requires a governed condition")
    return ConditionContract.model_validate(
        {
            "condition": baseline["name"],
            "definition_sha256": canonical_sha256(baseline),
            "comparison_context_sha256": canonical_sha256(
                {k: v for k, v in config.items() if k != "baseline_definition"}
            ),
            "observations": baseline["observations"],
            "actions": baseline["actions"],
        }
    )


def coordinated_config_sha256(config: Mapping[str, object]) -> str:
    """Retain every governed input while naming the coordinated member of this treatment pair."""
    baseline = config["baseline_definition"]
    if not isinstance(baseline, Mapping) or baseline.get("name") not in MATCHED_REVIEW_NAMES:
        raise ValueError("Expected a matched review condition")
    return canonical_sha256(
        {**config, "baseline_definition": {**baseline, "name": MATCHED_REVIEW_NAMES[0]}}
    )


class CoordinationPairBinding(StrictFrozenModel):
    pair_id: PlanId
    coordinated_config_sha256: Sha256Digest


class PlannedAttempt(RegisteredAttempt):
    cell_id: PlanId
    comparison_mode: Literal["controlled", "system_level"]
    expected: ComparisonInputs
    retry_of: PlanId | None = Field(
        default=None, validate_default=False, exclude_if=lambda value: value is None
    )
    coordination_pair: CoordinationPairBinding | None = Field(
        default=None, validate_default=False, exclude_if=lambda value: value is None
    )

    unit_validation: UnitValidationPin | None = Field(
        default=None, validate_default=False, exclude_if=lambda v: v is None
    )

    def validation_link(self, plan_sha256: str) -> EnrolledUnitValidation | None:
        if self.unit_validation is None:
            return None
        return EnrolledUnitValidation.model_validate(
            self.unit_validation.model_dump()
            | {
                "plan_sha256": plan_sha256,
                "attempt_id": self.attempt_id,
                "invocation_id": self.invocation_id,
            }
        )

    def native_mode(self, plan_sha256: str) -> RunModeBinding | None:
        contract = self.expected.condition_contract
        if contract is None:
            return None
        return RunModeBinding(
            profile="condition_contract_v1",
            mode=self.comparison_mode,
            plan_sha256=plan_sha256,
            invocation_id=self.invocation_id,
            attempt_id=self.attempt_id,
            contract=contract,
        )

    @field_validator("coordination_pair", "unit_validation", mode="before")
    @classmethod
    def _reject_null_binding(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit absent attempt bindings")
        return value

    @field_validator("retry_of", mode="before")
    @classmethod
    def _reject_null_parent(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit retry_of on original attempts")
        return value


def validate_attempt_ids(attempts: tuple[RegisteredAttempt, ...]) -> None:
    if len({a.attempt_id for a in attempts}) != len(attempts):
        raise ValueError("Duplicate attempt ID in register")
    if len({a.invocation_id for a in attempts}) != len(attempts):
        raise ValueError("Duplicate invocation ID in register")


class ComparisonPlan(StrictFrozenModel):
    format: Literal[
        "pacd-development-comparison-plan-v1",
        "pacd-development-comparison-plan-v2",
        "pacd-development-comparison-plan-v3",
    ]
    evidence_label: Literal["NON_REPORTABLE_DIAGNOSTIC"]
    attempts: BoundedArray[PlannedAttempt]
    failure_audit: Literal["raw_prefix_v1"] | None = Field(
        default=None, validate_default=False, exclude_if=lambda value: value is None
    )
    worker_policy: DedicatedWorkerPolicy | None = Field(
        default=None, validate_default=False, exclude_if=lambda value: value is None
    )

    @field_validator("worker_policy", mode="before")
    @classmethod
    def _require_declared_worker_policy(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit worker_policy to retain the original worker contract")
        return value

    @field_validator("failure_audit", mode="before")
    @classmethod
    def _require_declared_audit(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit failure_audit to use the original retention contract")
        return value

    @model_validator(mode="after")
    def _consistent_cells(self) -> Self:
        validate_attempt_ids(self.attempts)
        if self.worker_policy is not None and self.format != "pacd-development-comparison-plan-v3":
            raise ValueError("A prospective worker policy requires a v3 plan")
        if self.failure_audit is not None and self.format != "pacd-development-comparison-plan-v3":
            raise ValueError("Predeclared failed raw prefix retention requires a v3 plan")
        cells: dict[str, tuple[str, ComparisonInputs, int, UnitValidationPin | None]] = {}
        prior_cells: dict[str, str] = {}
        for attempt in self.attempts:
            if (
                attempt.unit_validation is not None
                and self.format != "pacd-development-comparison-plan-v3"
            ):
                raise ValueError("An enrolled unit validation requires a v3 plan")
            binding = (
                attempt.comparison_mode,
                attempt.expected,
                attempt.seed,
                attempt.unit_validation,
            )
            contract = attempt.expected.condition_contract
            if contract and (
                self.format != "pacd-development-comparison-plan-v3"
                or contract.condition != attempt.expected.condition
            ):
                raise ValueError("Condition contracts require their declared v3 condition")
            if cells.setdefault(attempt.cell_id, binding) != binding:
                raise ValueError("Retries for a cell must preserve mode, inputs and seed")
            if attempt.retry_of is not None:
                if self.format != "pacd-development-comparison-plan-v3":
                    raise ValueError("Explicit retry lineage requires a v3 plan")
                if prior_cells.get(attempt.retry_of) != attempt.cell_id:
                    raise ValueError("Retry parent must be an earlier attempt in the same cell")
            prior_cells[attempt.attempt_id] = attempt.cell_id
        self.coordination_pairs()
        return self

    def coordination_pairs(self) -> dict[str, tuple[PlannedAttempt, PlannedAttempt]]:
        """Index prospectively enrolled attempts by pair and role, independently of row order."""
        if self.format == "pacd-development-comparison-plan-v1":
            if any(attempt.coordination_pair is not None for attempt in self.attempts):
                raise ValueError("Coordination pairs require a v2 plan")
            return {}
        groups: dict[str, dict[str, PlannedAttempt]] = {}
        for attempt in self.attempts:
            binding = attempt.coordination_pair
            role = attempt.expected.condition
            if binding is None:
                if role in MATCHED_REVIEW_NAMES:
                    raise ValueError("Every matched review attempt in a v2 plan needs a pair")
                continue
            if (
                role not in MATCHED_REVIEW_NAMES
                or attempt.comparison_mode != "controlled"
                or not diagnostic_pair_supported(
                    f"{attempt.expected.scenario}.yaml", MATCHED_REVIEW_FILES[0]
                )
            ):
                raise ValueError(
                    "Coordination pairs require controlled, governed matched review members"
                )
            members = groups.setdefault(binding.pair_id, {})
            if role in members:
                raise ValueError("Duplicate role in coordination pair")
            members[role] = attempt
        if not groups and self.format == "pacd-development-comparison-plan-v2":
            raise ValueError("A v2 plan requires a coordination pair")
        pairs = {}
        for pair_id, members in groups.items():
            if len(members) != 2:
                raise ValueError("Missing role in coordination pair")
            coordinated, independent = (members[name] for name in MATCHED_REVIEW_NAMES)
            expected, peer = coordinated.expected, independent.expected
            binding = coordinated.coordination_pair
            if (
                binding is None
                or binding != independent.coordination_pair
                or coordinated.seed != independent.seed
                or expected.scenario != peer.scenario
                or expected.code_commit != peer.code_commit
                or expected.events_sha256 != peer.events_sha256
                or expected.seed_registry_sha256 != peer.seed_registry_sha256
                or expected.metric_dictionary_sha256 != peer.metric_dictionary_sha256
                or expected.config_sha256 != binding.coordinated_config_sha256
                or expected.config_sha256 == peer.config_sha256
            ):
                raise ValueError("Inconsistent controlled inputs in coordination pair")
            pairs[pair_id] = (coordinated, independent)
        return pairs

    def select(self, invocation_id: str | None) -> PlannedAttempt:
        for attempt in self.attempts:
            if attempt.invocation_id == invocation_id:
                return attempt
        raise ValueError("Planned launch requires an invocation ID declared in the plan")
