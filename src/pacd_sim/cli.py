"""Command-line entry points for bounded PACD diagnostics and verification."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import DEFAULT_SCENARIO_FILE, EVIDENCE_LABEL, policy_file_for_scenario
from pacd_sim.defenders.baselines.static import (
    MINIMUM_REVIEW_SIGNAL,
    STATIC_REVIEW_VERSION,
    propose_review,
)
from pacd_sim.defenders.observations import BaselineObservation
from pacd_sim.defenders.pacd import corroboration
from pacd_sim.evidence.context import evidence_trace
from pacd_sim.evidence.support import evidence_trace_with_support
from pacd_sim.harness.run import ConfigurationError, run_diagnostic
from pacd_sim.metrics.dispositions import episode_dispositions, with_recovery_distribution
from pacd_sim.metrics.registered import load_register, registered_metrics
from pacd_sim.metrics.terminal import terminal_evidence
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.completion import completion_audit
from pacd_sim.reproducibility.doctor import run_doctor
from pacd_sim.reproducibility.paths import (
    PathBoundaryError,
    infer_workspace_root,
    path_has_symlink_or_reparse,
    resolve_workspace_root,
)
from pacd_sim.reproducibility.receipts import (
    HISTORICAL_CONTROL_FILE_INODE_CONTINUITY_ASSURED,
    IDENTITY_ASSURANCE_SCOPE,
)
from pacd_sim.reproducibility.reportable import ReportableModeDenied
from pacd_sim.reproducibility.verify import verify_run_with_summary


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _emit_json(value: object, *, stream: TextIO = sys.stdout) -> None:
    print(json.dumps(value, allow_nan=False, indent=2, sort_keys=True), file=stream)


def _failure_payload(
    status: str,
    reason: str,
    *,
    diagnostic: bool,
) -> dict[str, object]:
    """Return a structured failure, including local assurance state for diagnostics."""

    payload: dict[str, object] = {
        "evidence_label": EVIDENCE_LABEL,
        "status": status,
        "reason": reason,
    }
    if diagnostic:
        payload.update(
            {
                "valid": False,
                "semantic_content_valid": False,
                "execution_identity_assured": False,
                "identity_assurance_scope": IDENTITY_ASSURANCE_SCOPE,
                "historical_control_file_inode_continuity_assured": (
                    HISTORICAL_CONTROL_FILE_INODE_CONTINUITY_ASSURED
                ),
                "reportable": False,
            }
        )
    return payload


def _resolve_diagnostic_workspace(repository: Path, requested: Path | None) -> Path:
    """Return the designated workspace without letting a CLI argument redefine authority.

    The internal diagnostic worker may inject isolated roots for hermetic tests. The public
    CLI is stricter: its optional spelling of the workspace must resolve to the root already
    implied by the repository's location beneath the author-designated PACD workspace.
    """

    authorized = infer_workspace_root(repository)
    if requested is None:
        return authorized
    if path_has_symlink_or_reparse(requested):
        raise PathBoundaryError("Diagnostic workspace path contains a symlink or reparse point")
    candidate = resolve_workspace_root(requested)
    if candidate != authorized:
        raise PathBoundaryError(
            "Diagnostic --workspace-root cannot redefine the authorized PACD workspace"
        )
    return authorized


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pacd-sim",
        description="Local, synthetic-only PACD environment diagnostics",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser("doctor", help="inspect only required local environment gates")
    doctor.add_argument("--repo-root", type=Path, default=_default_repo_root())
    doctor.add_argument("--workspace-root", type=Path)

    diagnostic = subparsers.add_parser(
        "diagnostic",
        help="run the bounded NON_REPORTABLE_DIAGNOSTIC smoke path",
    )
    diagnostic.add_argument("--repo-root", type=Path, default=_default_repo_root())
    diagnostic.add_argument("--workspace-root", type=Path)
    diagnostic.add_argument(
        "--scenario", type=Path, help=f"synthetic scenario YAML (default: {DEFAULT_SCENARIO_FILE})"
    )
    diagnostic.add_argument("--policy", type=Path)
    diagnostic.add_argument("--seeds", type=Path)
    diagnostic.add_argument(
        "--baseline",
        type=Path,
        help="defender YAML, e.g. static_review.yaml or pacd_corroborated_review.yaml",
    )
    diagnostic.add_argument("--metrics", type=Path)
    diagnostic.add_argument("--output-root", type=Path)
    diagnostic.add_argument("--seed", type=int)
    diagnostic.add_argument("--plan", type=Path, help="workspace-local development comparison plan")
    diagnostic.add_argument("--plan-sha256", help="required canonical digest for planned launch")
    diagnostic.add_argument("--invocation-id", help="claim a fresh registered 32-hex invocation ID")
    diagnostic.add_argument(
        "--reportable",
        action="store_true",
        help="request reportable mode (fails closed during bootstrap)",
    )

    verify = subparsers.add_parser("verify", help="verify one retained diagnostic run")
    verify.add_argument("run_dir", type=Path)
    verify.add_argument(
        "--unit-validation",
        nargs=2,
        metavar=("RECORD_ID", "SHA256"),
        help="link an independently retained unit-suite record from the same clean revision",
    )
    verify.add_argument("--workspace-root", type=Path)
    verify.add_argument(
        "--show-sensor-coverage",
        action="store_true",
        help="show per-source coverage, censoring, loss and deliveries for passive sensor fixtures",
    )
    verify.add_argument(
        "--show-source-conflict",
        action="store_true",
        help="compare distinct delivered sensor measurements of the same verified source event",
    )
    verify.add_argument(
        "--show-policy-trace",
        action="store_true",
        help="show verified candidate, simulated review and dispatch decisions and their policy",
    )
    verify.add_argument(
        "--show-registry-provenance",
        action="store_true",
        help="Return the verified content identities of the embedded scenario registries.",
    )
    verify.add_argument(
        "--show-episode-provenance",
        action="store_true",
        help="show verified raw and summary digests, scenario, condition and revision",
    )
    verify.add_argument(
        "--show-event-sequence",
        action="store_true",
        help="include the ordered synthetic source events and their digest after verification",
    )
    for name, description in (
        ("baseline", "replay the static human-review rule on verified observations"),
        ("defender-trace", "trace the PACD planner's review proposals on verified observations"),
        ("evidence-trace", "inspect freshness and distinct sources of verified sensor readings"),
    ):
        replay = subparsers.add_parser(name, help=description)
        replay.add_argument("run_dir", type=Path)
        replay.add_argument("--workspace-root", type=Path)
        if name == "evidence-trace":
            replay.add_argument(
                "--show-support",
                action="store_true",
                help="show fresh sources and conflicting signals for each delivered subject",
            )
    metrics = subparsers.add_parser("metrics", help="report one episode or a registered set")
    source = metrics.add_mutually_exclusive_group(required=True)
    source.add_argument("run_dir", nargs="?", type=Path)
    source.add_argument("--register", type=Path, help="workspace-local JSON register of attempts")
    source.add_argument(
        "--plan", type=Path, help="account for cells in a development comparison plan"
    )
    metrics.add_argument("--plan-sha256", help="require the canonical plan digest")
    metrics.add_argument(
        "--negative-controls",
        action="store_true",
        help="Reconcile benign administrative controls for a verified run or pinned plan.",
    )
    metrics.add_argument(
        "--fairness-modes",
        action="store_true",
        help="Attribute verified development observations to the modes in a pinned plan.",
    )
    metrics.add_argument(
        "--controlled-counterparts",
        action="store_true",
        help="Trace system-level rules to controlled inputs and resource records in a pinned plan.",
    )
    metrics.add_argument(
        "--paired-inputs",
        action="store_true",
        help="Compare verified readings, detector, streams and measurement inputs.",
    )
    metrics.add_argument(
        "--paired-resources",
        action="store_true",
        help="Account for observed worker resources across the pinned plan's matched pairs.",
    )
    metrics.add_argument(
        "--resource-audit",
        action="store_true",
        help="Show proposals, worker resources and missing measurements per pinned attempt.",
    )
    metrics.add_argument(
        "--hard-failures",
        action="store_true",
        help="show safety event counts, lower bounds and tails for a pinned comparison plan",
    )
    metrics.add_argument(
        "--attempt-safety",
        action="store_true",
        help="reconstruct safety observations for all attempts in a pinned comparison plan",
    )
    metrics.add_argument(
        "--execution-outcomes",
        action="store_true",
        help="show dispatch, verification and rollback evidence for a run or pinned plan",
    )
    metrics.add_argument("--register-sha256", help="require the canonical register digest")
    metrics.add_argument(
        "--profile-decay",
        action="store_true",
        help="compare two pinned passive profile probes with verified switch and mission costs",
    )
    metrics.add_argument(
        "--profile-reliability",
        action="store_true",
        help="score dated passive observer estimates against replayed sensing profiles",
    )
    metrics.add_argument(
        "--switching-cost",
        action="store_true",
        help="include operational and attributable mission costs of verified sensing switches",
    )
    metrics.add_argument(
        "--switching-frequency",
        action="store_true",
        help="include verified profile changes per simulated tick with mission and switch costs",
    )
    metrics.add_argument(
        "--action-diversity",
        action="store_true",
        help="include diversity of verified polymorphic action types and observed churn",
    )
    metrics.add_argument(
        "--polymorphism-class-coverage",
        action="store_true",
        help="measure verified use of the six polymorphism classes in guarded episodes",
    )
    metrics.add_argument(
        "--review-freshness",
        action="store_true",
        help="show original evidence ages for static and corroborated guarded reviews",
    )
    metrics.add_argument(
        "--sensing-freshness",
        action="store_true",
        help="include candidate and execution evidence ages for verified WP08 sensing episodes",
    )
    metrics.add_argument(
        "--function-availability",
        action="store_true",
        help="include time-weighted availability of each mission in verified guarded episodes",
    )
    metrics.add_argument(
        "--user-service-friction",
        action="store_true",
        help="include observed session isolation and service interruption in guarded episodes",
    )
    metrics.add_argument(
        "--mission-collateral",
        action="store_true",
        help="include criticality-weighted outages attributed to verified defensive actions",
    )
    metrics.add_argument(
        "--mission-impact",
        action="store_true",
        help="include time-integrated mission loss weighted by criticality for guarded episodes",
    )
    metrics.add_argument(
        "--telemetry-quality",
        action="store_true",
        help="compare passive impairments with a clear reference in a pinned controlled plan",
    )
    metrics.add_argument(
        "--telemetry-delay",
        action="store_true",
        help="compare matched passive transit delays in a pinned controlled plan",
    )
    metrics.add_argument(
        "--telemetry-degradation",
        action="store_true",
        help="compare observed passive sensor loss levels in a pinned development plan",
    )
    metrics.add_argument(
        "--recovery-distribution",
        action="store_true",
        help="show mission recovery durations and censored bounds within a verified episode",
    )
    metrics.add_argument(
        "--mission-recovery",
        action="store_true",
        help="include per-mission outage and restoration times for guarded episodes",
    )
    metrics.add_argument(
        "--critical-outage",
        action="store_true",
        help="include outage time for designated critical missions in guarded episodes",
    )
    metrics.add_argument(
        "--review-routing",
        action="store_true",
        help="include escalation routing and terminal review outcomes for guarded episodes",
    )
    metrics.add_argument(
        "--approval-queue-distribution",
        action="store_true",
        help="measure time at each queue depth, resolved waits and censored pending waits",
    )
    metrics.add_argument(
        "--approval-burden",
        action="store_true",
        help="include admitted requests, waiting time, expiry and modeled review vetoes",
    )
    metrics.add_argument("--workspace-root", type=Path)
    metrics.add_argument(
        "--completion-audit",
        action="store_true",
        help="show raw event generation and verified measurement eligibility separately",
    )
    metrics.add_argument(
        "--terminal-evidence",
        action="store_true",
        help="reconcile the observed event chain with parent receipt or bound failure evidence",
    )
    metrics.add_argument(
        "--control-responses",
        action="store_true",
        help="trace a benign control reading's submitted response and observed mission effects",
    )
    metrics.add_argument(
        "--operational-burden",
        action="store_true",
        help="show submitted candidates, simulated review waits and retained worker measurements",
    )
    return parser


def _doctor_command(arguments: argparse.Namespace) -> int:
    report = run_doctor(arguments.repo_root, workspace_root=arguments.workspace_root)
    _emit_json(report.to_dict())
    return 0 if report.passed else 1


def _diagnostic_command(arguments: argparse.Namespace) -> int:
    repository = arguments.repo_root.resolve(strict=True)
    workspace = _resolve_diagnostic_workspace(repository, arguments.workspace_root)
    scenario = arguments.scenario or repository / "configs" / "scenarios" / DEFAULT_SCENARIO_FILE
    policy = arguments.policy or repository / "configs" / "policies" / policy_file_for_scenario(
        scenario.name
    )
    seeds = arguments.seeds or repository / "configs" / "seeds" / "diagnostic_seeds.json"
    output_root = arguments.output_root or workspace / "var" / "runs"
    plan = None
    if (arguments.plan is None) != (arguments.plan_sha256 is None):
        raise ValueError("Planned launch requires both --plan and --plan-sha256")
    if arguments.plan is not None:
        plan, _ = load_register(arguments.plan, workspace, ComparisonPlan, arguments.plan_sha256)
    result = run_diagnostic(
        scenario,
        policy,
        seeds,
        output_root,
        seed=arguments.seed,
        workspace_root=workspace,
        repo_root=repository,
        baseline_path=arguments.baseline,
        metric_path=arguments.metrics,
        reportable=arguments.reportable,
        invocation_id=arguments.invocation_id,
        plan=plan,
    )
    _emit_json(result.to_dict())
    return 0


def _verify_command(arguments: argparse.Namespace) -> int:
    repository = _default_repo_root().resolve(strict=True)
    workspace = _resolve_diagnostic_workspace(repository, arguments.workspace_root)
    result, material = verify_run_with_summary(
        arguments.run_dir,
        unit_validation=tuple(arguments.unit_validation) if arguments.unit_validation else None,
        workspace_root=workspace,
        repo_root=repository,
        include_event_sequence=arguments.show_event_sequence,
        include_episode_provenance=arguments.show_episode_provenance,
        include_registry_provenance=arguments.show_registry_provenance,
        include_policy_trace=arguments.show_policy_trace,
        include_sensor_coverage=arguments.show_sensor_coverage,
        include_source_conflict=arguments.show_source_conflict,
    )
    payload = result.to_dict()
    if result.valid and (
        material is None or material.completion is None or not material.completion.current()
    ):
        result = result.withheld("Completion evidence changed before verification report release")
        payload = result.to_dict()
    payload["status"] = "VERIFIED" if result.valid else "INVALID"
    _emit_json(payload)
    return 0 if result.valid else 1


def _static_report(observations: tuple[BaselineObservation, ...]) -> dict[str, object]:
    decisions = []
    proposal_count = 0
    for observation in observations:
        proposal = propose_review(observation)
        if proposal is not None:
            proposal_count += 1
        decisions.append(
            {
                "observation": observation.model_dump(mode="json"),
                "proposal": proposal.model_dump(mode="json") if proposal is not None else None,
            }
        )
    return {
        "policy": STATIC_REVIEW_VERSION,
        "mode": "retrospective_proposals",
        "minimum_signal": MINIMUM_REVIEW_SIGNAL,
        "observation_sha256": canonical_sha256(observations),
        "observation_count": len(decisions),
        "proposal_count": proposal_count,
        "decisions": decisions,
    }


def _defender_trace(observations: tuple[BaselineObservation, ...]) -> dict[str, object]:
    planner = corroboration.CorroboratedReviewPlanner()
    steps = [planner.observe(reading) for reading in observations]
    trace: dict[str, object] = {
        "policy": corroboration.POLICY,
        "mode": "retrospective_proposals",
        "minimum_signal": corroboration.MINIMUM_SIGNAL,
        "max_gap_ticks": corroboration.MAX_GAP_TICKS,
        "observation_count": len(steps),
        "proposal_count": sum(step.proposal is not None for step in steps),
        "observation_sha256": canonical_sha256(observations),
        "decisions": [step.model_dump(mode="json") for step in steps],
    }
    trace["trace_sha256"] = canonical_sha256(trace)
    return trace


def _verified_report_command(arguments: argparse.Namespace) -> int:
    repository = _default_repo_root().resolve(strict=True)
    workspace = _resolve_diagnostic_workspace(repository, arguments.workspace_root)
    if arguments.command == "metrics":
        if (
            (arguments.execution_outcomes or arguments.terminal_evidence)
            and arguments.run_dir is None
            and (arguments.plan is None or arguments.plan_sha256 is None)
        ):
            flag = "--terminal-evidence" if arguments.terminal_evidence else "--execution-outcomes"
            raise ValueError(f"{flag} requires a retained run or --plan and --plan-sha256")
        if arguments.telemetry_quality and (
            arguments.plan is None or arguments.plan_sha256 is None
        ):
            raise ValueError("--telemetry-quality requires --plan and --plan-sha256")
        if arguments.telemetry_delay and (arguments.plan is None or arguments.plan_sha256 is None):
            raise ValueError("--telemetry-delay requires --plan and --plan-sha256")
        if arguments.telemetry_degradation and (
            arguments.plan is None or arguments.plan_sha256 is None
        ):
            raise ValueError("--telemetry-degradation requires --plan and --plan-sha256")
        if arguments.fairness_modes and (arguments.plan is None or arguments.plan_sha256 is None):
            raise ValueError("--fairness-modes requires --plan and --plan-sha256")
        if arguments.hard_failures and (arguments.plan is None or arguments.plan_sha256 is None):
            raise ValueError("--hard-failures requires --plan and --plan-sha256")
        if arguments.attempt_safety and (arguments.plan is None or arguments.plan_sha256 is None):
            raise ValueError("--attempt-safety requires --plan and --plan-sha256")
        if (
            (arguments.negative_controls or arguments.control_responses)
            and arguments.run_dir is None
            and (arguments.plan is None or arguments.plan_sha256 is None)
        ):
            flag = "--control-responses" if arguments.control_responses else "--negative-controls"
            raise ValueError(f"{flag} requires a retained run or --plan and --plan-sha256")
        if arguments.paired_inputs and (arguments.plan is None or arguments.plan_sha256 is None):
            raise ValueError("--paired-inputs requires --plan and --plan-sha256")
        if arguments.paired_resources and (arguments.plan is None or arguments.plan_sha256 is None):
            raise ValueError("--paired-resources requires --plan and --plan-sha256")
        if arguments.controlled_counterparts and (
            arguments.plan is None or arguments.plan_sha256 is None
        ):
            raise ValueError("--controlled-counterparts requires --plan and --plan-sha256")
        if arguments.resource_audit and (arguments.plan is None or arguments.plan_sha256 is None):
            raise ValueError("--resource-audit requires --plan and --plan-sha256")
        if arguments.plan_sha256 is not None and arguments.plan is None:
            raise ValueError("--plan-sha256 requires --plan")
        if arguments.plan is not None:
            if arguments.register_sha256 is not None:
                raise ValueError("--register-sha256 requires --register")
            _emit_json(
                registered_metrics(
                    arguments.plan,
                    workspace,
                    repository,
                    arguments.plan_sha256,
                    planned=True,
                    include_attempt_safety=arguments.attempt_safety,
                    include_hard_failures=arguments.hard_failures,
                    include_execution_outcomes=arguments.execution_outcomes,
                    include_terminal_evidence=arguments.terminal_evidence,
                    include_completion_audit=arguments.completion_audit,
                    include_paired_resources=arguments.paired_resources,
                    include_paired_inputs=arguments.paired_inputs,
                    include_resource_audit=arguments.resource_audit,
                    include_controlled_counterparts=arguments.controlled_counterparts,
                    include_telemetry_degradation=arguments.telemetry_degradation,
                    include_telemetry_delay=arguments.telemetry_delay,
                    include_telemetry_quality=arguments.telemetry_quality,
                    include_recovery_distribution=arguments.recovery_distribution,
                    include_fairness_modes=arguments.fairness_modes,
                    include_negative_controls=arguments.negative_controls,
                    include_control_responses=arguments.control_responses,
                    include_switching_frequency=arguments.switching_frequency,
                    include_switching_cost=arguments.switching_cost,
                    include_action_diversity=arguments.action_diversity,
                    include_polymorphism_class_coverage=arguments.polymorphism_class_coverage,
                    include_sensing_freshness=arguments.sensing_freshness,
                    include_review_freshness=arguments.review_freshness,
                    include_function_availability=arguments.function_availability,
                    include_mission_collateral=arguments.mission_collateral,
                    include_profile_decay=arguments.profile_decay,
                    include_profile_reliability=arguments.profile_reliability,
                    include_user_service_friction=arguments.user_service_friction,
                    include_mission_impact=arguments.mission_impact,
                    include_mission_recovery=arguments.mission_recovery,
                    include_critical_outage=arguments.critical_outage,
                    include_review_routing=arguments.review_routing,
                    include_approval_burden=arguments.approval_burden,
                    include_approval_queue_distribution=arguments.approval_queue_distribution,
                    include_operational_burden=arguments.operational_burden,
                )
            )
            return 0
        if arguments.register is not None:
            report = registered_metrics(
                arguments.register,
                workspace,
                repository,
                arguments.register_sha256,
                include_completion_audit=arguments.completion_audit,
                include_switching_frequency=arguments.switching_frequency,
                include_switching_cost=arguments.switching_cost,
                include_action_diversity=arguments.action_diversity,
                include_polymorphism_class_coverage=arguments.polymorphism_class_coverage,
                include_sensing_freshness=arguments.sensing_freshness,
                include_review_freshness=arguments.review_freshness,
                include_function_availability=arguments.function_availability,
                include_mission_collateral=arguments.mission_collateral,
                include_profile_decay=arguments.profile_decay,
                include_profile_reliability=arguments.profile_reliability,
                include_user_service_friction=arguments.user_service_friction,
                include_mission_impact=arguments.mission_impact,
                include_mission_recovery=arguments.mission_recovery,
                include_critical_outage=arguments.critical_outage,
                include_review_routing=arguments.review_routing,
                include_approval_burden=arguments.approval_burden,
                include_approval_queue_distribution=arguments.approval_queue_distribution,
                include_operational_burden=arguments.operational_burden,
                include_recovery_distribution=arguments.recovery_distribution,
            )
            _emit_json(report)
            return 0
        if arguments.register_sha256 is not None:
            raise ValueError("--register-sha256 requires --register")
    verification, material = verify_run_with_summary(
        arguments.run_dir,
        workspace_root=workspace,
        repo_root=repository,
        include_observations=arguments.command in ("baseline", "defender-trace"),
        include_evidence_readings=arguments.command == "evidence-trace",
        include_switching_frequency=arguments.command == "metrics"
        and arguments.switching_frequency,
        include_switching_cost=arguments.command == "metrics" and arguments.switching_cost,
        include_action_diversity=arguments.command == "metrics" and arguments.action_diversity,
        include_polymorphism_class_coverage=arguments.command == "metrics"
        and arguments.polymorphism_class_coverage,
        include_sensing_freshness=arguments.command == "metrics" and arguments.sensing_freshness,
        include_review_freshness=arguments.command == "metrics" and arguments.review_freshness,
        include_mission_collateral=arguments.command == "metrics" and arguments.mission_collateral,
        include_profile_decay=arguments.command == "metrics" and arguments.profile_decay,
        include_profile_reliability=arguments.command == "metrics"
        and arguments.profile_reliability,
        include_user_service_friction=arguments.command == "metrics"
        and arguments.user_service_friction,
        include_mission_impact=arguments.command == "metrics" and arguments.mission_impact,
        include_function_availability=arguments.command == "metrics"
        and arguments.function_availability,
        include_mission_recovery=arguments.command == "metrics" and arguments.mission_recovery,
        include_critical_outage=arguments.command == "metrics" and arguments.critical_outage,
        include_review_routing=arguments.command == "metrics" and arguments.review_routing,
        include_approval_burden=arguments.command == "metrics" and arguments.approval_burden,
        include_approval_queue_distribution=arguments.command == "metrics"
        and arguments.approval_queue_distribution,
        include_operational_burden=arguments.command == "metrics" and arguments.operational_burden,
        include_execution_outcomes=arguments.command == "metrics" and arguments.execution_outcomes,
        include_terminal_evidence=arguments.command == "metrics"
        and (arguments.terminal_evidence or arguments.completion_audit),
        include_negative_controls=arguments.command == "metrics" and arguments.negative_controls,
        include_control_responses=arguments.command == "metrics" and arguments.control_responses,
    )
    payload = verification.to_dict()
    if not verification.valid or material is None:
        if arguments.command == "metrics" and arguments.completion_audit:
            payload["completion_audit"] = completion_audit(workspace, verification.run_dir)
        payload["status"] = "INVALID"
        _emit_json(payload)
        return 1

    payload["status"] = "VERIFIED"
    if arguments.command == "metrics":
        metrics = episode_dispositions(
            material.episode,
            material.guarded_review,
            mission_model_sensitivity=material.mission_model_sensitivity,
            worker_resources=material.worker_resources,
            negative_controls=material.negative_controls,
            operational_burden=material.operational_burden,
            control_responses=material.control_responses,
        )
        if arguments.recovery_distribution:
            metrics = with_recovery_distribution(metrics)
        payload["run_id"] = verification.run_dir.name
        payload["metrics"] = metrics
        if arguments.completion_audit:
            payload["completion_audit"] = completion_audit(
                workspace,
                verification.run_dir,
                status="COMPLETED",
                reason="verified_completion",
                snapshot=material.completion,
                source=material.attempt_safety,
            )
        if arguments.terminal_evidence and material.attempt_safety is not None:
            payload["terminal_evidence"] = terminal_evidence(
                "COMPLETED",
                "verified_completion",
                verification.run_dir.name,
                {
                    "raw_chain": material.attempt_safety["raw_chain"],
                    "raw_semantic_sha256": verification.raw_semantic_hash,
                },
            )
        if arguments.execution_outcomes and material.attempt_safety is not None:
            execution = material.attempt_safety["execution_outcomes"]
            if not isinstance(execution, dict):
                raise ValueError("Verified execution outcome record is unavailable")
            metrics["execution_outcomes"] = execution
        payload["metrics_sha256"] = canonical_sha256(metrics)
    elif arguments.command == "defender-trace":
        payload["defender_trace"] = _defender_trace(material.observations)
    elif arguments.command == "evidence-trace":
        if arguments.show_support:
            trace, support = evidence_trace_with_support(material.evidence_readings)
            payload["evidence_trace"] = trace
            payload["evidence_support"] = support
        else:
            payload["evidence_trace"] = evidence_trace(material.evidence_readings)
    else:
        payload["baseline"] = _static_report(material.observations)
    if material.completion is None or not material.completion.current():
        refusal = verification.withheld("Completion evidence changed before report release")
        refused = refusal.to_dict()
        if arguments.command == "metrics" and arguments.completion_audit:
            refused["completion_audit"] = completion_audit(
                workspace,
                verification.run_dir,
                status="INVALID",
                reason="evidence_changed_during_read",
            )
        _emit_json({**refused, "status": "INVALID"})
        return 1
    _emit_json(payload)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch local environment checks, diagnostics, verification and read-only reports."""
    parser = _parser()
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "doctor":
            return _doctor_command(arguments)
        if arguments.command == "diagnostic":
            return _diagnostic_command(arguments)
        if arguments.command == "verify":
            return _verify_command(arguments)
        if arguments.command in ("baseline", "defender-trace", "evidence-trace", "metrics"):
            return _verified_report_command(arguments)
    except ReportableModeDenied as error:
        _emit_json(
            _failure_payload(
                "DENIED",
                str(error),
                diagnostic=arguments.command == "diagnostic",
            ),
            stream=sys.stderr,
        )
        return 3
    except (ConfigurationError, PathBoundaryError, FileNotFoundError, ValueError) as error:
        _emit_json(
            _failure_payload(
                "INVALID",
                str(error),
                diagnostic=arguments.command == "diagnostic",
            ),
            stream=sys.stderr,
        )
        return 2
    except (OSError, RuntimeError) as error:
        _emit_json(
            _failure_payload(
                "FAILED",
                f"{type(error).__name__}: {error}",
                diagnostic=arguments.command == "diagnostic",
            ),
            stream=sys.stderr,
        )
        return 1
    parser.error("unknown command")


if __name__ == "__main__":
    raise SystemExit(main())
