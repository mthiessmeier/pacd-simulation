"""Read-only accounting for a declared set of local diagnostic invocations."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal, Self, cast

from pydantic import model_validator

from pacd_sim.comparison import (
    ComparisonInputs,
    ComparisonPlan,
    PlannedAttempt,
    RegisteredAttempt,
    validate_attempt_ids,
)
from pacd_sim.configuration import BoundedArray
from pacd_sim.constants import EVIDENCE_LABEL
from pacd_sim.metrics.attempt_safety import safety_denominators, unresolved_safety
from pacd_sim.metrics.coordination import CoordinationEvidence, paired_coordination_report
from pacd_sim.metrics.counterparts import Deliveries, controlled_counterparts
from pacd_sim.metrics.dispositions import (
    EpisodeDispositions,
    episode_dispositions,
    fraction,
    with_recovery_distribution,
)
from pacd_sim.metrics.execution_outcomes import unresolved_execution_outcomes
from pacd_sim.metrics.fairness_modes import fairness_modes, mode_binding
from pacd_sim.metrics.hard_failures import hard_failures
from pacd_sim.metrics.recovery_distribution import planned_recovery_distributions
from pacd_sim.metrics.registered_controls import (
    control_denominators,
    slot_controls,
)
from pacd_sim.metrics.resource_audit import resource_audit
from pacd_sim.metrics.telemetry_degradation import MatchedLossInput, telemetry_degradation
from pacd_sim.metrics.telemetry_delay import DelayInput, telemetry_delay
from pacd_sim.metrics.telemetry_quality import QualityInput, telemetry_quality
from pacd_sim.metrics.terminal import terminal_evidence
from pacd_sim.reproducibility.attempt_evidence import (
    OwnedRun,
    RetryParentBindingMismatch,
    TerminalEvidence,
    direct_stat,
    directory_present,
    owned_run,
    retry_parent_evidence,
    unreceipted_terminal,
)
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.completion import completion_audit
from pacd_sim.reproducibility.evidence_validation import strict_json_loads
from pacd_sim.reproducibility.failed_audit import FailedAuditUnavailable, reconstruct_failed_audit
from pacd_sim.reproducibility.fixture_scope import FixtureScope
from pacd_sim.reproducibility.paths import (
    assert_direct_workspace_path,
    assert_exact_control_path,
)
from pacd_sim.reproducibility.receipts import (
    read_ownership_marker,
    read_stable_bytes,
    receipt_path_for,
)
from pacd_sim.reproducibility.registered_scripts import declared_scripts
from pacd_sim.reproducibility.verify import CompletionSnapshot, verify_run_with_summary
from pacd_sim.schema import RunModeBinding, RunSeedIdentity, StrictFrozenModel


class AttemptRegister(StrictFrozenModel):
    format: Literal["pacd-attempt-register-v1"]
    attempts: BoundedArray[RegisteredAttempt]

    @model_validator(mode="after")
    def _unique_attempts(self) -> Self:
        validate_attempt_ids(self.attempts)
        return self


@dataclass(frozen=True)
class Outcome:
    status: Literal["COMPLETED", "FAILED", "TIMED_OUT", "INCOMPLETE", "INVALID"]
    reason: str
    run_id: str | None = None
    metrics: EpisodeDispositions | None = None
    observed: ComparisonInputs | None = None
    observed_seed: int | None = None
    observed_invocation_id: str | None = None
    observed_plan_sha256: str | None = None
    retained_status: str | None = None
    coordination_evidence: CoordinationEvidence | None = None
    retry_parent: dict[str, object] | None = None
    attempt_safety: dict[str, object] | None = None
    negative_controls: dict[str, object] | None = None
    metric_dictionary_sha256: str | None = None
    worker_policy_sha256: str | None = None
    seed_identity: RunSeedIdentity | None = None
    mode_binding: RunModeBinding | None = None
    unit_validation: dict[str, object] | None = None
    fixture_scope: FixtureScope | None = None
    terminal_source: dict[str, object] | None = None
    loss_input: MatchedLossInput | None = field(default=None, kw_only=True)
    delay_input: DelayInput | None = field(default=None, kw_only=True)
    quality_input: QualityInput | None = field(default=None, kw_only=True)
    resource_observation: dict[str, object] | None = field(default=None, kw_only=True)
    deliveries: Deliveries | None = field(default=None, kw_only=True)
    failure_terminal: TerminalEvidence | None = field(default=None, kw_only=True, repr=False)
    failure_owner: str | None = field(default=None, kw_only=True, repr=False)
    completion: CompletionSnapshot | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )


def _final_outcome(
    run: OwnedRun,
    attempt: RegisteredAttempt,
    receipt: bool,
    workspace: Path,
    repo: Path,
    *,
    plan_sha256: str | None,
    prefix_binding: tuple[str, str] | None,
    include_switching_frequency: bool,
    include_switching_cost: bool,
    include_action_diversity: bool,
    include_polymorphism_class_coverage: bool,
    include_sensing_freshness: bool,
    include_review_freshness: bool,
    include_function_availability: bool,
    include_mission_collateral: bool,
    include_profile_decay: bool,
    include_profile_reliability: bool,
    include_user_service_friction: bool,
    include_mission_impact: bool,
    include_mission_recovery: bool,
    include_critical_outage: bool,
    include_review_routing: bool,
    include_approval_burden: bool,
    include_approval_queue_distribution: bool = False,
    include_operational_burden: bool,
    include_attempt_safety: bool,
    include_execution_outcomes: bool,
    include_terminal_evidence: bool,
    include_negative_controls: bool,
    include_telemetry_delay: bool = False,
    include_telemetry_quality: bool = False,
    include_paired_inputs: bool = False,
    include_resource_audit: bool = False,
    include_controlled_counterparts: bool = False,
    include_control_responses: bool,
) -> Outcome:
    if receipt:
        verified, summary = verify_run_with_summary(
            run.final,
            workspace,
            repo_root=repo,
            include_comparison_inputs=isinstance(attempt, PlannedAttempt),
            include_observations=include_controlled_counterparts,
            include_coordination_evidence=isinstance(attempt, PlannedAttempt)
            and attempt.coordination_pair is not None,
            include_switching_frequency=include_switching_frequency,
            include_switching_cost=include_switching_cost,
            include_action_diversity=include_action_diversity,
            include_polymorphism_class_coverage=include_polymorphism_class_coverage,
            include_sensing_freshness=include_sensing_freshness,
            include_review_freshness=include_review_freshness,
            include_function_availability=include_function_availability,
            include_mission_collateral=include_mission_collateral,
            include_profile_decay=include_profile_decay,
            include_profile_reliability=include_profile_reliability,
            include_user_service_friction=include_user_service_friction,
            include_mission_impact=include_mission_impact,
            include_mission_recovery=include_mission_recovery,
            include_critical_outage=include_critical_outage,
            include_review_routing=include_review_routing,
            include_approval_burden=include_approval_burden,
            include_approval_queue_distribution=include_approval_queue_distribution,
            include_operational_burden=include_operational_burden,
            include_attempt_safety=include_attempt_safety,
            include_execution_outcomes=include_execution_outcomes,
            include_terminal_evidence=include_terminal_evidence,
            include_negative_controls=include_negative_controls,
            include_telemetry_delay=include_telemetry_delay,
            include_telemetry_quality=include_telemetry_quality,
            include_paired_inputs=include_paired_inputs,
            include_resource_audit=include_resource_audit,
            include_control_responses=include_control_responses,
        )
        if (
            verified.valid
            and summary is not None
            and summary.completion is not None
            and summary.episode.seed == attempt.seed
        ):
            return Outcome(
                "COMPLETED",
                "verified_completion",
                run.run_id,
                episode_dispositions(
                    summary.episode,
                    summary.guarded_review,
                    mission_model_sensitivity=summary.mission_model_sensitivity,
                    worker_resources=summary.worker_resources,
                    operational_burden=summary.operational_burden,
                    control_responses=summary.control_responses,
                ),
                completion=summary.completion,
                observed=summary.comparison_inputs,
                loss_input=summary.loss_input,
                delay_input=summary.delay_input,
                quality_input=summary.quality_input,
                resource_observation=summary.resource_observation,
                deliveries=Deliveries(
                    len(summary.observations), canonical_sha256(summary.observations)
                )
                if include_controlled_counterparts
                else None,
                seed_identity=verified.seed_identity,
                mode_binding=verified.mode_binding,
                unit_validation=verified.unit_validation,
                fixture_scope=verified.fixture_scope,
                metric_dictionary_sha256=(
                    canonical_sha256(verified.metric_dictionary)
                    if verified.metric_dictionary is not None
                    else None
                ),
                coordination_evidence=summary.coordination_evidence,
                attempt_safety=summary.attempt_safety,
                terminal_source={
                    "raw_chain": summary.attempt_safety["raw_chain"],
                    "raw_semantic_sha256": verified.raw_semantic_hash,
                }
                if include_terminal_evidence and summary.attempt_safety is not None
                else None,
                negative_controls=summary.negative_controls,
            )
        return Outcome("INVALID", "completion_verification_failed", run.run_id)

    failure = unreceipted_terminal(
        run, attempt, plan_sha256=plan_sha256, prefix_binding=prefix_binding
    )
    safety = None
    if (
        include_attempt_safety or include_execution_outcomes or include_terminal_evidence
    ) and isinstance(attempt, PlannedAttempt):
        if failure.status in {"FAILED", "TIMED_OUT"} and (
            failure.manifest_sha256 is not None or failure.raw_prefix is not None
        ):
            try:
                safety = reconstruct_failed_audit(
                    run,
                    attempt,
                    failure,
                    workspace,
                    repo,
                    include_execution_outcomes=include_execution_outcomes,
                    include_terminal_evidence=include_terminal_evidence,
                )
            except FailedAuditUnavailable as error:
                safety = unresolved_safety(str(error))
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                RecursionError,
                RuntimeError,
                OverflowError,
            ):
                safety = unresolved_safety("failed_raw_audit_unverified")
        else:
            safety = unresolved_safety("no_bound_failed_raw_audit")
        if (
            unreceipted_terminal(
                run, attempt, plan_sha256=plan_sha256, prefix_binding=prefix_binding
            )
            != failure
        ):
            return Outcome("INVALID", "evidence_changed_during_read", run.run_id)
    terminal_source = None
    if include_terminal_evidence and failure.status in {"FAILED", "TIMED_OUT"}:
        evidence = (safety or {}).get("evidence")
        terminal_source = {
            "failure_bound_to_invocation": (
                failure.raw_prefix is not None or failure.manifest_sha256 is not None
            ),
            "raw_chain": (safety or {}).get("raw_chain"),
            "raw_semantic_sha256": evidence.get("raw_semantic_sha256")
            if isinstance(evidence, dict)
            else None,
            "failure_status_sha256": failure.status_sha256,
            "failure_manifest_sha256": failure.manifest_sha256,
        }
    return Outcome(
        failure.status,
        failure.reason,
        run.run_id,
        attempt_safety=safety,
        failure_terminal=failure,
        terminal_source=terminal_source,
    )


def _observe(
    attempt: RegisteredAttempt,
    workspace: Path,
    repo: Path,
    plan_digest: str | None,
    *,
    plan: ComparisonPlan | None = None,
    include_switching_frequency: bool,
    include_switching_cost: bool,
    include_action_diversity: bool,
    include_polymorphism_class_coverage: bool,
    include_sensing_freshness: bool,
    include_review_freshness: bool,
    include_function_availability: bool,
    include_mission_collateral: bool,
    include_profile_decay: bool,
    include_profile_reliability: bool,
    include_user_service_friction: bool,
    include_mission_impact: bool,
    include_mission_recovery: bool,
    include_critical_outage: bool,
    include_review_routing: bool,
    include_approval_burden: bool,
    include_approval_queue_distribution: bool = False,
    include_operational_burden: bool,
    include_attempt_safety: bool,
    include_execution_outcomes: bool,
    include_terminal_evidence: bool,
    include_negative_controls: bool,
    include_telemetry_delay: bool = False,
    include_telemetry_quality: bool = False,
    include_paired_inputs: bool = False,
    include_resource_audit: bool = False,
    include_controlled_counterparts: bool = False,
    include_control_responses: bool,
) -> Outcome:
    key = attempt.invocation_id
    marker_path = assert_exact_control_path(
        workspace / "var/invocations" / key / "ownership.json",
        workspace,
        "invocations",
        key,
        "ownership.json",
    )
    receipt_path = receipt_path_for(workspace, key)
    receipt = direct_stat(receipt_path) is not None
    if direct_stat(marker_path) is None:
        if receipt:
            return Outcome("INVALID", "receipt_without_ownership")
        if direct_stat(marker_path.parent) is not None:
            return Outcome("INCOMPLETE", "allocation_without_marker")
        return Outcome("INCOMPLETE", "no_registered_invocation_observed")

    marker, digest = read_ownership_marker(workspace, key)
    if marker["ownership_version"] in {"1.2", "1.3"} and (
        plan is None or plan.format != "pacd-development-comparison-plan-v3"
    ):
        # An older plan or a plain register cannot declare or authenticate retry ancestry.
        return Outcome("INVALID", "invalid_invocation_evidence")
    observed_attempt = attempt
    if isinstance(attempt, PlannedAttempt):
        marker_seed = marker.get("seed")
        if type(marker_seed) is not int or not 0 <= marker_seed < 2**63:
            raise ValueError("Invalid seed in planned ownership marker")
        observed_attempt = attempt.model_copy(update={"seed": marker_seed})
    run = owned_run(observed_attempt, workspace, marker)
    try:
        final = directory_present(run.final, run.identity)
        staging = directory_present(run.staging, run.identity)
        if final and not staging:
            outcome = _final_outcome(
                run,
                observed_attempt,
                receipt,
                workspace,
                repo,
                plan_sha256=plan_digest,
                prefix_binding=(plan_digest, digest)
                if plan is not None and plan.failure_audit and plan_digest is not None
                else (str(marker["plan_sha256"]), digest)
                if plan is None and marker["ownership_version"] == "1.1"
                else None,
                include_switching_frequency=include_switching_frequency,
                include_switching_cost=include_switching_cost,
                include_action_diversity=include_action_diversity,
                include_polymorphism_class_coverage=include_polymorphism_class_coverage,
                include_sensing_freshness=include_sensing_freshness,
                include_review_freshness=include_review_freshness,
                include_function_availability=include_function_availability,
                include_mission_collateral=include_mission_collateral,
                include_profile_decay=include_profile_decay,
                include_profile_reliability=include_profile_reliability,
                include_user_service_friction=include_user_service_friction,
                include_mission_impact=include_mission_impact,
                include_mission_recovery=include_mission_recovery,
                include_critical_outage=include_critical_outage,
                include_review_routing=include_review_routing,
                include_approval_burden=include_approval_burden,
                include_approval_queue_distribution=include_approval_queue_distribution,
                include_operational_burden=include_operational_burden,
                include_attempt_safety=include_attempt_safety,
                include_execution_outcomes=include_execution_outcomes,
                include_terminal_evidence=include_terminal_evidence,
                include_negative_controls=include_negative_controls,
                include_telemetry_delay=include_telemetry_delay,
                include_telemetry_quality=include_telemetry_quality,
                include_paired_inputs=include_paired_inputs,
                include_resource_audit=include_resource_audit,
                include_controlled_counterparts=include_controlled_counterparts,
                include_control_responses=include_control_responses,
            )
        elif receipt or final:
            outcome = Outcome("INVALID", "conflicting_run_locations", run.run_id)
        else:
            reason = "staging_only" if staging else "owned_directory_missing"
            outcome = Outcome("INCOMPLETE", reason, run.run_id)
        if (
            read_ownership_marker(workspace, key)[1] != digest
            or (direct_stat(receipt_path) is not None) != receipt
            or directory_present(run.final, run.identity) != final
            or directory_present(run.staging, run.identity) != staging
        ):
            return Outcome("INVALID", "evidence_changed_during_read", run.run_id)
        if outcome.status in {"FAILED", "TIMED_OUT"}:
            outcome = replace(outcome, failure_owner=digest)
        if isinstance(attempt, PlannedAttempt):
            observed_pin = marker.get("plan_sha256")
            outcome = replace(
                outcome,
                observed_seed=observed_attempt.seed,
                observed_invocation_id=key,
                observed_plan_sha256=observed_pin if isinstance(observed_pin, str) else None,
                retained_status=outcome.status,
            )
            if observed_pin != plan_digest:
                return replace(
                    outcome, status="INVALID", reason="plan_binding_mismatch", metrics=None
                )
            if (
                plan is not None
                and plan.format == "pacd-development-comparison-plan-v3"
                and plan_digest is not None
            ):
                expected_policy = plan.worker_policy.model_dump() if plan.worker_policy else None
                if expected_policy != marker.get("worker_policy"):
                    return replace(
                        outcome, status="INVALID", reason="worker_policy_mismatch", metrics=None
                    )
                try:
                    parent = retry_parent_evidence(workspace, plan, attempt, plan_digest)
                except (OSError, ValueError) as error:
                    reason = (
                        "retry_parent_binding_mismatch"
                        if isinstance(error, RetryParentBindingMismatch)
                        else "retry_parent_unavailable"
                    )
                    return replace(outcome, status="INVALID", reason=reason, metrics=None)
                expected_parent = canonical_sha256(parent) if parent is not None else None
                if marker.get("retry_parent_sha256") != expected_parent:
                    return replace(
                        outcome,
                        status="INVALID",
                        reason="retry_parent_binding_mismatch",
                        metrics=None,
                    )
                outcome = replace(outcome, retry_parent=parent)
            if observed_attempt.seed != attempt.seed or (
                outcome.status == "COMPLETED" and outcome.observed != attempt.expected
            ):
                return replace(
                    outcome, status="INVALID", reason="cell_inputs_mismatch", metrics=None
                )
            if (
                outcome.status == "COMPLETED"
                and plan_digest
                and outcome.mode_binding != attempt.native_mode(plan_digest)
            ):
                return replace(
                    outcome, status="INVALID", reason="native_mode_binding_mismatch", metrics=None
                )
            pair = attempt.coordination_pair
            if outcome.status == "COMPLETED" and plan_digest is not None:
                link = attempt.validation_link(plan_digest)
                if (outcome.unit_validation or {}).get("enrollment") != (
                    link.model_dump() if link is not None else None
                ):
                    return replace(
                        outcome,
                        status="INVALID",
                        reason="unit_validation_enrollment_mismatch",
                        metrics=None,
                    )
            evidence = outcome.coordination_evidence
            if (
                outcome.status == "COMPLETED"
                and pair is not None
                and (
                    evidence is None
                    or evidence.coordinated_config_sha256 != pair.coordinated_config_sha256
                )
            ):
                return replace(
                    outcome, status="INVALID", reason="coordination_inputs_mismatch", metrics=None
                )
            if marker.get("worker_policy") is not None and outcome.status in {
                "COMPLETED",
                "FAILED",
                "TIMED_OUT",
            }:
                outcome = replace(
                    outcome, worker_policy_sha256=canonical_sha256(marker["worker_policy"])
                )
        return outcome
    except (OSError, ValueError, RecursionError):
        return Outcome("INVALID", "invalid_retained_evidence", run.run_id)


def load_register[T: (AttemptRegister, ComparisonPlan)](
    path: Path, workspace: Path, model: type[T], expected_digest: str | None
) -> tuple[T, str]:
    path = assert_direct_workspace_path(path, workspace)
    encoded = read_stable_bytes(path, max_bytes=65536)
    register = model.model_validate(
        strict_json_loads(encoded.decode("utf-8"), source="attempt register or comparison plan")
    )
    digest = canonical_sha256(register)
    if expected_digest is not None and expected_digest != digest:
        raise ValueError("Register or plan does not match the pinned SHA-256")
    return register, digest


def _exclusion_stage(outcome: Outcome) -> str | None:
    """Name the observed exclusion stage without inferring where a worker exception arose."""
    if outcome.status == "COMPLETED":
        return None
    if outcome.status in {"FAILED", "TIMED_OUT"}:
        return "retained_terminal_failure"
    if outcome.reason in {"no_registered_invocation_observed", "allocation_without_marker"}:
        return "allocation"
    if outcome.reason in {
        "plan_binding_mismatch",
        "cell_inputs_mismatch",
        "retry_parent_unavailable",
        "retry_parent_binding_mismatch",
        "coordination_inputs_mismatch",
    }:
        return "binding"
    if outcome.reason in {
        "completion_verification_failed",
        "completion_without_receipt",
        "invalid_failure_status",
        "invalid_failure_prefix",
        "conflicting_failure_manifest",
        "manifest_without_status",
    }:
        return "terminal_verification"
    if outcome.reason in {"staging_only", "owned_directory_missing", "no_terminal_status"}:
        return "retention"
    return "unresolved"


def _still_eligible(
    workspace: Path,
    register: ComparisonPlan | AttemptRegister,
    digest: str,
    attempt: RegisteredAttempt,
    outcome: Outcome,
) -> bool:
    """A retry depends on the entire retained ancestry, including absence of receipts."""
    if isinstance(attempt, PlannedAttempt) and attempt.retry_of is not None:
        if not isinstance(register, ComparisonPlan) or outcome.retry_parent is None:
            return False
        try:
            if retry_parent_evidence(workspace, register, attempt, digest) != outcome.retry_parent:
                return False
        except (OSError, ValueError, RuntimeError):
            return False
    return outcome.completion is not None and outcome.completion.current()


def _same_failure(first: Outcome, current: Outcome) -> bool:
    """Preserve the initial refusal if the same failed attempt still has no audit facts."""
    if first == current:
        return True
    if (
        first.status not in {"FAILED", "TIMED_OUT"}
        or first.failure_terminal is None
        or first.failure_owner is None
        or first.metrics is not None
        or first.attempt_safety != unresolved_safety("terminal_evidence_changed")
    ):
        return False
    # The first replay saw a peer change. A second read may now encounter
    # the damaged peer before reconstruction. Compare every other field,
    # including the status, manifest, ownership, enrollment and ancestry.
    reason = (current.attempt_safety or {}).get("reason")
    return (
        isinstance(reason, str)
        and current.attempt_safety == unresolved_safety(reason)
        and replace(current, attempt_safety=first.attempt_safety) == first
    )


def registered_metrics(
    path: Path,
    workspace: Path,
    repo: Path,
    expected_digest: str | None,
    *,
    planned: bool = False,
    include_switching_frequency: bool = False,
    include_switching_cost: bool = False,
    include_action_diversity: bool = False,
    include_polymorphism_class_coverage: bool = False,
    include_sensing_freshness: bool = False,
    include_review_freshness: bool = False,
    include_function_availability: bool = False,
    include_mission_collateral: bool = False,
    include_profile_decay: bool = False,
    include_profile_reliability: bool = False,
    include_user_service_friction: bool = False,
    include_mission_impact: bool = False,
    include_mission_recovery: bool = False,
    include_critical_outage: bool = False,
    include_review_routing: bool = False,
    include_approval_burden: bool = False,
    include_approval_queue_distribution: bool = False,
    include_operational_burden: bool = False,
    include_attempt_safety: bool = False,
    include_hard_failures: bool = False,
    include_execution_outcomes: bool = False,
    include_terminal_evidence: bool = False,
    include_completion_audit: bool = False,
    include_recovery_distribution: bool = False,
    include_telemetry_degradation: bool = False,
    include_telemetry_delay: bool = False,
    include_telemetry_quality: bool = False,
    include_paired_inputs: bool = False,
    include_paired_resources: bool = False,
    include_resource_audit: bool = False,
    include_controlled_counterparts: bool = False,
    include_fairness_modes: bool = False,
    include_negative_controls: bool = False,
    include_control_responses: bool = False,
) -> dict[str, object]:
    """Account for each declared attempt once, releasing counts only for verified completions."""
    register: ComparisonPlan | AttemptRegister
    if include_approval_queue_distribution and expected_digest is None:
        raise ValueError("Approval queue distributions require a pinned plan or register")
    if include_review_freshness and expected_digest is None:
        raise ValueError("Review freshness requires a pinned plan or register")
    if include_recovery_distribution and expected_digest is None:
        raise ValueError("Recovery distributions require a pinned plan or register")
    if include_execution_outcomes and (not planned or expected_digest is None):
        raise ValueError("Execution outcomes require a pinned comparison plan")
    if include_completion_audit and expected_digest is None:
        raise ValueError("Completion audits require a pinned register or comparison plan")
    if include_terminal_evidence and (not planned or expected_digest is None):
        raise ValueError("Registered terminal evidence requires a pinned comparison plan")
    if include_hard_failures and (not planned or expected_digest is None):
        raise ValueError("Hard failure evidence requires a pinned comparison plan")
    if include_attempt_safety and (not planned or expected_digest is None):
        raise ValueError("Attempt safety requires a pinned comparison plan")
    if include_negative_controls and (not planned or expected_digest is None):
        raise ValueError("Registered negative controls require a pinned comparison plan")
    if include_control_responses and (not planned or expected_digest is None):
        raise ValueError("Registered control responses require a pinned comparison plan")
    if include_telemetry_degradation and (not planned or expected_digest is None):
        raise ValueError("Telemetry degradation requires a pinned comparison plan")
    if include_telemetry_quality and (not planned or expected_digest is None):
        raise ValueError("Telemetry quality requires a pinned comparison plan")
    if include_telemetry_delay and (not planned or expected_digest is None):
        raise ValueError("Telemetry delay requires a pinned comparison plan")
    if include_fairness_modes and (not planned or expected_digest is None):
        raise ValueError("Fairness modes require a pinned comparison plan")
    if include_controlled_counterparts:
        if not planned or expected_digest is None:
            raise ValueError("Controlled counterparts require a pinned comparison plan")
        include_resource_audit = True
    if include_resource_audit and (not planned or expected_digest is None):
        raise ValueError("Resource audits require a pinned comparison plan")
    if planned:
        register, digest = load_register(path, workspace, ComparisonPlan, expected_digest)
    else:
        register, digest = load_register(path, workspace, AttemptRegister, expected_digest)
    lineage = (
        isinstance(register, ComparisonPlan)
        and register.format == "pacd-development-comparison-plan-v3"
    )
    paired = isinstance(register, ComparisonPlan) and bool(register.coordination_pairs())
    if include_paired_inputs and (not paired or expected_digest is None):
        raise ValueError("Paired inputs require a pinned plan with enrolled matched pairs")
    if include_paired_resources and (not paired or expected_digest is None):
        raise ValueError(
            "Paired resources require a pinned comparison plan with enrolled matched pairs"
        )
    if lineage and expected_digest is None:
        raise ValueError("Retry lineage metrics require the plan SHA-256")
    if paired and expected_digest is None:
        raise ValueError("Paired coordination metrics require the plan SHA-256")
    pair_outcomes: dict[str, Outcome] = {}
    loss_inputs: dict[str, MatchedLossInput] = {}
    delay_inputs: dict[str, DelayInput] = {}
    quality_inputs: dict[str, QualityInput] = {}
    resource_inputs: dict[str, dict[str, object]] = {}
    deliveries: dict[str, Deliveries] = {}
    scripts = (
        declared_scripts(repo, (a.expected for a in register.attempts))
        if include_negative_controls and isinstance(register, ComparisonPlan)
        else {}
    )
    control_slots: list[dict[str, object]] = []
    failure_observations: list[dict[str, object]] = []
    definitions: set[str | None] = set()
    status_counts = dict.fromkeys(("COMPLETED", "FAILED", "TIMED_OUT", "INCOMPLETE", "INVALID"), 0)
    counts: Counter[str] = Counter()
    rows = []

    def observe_slot(attempt: RegisteredAttempt) -> Outcome:
        try:
            return _observe(
                attempt,
                workspace,
                repo,
                digest if planned else None,
                plan=register if isinstance(register, ComparisonPlan) else None,
                include_negative_controls=include_negative_controls,
                include_telemetry_delay=include_telemetry_delay,
                include_telemetry_quality=include_telemetry_quality,
                include_paired_inputs=include_paired_inputs,
                include_resource_audit=include_resource_audit,
                include_controlled_counterparts=include_controlled_counterparts,
                include_control_responses=include_control_responses,
                include_switching_frequency=include_switching_frequency,
                include_switching_cost=include_switching_cost,
                include_action_diversity=include_action_diversity,
                include_polymorphism_class_coverage=include_polymorphism_class_coverage,
                include_sensing_freshness=include_sensing_freshness,
                include_review_freshness=include_review_freshness,
                include_function_availability=include_function_availability,
                include_mission_collateral=include_mission_collateral,
                include_profile_decay=include_profile_decay,
                include_profile_reliability=include_profile_reliability,
                include_user_service_friction=include_user_service_friction,
                include_mission_impact=include_mission_impact,
                include_mission_recovery=include_mission_recovery,
                include_critical_outage=include_critical_outage,
                include_review_routing=include_review_routing,
                include_approval_burden=include_approval_burden,
                include_approval_queue_distribution=include_approval_queue_distribution,
                include_operational_burden=include_operational_burden,
                include_attempt_safety=include_attempt_safety,
                include_execution_outcomes=include_execution_outcomes,
                include_terminal_evidence=include_terminal_evidence
                or include_hard_failures
                or include_completion_audit,
            )
        except (OSError, ValueError, RecursionError):
            return Outcome("INVALID", "invalid_invocation_evidence")

    observed_outcomes = [observe_slot(entry) for entry in register.attempts]
    # An earlier receipt or its evidence can disappear during a later read.
    # Recheck before any rollup, paired comparison or per-slot measurement.
    failed: list[tuple[RegisteredAttempt, Outcome]] = []
    eligible: list[tuple[RegisteredAttempt, Outcome]] = []
    local_audits: list[tuple[Path, Outcome, dict[str, object]]] = []
    for attempt, outcome in zip(register.attempts, observed_outcomes, strict=True):
        if outcome.status == "COMPLETED":
            if _still_eligible(workspace, register, digest, attempt, outcome):
                eligible.append((attempt, outcome))
            else:
                outcome = Outcome("INVALID", "evidence_changed_during_read", outcome.run_id)
        elif outcome.status in {"FAILED", "TIMED_OUT"}:
            # A verified failure prefix must still identify the same retained
            # attempt after later reads. Never upgrade an earlier adverse result.
            if not _same_failure(outcome, observe_slot(attempt)):
                outcome = Outcome("INVALID", "evidence_changed_during_read", outcome.run_id)
            else:
                failed.append((attempt, outcome))
        if isinstance(attempt, PlannedAttempt) and attempt.coordination_pair is not None:
            pair_outcomes[attempt.attempt_id] = outcome
        status_counts[outcome.status] += 1
        metric = outcome.metrics
        if (
            include_resource_audit
            and outcome.status == "COMPLETED"
            and outcome.resource_observation is not None
        ):
            resource_inputs[attempt.attempt_id] = outcome.resource_observation
            if include_controlled_counterparts and outcome.deliveries is not None:
                deliveries[attempt.attempt_id] = outcome.deliveries
        if (
            include_telemetry_degradation
            and outcome.status == "COMPLETED"
            and outcome.loss_input is not None
        ):
            loss_inputs[attempt.attempt_id] = outcome.loss_input
        if (
            include_telemetry_delay
            and outcome.status == "COMPLETED"
            and outcome.delay_input is not None
        ):
            delay_inputs[attempt.attempt_id] = outcome.delay_input
        if (
            include_telemetry_quality
            and outcome.status == "COMPLETED"
            and outcome.quality_input is not None
        ):
            quality_inputs[attempt.attempt_id] = outcome.quality_input
        if metric is not None and include_recovery_distribution:
            metric = with_recovery_distribution(metric)
        if metric is not None:
            counts.update(metric["counts"])
            definitions.add(outcome.metric_dictionary_sha256)
        binding: dict[str, object] = {}
        if isinstance(attempt, PlannedAttempt):
            binding = {
                "observed": outcome.observed.model_dump() if outcome.observed is not None else None,
                "observed_seed": outcome.observed_seed,
                "observed_invocation_id": outcome.observed_invocation_id,
                "observed_plan_sha256": outcome.observed_plan_sha256,
                "retained_status": outcome.retained_status,
            }
            if attempt.unit_validation is not None:
                binding["declared_unit_validation"] = attempt.unit_validation.model_dump()
            if include_fairness_modes:
                binding["fairness_mode"] = mode_binding(
                    attempt, outcome.status == "COMPLETED", digest
                )
            if include_negative_controls:
                expected = attempt.expected
                slot = slot_controls(
                    scripts.get((expected.code_commit, expected.scenario, expected.events_sha256)),
                    outcome.negative_controls if outcome.status == "COMPLETED" else None,
                    outcome.reason,
                )
                binding["negative_controls"] = slot
                control_slots.append(slot)
        if lineage:
            binding.update(
                exclusion_stage=_exclusion_stage(outcome),
                retry_parent_evidence=outcome.retry_parent,
            )
        if isinstance(register, ComparisonPlan) and register.worker_policy is not None:
            binding["allocated_worker_policy_sha256"] = outcome.worker_policy_sha256
        if metric is not None and outcome.metric_dictionary_sha256 is not None:
            binding["metric_dictionary_sha256"] = outcome.metric_dictionary_sha256
        if metric is not None and outcome.seed_identity is not None:
            binding["seed_identity"] = outcome.seed_identity.model_dump()
        if metric is not None and outcome.mode_binding is not None:
            binding["mode_binding"] = outcome.mode_binding.model_dump()
        if metric is not None and outcome.unit_validation is not None:
            binding["unit_validation"] = outcome.unit_validation
        if metric is not None and outcome.fixture_scope is not None:
            binding["fixture_scope"] = outcome.fixture_scope.model_dump()
        if include_attempt_safety or include_hard_failures:
            safety = (
                outcome.attempt_safety
                if outcome.status in {"COMPLETED", "FAILED", "TIMED_OUT"}
                and outcome.attempt_safety is not None
                else unresolved_safety(outcome.reason)
            )
            if include_hard_failures:
                failure_observations.append(safety)
            if include_attempt_safety:
                binding["attempt_safety"] = {
                    k: v for k, v in safety.items() if k not in {"execution_outcomes", "raw_chain"}
                }
        if include_completion_audit:
            retained = (
                workspace / "var/runs" / outcome.run_id
                if outcome.run_id
                and (
                    outcome.status in {"COMPLETED", "FAILED", "TIMED_OUT"}
                    or outcome.reason
                    in {
                        "retry_parent_binding_mismatch",
                        "retry_parent_unavailable",
                        "completion_without_receipt",
                        "completion_verification_failed",
                        "evidence_changed_during_read",
                    }
                )
                else None
            )
            audit = completion_audit(
                workspace,
                retained,
                status=outcome.status,
                reason=outcome.reason,
                snapshot=outcome.completion if outcome.status == "COMPLETED" else None,
                source=outcome.terminal_source,
            )
            binding["completion_audit"] = audit
            if retained is not None and outcome.status != "COMPLETED":
                local_audits.append((retained, outcome, audit))
        if include_terminal_evidence:
            binding["terminal_evidence"] = terminal_evidence(
                outcome.status, outcome.reason, outcome.run_id, outcome.terminal_source
            )
        if include_execution_outcomes:
            observations = (outcome.attempt_safety or {}).get("execution_outcomes")
            if outcome.status not in {"COMPLETED", "FAILED", "TIMED_OUT"} or observations is None:
                observations = unresolved_execution_outcomes(
                    str((outcome.attempt_safety or {}).get("reason") or outcome.reason)
                )
            binding["execution_outcomes"] = observations
        rows.append(
            {
                **attempt.model_dump(exclude={"unit_validation"}),
                "status": outcome.status,
                "reason": outcome.reason,
                "run_id": outcome.run_id,
                "metrics": metric,
                **binding,
                "metrics_sha256": canonical_sha256(metric) if metric is not None else None,
            }
        )
    completed = status_counts["COMPLETED"]
    report: dict[str, object] = {
        "format": "pacd-development-comparison-metrics-v1"
        if planned
        else "pacd-registered-metrics-v1",
        "evidence_label": EVIDENCE_LABEL,
        "reportable": False,
        ("plan_sha256" if planned else "register_sha256"): digest,
        "attempts": rows,
        "status_counts": status_counts,
        "completion_fraction": fraction(completed, len(rows), "fraction_of_registered_attempts"),
        "observed_counts": dict(counts) if completed else None,
        "observed_escalation_fraction": fraction(
            counts["escalated_action_count"],
            counts["candidate_action_count"],
            "fraction_of_candidate_actions",
        ),
    }
    if include_telemetry_degradation and isinstance(register, ComparisonPlan):
        report["telemetry_degradation"] = telemetry_degradation(register, rows, loss_inputs)
    if include_telemetry_quality and isinstance(register, ComparisonPlan):
        report["telemetry_quality"] = telemetry_quality(register, rows, quality_inputs)
    if include_telemetry_delay and isinstance(register, ComparisonPlan):
        report["telemetry_delay"] = telemetry_delay(register, rows, delay_inputs)
    if include_recovery_distribution and isinstance(register, ComparisonPlan):
        report["planned_recovery_distributions"] = planned_recovery_distributions(register, rows)
    pair_rows: list[dict[str, object]] = []
    if isinstance(register, ComparisonPlan) and register.worker_policy is not None:
        report["declared_worker_policy"] = register.worker_policy.model_dump()
        report["declared_worker_policy_sha256"] = canonical_sha256(register.worker_policy)
    identified = sorted(identity for identity in definitions if identity is not None)
    declared = (
        sorted(
            {
                a.expected.metric_dictionary_sha256
                for a in register.attempts
                if a.expected.metric_dictionary_sha256 is not None
            }
        )
        if isinstance(register, ComparisonPlan)
        else []
    )
    mixed = len(definitions) > 1
    if identified or declared:
        report["metric_definition_aggregation"] = {
            "status": (
                "withheld_incompatible_definitions"
                if mixed
                else "matched"
                if identified
                else "unversioned_or_unobserved"
            ),
            "declared_definition_sha256": declared,
            "verified_definition_sha256": identified,
            "includes_unversioned_completion": None in definitions,
        }
    if mixed:
        report["observed_counts"] = None
        report["observed_escalation_fraction"] = None
    if paired and isinstance(register, ComparisonPlan):
        report["format"] = "pacd-development-comparison-metrics-v2"
        report["paired_coordination"] = None
        if not mixed:
            coordination = paired_coordination_report(
                register.coordination_pairs(),
                pair_outcomes,
                include_resources=include_paired_resources,
                include_inputs=include_paired_inputs,
            )
            report["paired_coordination"] = coordination
            pair_rows = cast(list[dict[str, object]], coordination["pairs"])
    if include_fairness_modes and isinstance(register, ComparisonPlan):
        report["fairness_modes"] = (
            None if mixed else fairness_modes(pair_rows, register.attempts, rows, digest)
        )
    if include_resource_audit and isinstance(register, ComparisonPlan):
        report["resource_audit"] = resource_audit(
            register, digest, rows, resource_inputs, pair_rows, mixed=mixed
        )
    if include_controlled_counterparts and isinstance(register, ComparisonPlan):
        report["controlled_counterparts"] = controlled_counterparts(
            register, digest, rows, resource_inputs, deliveries, mixed=mixed
        )
    if lineage:
        report["format"] = "pacd-development-comparison-metrics-v3"
    # Failed or absent slots have no verified calculation identity. Retain their individual
    # observations, but do not pool them with identified measurements in an all-slot endpoint.
    all_slots_compatible = not mixed and (not (identified or declared) or completed == len(rows))
    if (
        (identified or declared)
        and completed != len(rows)
        and (include_negative_controls or include_attempt_safety)
    ):
        report["all_slot_metric_exclusion"] = "unverified_definition_for_noncompletion"
    if include_negative_controls:
        report["negative_controls"] = (
            control_denominators(control_slots) if all_slots_compatible else None
        )
    if include_attempt_safety:
        report["attempt_safety"] = (
            safety_denominators(
                rows,
                include_prefix=isinstance(register, ComparisonPlan)
                and register.failure_audit is not None,
            )
            if all_slots_compatible
            else None
        )
    if include_hard_failures and isinstance(register, ComparisonPlan):
        report["hard_failures"] = hard_failures(
            register, rows, failure_observations, all_slots_compatible=all_slots_compatible
        )
    result = {**report, "report_sha256": canonical_sha256(report)}
    # Rollups and audit reconstruction may read other evidence. If a source
    # changes during rendering, suppress every derived row and aggregate.
    try:
        if isinstance(register, ComparisonPlan):
            load_register(path, workspace, ComparisonPlan, digest)
        else:
            load_register(path, workspace, AttemptRegister, digest)
    except (OSError, ValueError, RuntimeError) as error:
        raise ValueError("Register or comparison plan changed during report assembly") from error
    for enrolled, retained_failure in failed:
        if not _same_failure(retained_failure, observe_slot(enrolled)):
            raise ValueError("Failure evidence changed during report assembly")
    # A refusal may still describe a local receipt, status and raw pair that
    # are not part of the verified failure. Check the exact fields we display.
    for local_root, observed, rendered in local_audits:
        if rendered != completion_audit(
            workspace,
            local_root,
            status=observed.status,
            reason=observed.reason,
            source=observed.terminal_source,
        ):
            raise ValueError("Local completion audit changed during report assembly")
    for enrolled, verified in eligible:
        if not _still_eligible(workspace, register, digest, enrolled, verified):
            raise ValueError("Completion evidence changed during report assembly")
    return result
