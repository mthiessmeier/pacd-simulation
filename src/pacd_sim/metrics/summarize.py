"""Derive the bounded episode summary exclusively from retained raw events."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Final, Literal, Self

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import ConfigDict, model_validator

from pacd_sim.audit.writer import (
    ACCOUNTING_EVENT_SCHEMA,
    ATTRIBUTED_EVENT_SCHEMA,
    BURDEN_EVENT_SCHEMA,
    CALIBRATION_EVENT_SCHEMA,
    CONTROL_EVENT_SCHEMA,
    DEFINITION_EVENT_SCHEMA,
    EPISODE_EVENT_SCHEMA,
    EVENT_SCHEMA,
    EXECUTION_EVENT_SCHEMA,
    MISSION_EVENT_SCHEMA,
    OCCURRENCE_EVENT_SCHEMA,
    PROCESS_EVENT_SCHEMA,
    PROVENANCE_EVENT_SCHEMA,
    SENSING_EVIDENCE_EVENT_SCHEMA,
    AttributedAuditEvent,
    DefinitionAuditEvent,
    OccurrenceAuditEvent,
    ProvenanceAuditEvent,
)
from pacd_sim.constants import (
    CALIBRATION_FIELD_BYTES,
    EVIDENCE_LABEL,
    MATCHED_REVIEW_NAMES,
    MISSION_FIELD_BYTES,
    PROCESS_FIELD_BYTES,
    SCHEMA_VERSION,
    SENSING_EVIDENCE_FIELD_BYTES,
)
from pacd_sim.metrics.calibration import CalibrationEpisode
from pacd_sim.metrics.control_responses import (
    CONTROL_GROUPS,
    native_control_fields,
    validate_control_partitions,
)
from pacd_sim.metrics.execution_outcomes import execution_outcomes
from pacd_sim.metrics.native_mission import NativeMission
from pacd_sim.metrics.operational_burden import NativeBurden, SampledBurden, native_burden_fields
from pacd_sim.metrics.sensing_episode import SensingEpisode
from pacd_sim.metrics.terminal import terminal_marker_observed
from pacd_sim.reproducibility.canonical import canonical_json, canonical_sha256
from pacd_sim.reproducibility.manifest import (
    native_summary_preimage,
    occurrence_episode_id,
    semantic_events_hash,
    semantic_summary_hash,
)
from pacd_sim.reproducibility.paths import (
    PathBoundaryError,
    assert_write_path,
    path_has_symlink_or_reparse,
)
from pacd_sim.reproducibility.policy_trace import policy_observations
from pacd_sim.schema import CommitDigest, DiagnosticRecord, Sha256Digest, Signed64Count, StableId


class MetricRecord(DiagnosticRecord):
    """Absolute diagnostic counts for one seed and governed configuration."""

    seed: Signed64Count
    config_hash: Sha256Digest
    event_count: Signed64Count
    observation_count: Signed64Count
    evidence_count: Signed64Count
    state_update_count: Signed64Count
    hypothesis_count: Signed64Count
    candidate_action_count: Signed64Count
    approved_action_count: Signed64Count
    escalated_action_count: Signed64Count
    prohibited_action_count: Signed64Count
    simulated_execution_count: Signed64Count
    verified_execution_count: Signed64Count
    benign_negative_control_count: Signed64Count
    prohibited_execution_count: Signed64Count


class EpisodeRecord(MetricRecord):
    """Flat v1 summary with the completion marker observable in the raw stream."""

    completion_status: Literal["EVENT_CHAIN_COMPLETED", "INCOMPLETE"]


class NativeEpisodeRecord(EpisodeRecord):
    """Self-checking episode row reconstructed exclusively from its versioned raw stream."""

    model_config = ConfigDict(revalidate_instances="always")
    scenario_id: Sha256Digest
    condition_id: Sha256Digest
    code_commit: CommitDigest
    raw_semantic_hash: Sha256Digest
    summary_semantic_hash: Sha256Digest

    @model_validator(mode="after")
    def _check_digest(self) -> Self:
        semantic_summary_hash([self.model_dump()])
        return self


class IdentifiedEpisodeRecord(NativeEpisodeRecord):
    summary_format: Literal["episode_identity_v1"]


class PolicyEpisodeRecord(NativeEpisodeRecord):
    summary_format: str
    run_id: StableId
    episode_id: Sha256Digest
    policy_facts_sha256: Sha256Digest
    initial_approved_count: Signed64Count
    initial_escalated_count: Signed64Count
    initial_prohibited_count: Signed64Count
    review_approved_count: Signed64Count
    review_denied_count: Signed64Count
    review_expired_count: Signed64Count
    pending_at_horizon_count: Signed64Count


class AccountingEpisodeRecord(PolicyEpisodeRecord):
    summary_format: Literal["episode_accounting_v1"]


class ExecutionCounts(PolicyEpisodeRecord):
    verification_failed_count: Signed64Count
    verification_unobserved_count: Signed64Count
    rollback_attempt_count: Signed64Count
    rollback_restored_count: Signed64Count
    rollback_failed_count: Signed64Count
    execution_without_rollback_count: Signed64Count


class ExecutionEpisodeRecord(ExecutionCounts):
    summary_format: Literal["episode_execution_v1"]


class ControlCounts(ExecutionCounts):
    benign_case_count: Signed64Count
    benign_inventory_sha256: Sha256Digest
    benign_classification_satisfied_indices: str
    benign_classification_violated_indices: str
    benign_classification_unassessed_indices: str
    benign_response_interrupted_indices: str
    benign_response_no_observed_adverse_indices: str
    benign_response_unassessed_indices: str

    @model_validator(mode="after")
    def _partition_declarations(self) -> Self:
        validate_control_partitions(self.model_dump(), self.benign_case_count)
        return self


class ControlEpisodeRecord(ControlCounts):
    summary_format: Literal["episode_controls_v1"]


class BurdenEpisodeRecord(ControlCounts):
    summary_format: Literal["episode_burden_v1"]
    operational_burden_json: str

    @model_validator(mode="after")
    def _validate_burden(self) -> Self:
        encoded = self.operational_burden_json
        if (
            len(encoded) > 1024
            or canonical_json(NativeBurden.model_validate_json(encoded)) != encoded
        ):
            raise ValueError("Invalid or noncanonical native operational burden record")
        return self


class ProcessEpisodeRecord(ControlCounts):
    summary_format: Literal["episode_process_v1"]
    operational_burden_json: str

    @model_validator(mode="after")
    def _validate_process(self) -> Self:
        encoded = self.operational_burden_json
        if (
            len(encoded.encode("utf-8")) > PROCESS_FIELD_BYTES
            or canonical_json(SampledBurden.model_validate_json(encoded)) != encoded
        ):
            raise ValueError("Invalid or noncanonical sampled operational burden")
        return self


class SensingEpisodeRecord(PolicyEpisodeRecord):
    summary_format: Literal["episode_sensing_evidence_v1"]
    sensing_evidence_json: str

    @model_validator(mode="after")
    def _validate_sensing(self) -> Self:
        field = self.sensing_evidence_json
        if (
            len(field.encode("utf-8")) > SENSING_EVIDENCE_FIELD_BYTES
            or canonical_json(SensingEpisode.model_validate_json(field)) != field
        ):
            raise ValueError("Invalid or noncanonical sensing evidence record")
        return self


class CalibrationEpisodeRecord(PolicyEpisodeRecord):
    summary_format: Literal["episode_calibration_v1"]
    calibration_json: str

    @model_validator(mode="after")
    def _validate_calibration(self) -> Self:
        field = self.calibration_json
        if (
            len(field.encode("utf-8")) > CALIBRATION_FIELD_BYTES
            or canonical_json(CalibrationEpisode.model_validate_json(field)) != field
        ):
            raise ValueError("Invalid or noncanonical calibration record")
        return self


class MissionEpisodeRecord(PolicyEpisodeRecord):
    summary_format: Literal["episode_mission_v1"]
    mission_measurements_json: str

    @model_validator(mode="after")
    def _validate_missions(self) -> Self:
        field = self.mission_measurements_json
        if (
            len(field.encode("utf-8")) > MISSION_FIELD_BYTES
            or canonical_json(NativeMission.model_validate_json(field)) != field
        ):
            raise ValueError("Invalid or noncanonical native mission measurement")
        return self


def episode_record(row: Mapping[str, object]) -> EpisodeRecord:
    if row.get("summary_format") == "episode_process_v1":
        return ProcessEpisodeRecord.model_validate(row)
    if row.get("summary_format") == "episode_sensing_evidence_v1":
        return SensingEpisodeRecord.model_validate(row)
    if row.get("summary_format") == "episode_calibration_v1":
        return CalibrationEpisodeRecord.model_validate(row)
    if row.get("summary_format") == "episode_mission_v1":
        return MissionEpisodeRecord.model_validate(row)
    if row.get("summary_format") == "episode_burden_v1":
        return BurdenEpisodeRecord.model_validate(row)
    if row.get("summary_format") == "episode_controls_v1":
        return ControlEpisodeRecord.model_validate(row)
    if row.get("summary_format") == "episode_execution_v1":
        return ExecutionEpisodeRecord.model_validate(row)
    if row.get("summary_format") == "episode_accounting_v1":
        return AccountingEpisodeRecord.model_validate(row)
    if "summary_format" in row:
        return IdentifiedEpisodeRecord.model_validate(row)
    return EpisodeRecord.model_validate(row)


SUMMARY_FIELDS: Final[tuple[tuple[str, pa.DataType], ...]] = (
    ("evidence_label", pa.string()),
    ("schema_version", pa.string()),
    ("seed", pa.int64()),
    ("config_hash", pa.string()),
    ("completion_status", pa.string()),
    ("event_count", pa.int64()),
    ("observation_count", pa.int64()),
    ("evidence_count", pa.int64()),
    ("state_update_count", pa.int64()),
    ("hypothesis_count", pa.int64()),
    ("candidate_action_count", pa.int64()),
    ("approved_action_count", pa.int64()),
    ("escalated_action_count", pa.int64()),
    ("prohibited_action_count", pa.int64()),
    ("simulated_execution_count", pa.int64()),
    ("verified_execution_count", pa.int64()),
    ("benign_negative_control_count", pa.int64()),
    ("prohibited_execution_count", pa.int64()),
)
SUMMARY_SCHEMA: Final[pa.Schema] = pa.schema(
    [pa.field(name, data_type, nullable=False) for name, data_type in SUMMARY_FIELDS],
    metadata={
        b"evidence_label": EVIDENCE_LABEL.encode("ascii"),
        b"schema_version": SCHEMA_VERSION.encode("ascii"),
        b"derived_only_from": b"raw/events.parquet",
    },
)


IDENTIFIED_SUMMARY_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        *SUMMARY_SCHEMA,
        *(
            pa.field(key, pa.string(), nullable=False)
            for key in (
                "summary_format",
                "scenario_id",
                "condition_id",
                "code_commit",
                "raw_semantic_hash",
                "summary_semantic_hash",
            )
        ),
    ],
    metadata={**(SUMMARY_SCHEMA.metadata or {}), b"summary_format": b"episode_identity_v1"},
)


ACCOUNTING_SUMMARY_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        *IDENTIFIED_SUMMARY_SCHEMA,
        *(
            pa.field(k, pa.string(), nullable=False)
            for k in ("run_id", "episode_id", "policy_facts_sha256")
        ),
        *(
            pa.field(k, pa.int64(), nullable=False)
            for k in AccountingEpisodeRecord.model_fields
            if k.endswith("_count") and k not in IDENTIFIED_SUMMARY_SCHEMA.names
        ),
    ],
    metadata={**(SUMMARY_SCHEMA.metadata or {}), b"summary_format": b"episode_accounting_v1"},
)


EXECUTION_SUMMARY_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        *ACCOUNTING_SUMMARY_SCHEMA,
        *(
            pa.field(key, pa.int64(), nullable=False)
            for key in ExecutionEpisodeRecord.model_fields
            if key not in ACCOUNTING_SUMMARY_SCHEMA.names
        ),
    ],
    metadata={**(SUMMARY_SCHEMA.metadata or {}), b"summary_format": b"episode_execution_v1"},
)


CONTROL_SUMMARY_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        *EXECUTION_SUMMARY_SCHEMA,
        pa.field("benign_case_count", pa.int64(), nullable=False),
        pa.field("benign_inventory_sha256", pa.string(), nullable=False),
        *(
            pa.field(name, pa.string(), nullable=False)
            for group in CONTROL_GROUPS.values()
            for name in group.values()
        ),
    ],
    metadata={**(SUMMARY_SCHEMA.metadata or {}), b"summary_format": b"episode_controls_v1"},
)


BURDEN_SUMMARY_SCHEMA: Final[pa.Schema] = pa.schema(
    [*CONTROL_SUMMARY_SCHEMA, pa.field("operational_burden_json", pa.string(), nullable=False)],
    metadata={**(SUMMARY_SCHEMA.metadata or {}), b"summary_format": b"episode_burden_v1"},
)


PROCESS_SUMMARY_SCHEMA: Final[pa.Schema] = BURDEN_SUMMARY_SCHEMA.with_metadata(
    {**(SUMMARY_SCHEMA.metadata or {}), b"summary_format": b"episode_process_v1"}
)


SENSING_EVIDENCE_SUMMARY_SCHEMA: Final[pa.Schema] = pa.schema(
    [*ACCOUNTING_SUMMARY_SCHEMA, pa.field("sensing_evidence_json", pa.string(), nullable=False)],
    metadata={**(SUMMARY_SCHEMA.metadata or {}), b"summary_format": b"episode_sensing_evidence_v1"},
)


CALIBRATION_SUMMARY_SCHEMA: Final[pa.Schema] = pa.schema(
    [*ACCOUNTING_SUMMARY_SCHEMA, pa.field("calibration_json", pa.string(), nullable=False)],
    metadata={**(SUMMARY_SCHEMA.metadata or {}), b"summary_format": b"episode_calibration_v1"},
)


MISSION_SUMMARY_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        *ACCOUNTING_SUMMARY_SCHEMA,
        pa.field("mission_measurements_json", pa.string(), nullable=False),
    ],
    metadata={**(SUMMARY_SCHEMA.metadata or {}), b"summary_format": b"episode_mission_v1"},
)


def _event_count(rows: list[dict[str, object]], event_type: str) -> int:
    return sum(row.get("event_type") == event_type for row in rows)


def _check_occurrence_source(row: Mapping[str, object], payload: Mapping[str, object]) -> None:
    """Disambiguate the two event types that have multiple permitted producers."""
    if row["event_type"] == "verification":
        if row["outcome"] in ("verified", "verification_failed"):
            expected = "execution.verification"
        elif row["outcome"] == "not_executed":
            expected = "harness.run"
        else:
            raise ValueError("Cannot bind source_module to this verification outcome")
    elif row["event_type"] == "baseline_decision":
        policy = payload.get("policy")
        if policy == "static_signal_review_v1":
            expected = "defenders.baselines.static"
        elif policy == "fixed_playbook_v1":
            expected = "defenders.baselines.playbook"
        elif policy in MATCHED_REVIEW_NAMES:
            expected = "harness.matched_review"
        elif policy in ("sensing_scheduled_v1", "sensing_contextual_v1"):
            expected = "polymorphism.selection"
        elif policy in ("sensing_adaptive_v1", "sensing_fixed_v1", "sensing_disabled_v1"):
            expected = "polymorphism.sensing"
        else:
            raise ValueError("Cannot bind source_module to this baseline decision")
    else:
        return
    if row["source_module"] != expected:
        raise ValueError("Raw source_module contradicts the observed decision or outcome")


def summary_from_raw_table(table: pa.Table) -> dict[str, object]:
    """Compute one summary row from an already bounded and materialized raw table."""
    provenance = table.schema.equals(PROVENANCE_EVENT_SCHEMA, check_metadata=True)
    attributed = table.schema.equals(ATTRIBUTED_EVENT_SCHEMA, check_metadata=True)
    process = table.schema.equals(PROCESS_EVENT_SCHEMA, check_metadata=True)
    burden = process or table.schema.equals(BURDEN_EVENT_SCHEMA, check_metadata=True)
    controls = burden or table.schema.equals(CONTROL_EVENT_SCHEMA, check_metadata=True)
    execution = controls or table.schema.equals(EXECUTION_EVENT_SCHEMA, check_metadata=True)
    sensing_evidence = table.schema.equals(SENSING_EVIDENCE_EVENT_SCHEMA, check_metadata=True)
    calibration = table.schema.equals(CALIBRATION_EVENT_SCHEMA, check_metadata=True)
    mission = table.schema.equals(MISSION_EVENT_SCHEMA, check_metadata=True)
    occurrence = table.schema.equals(OCCURRENCE_EVENT_SCHEMA, check_metadata=True)
    accounting = (
        occurrence
        or sensing_evidence
        or calibration
        or mission
        or execution
        or table.schema.equals(ACCOUNTING_EVENT_SCHEMA, check_metadata=True)
    )
    native_summary = accounting or table.schema.equals(EPISODE_EVENT_SCHEMA, check_metadata=True)
    identified = native_summary or table.schema.equals(DEFINITION_EVENT_SCHEMA, check_metadata=True)
    if not (provenance or attributed or identified) and (
        table.schema.names != EVENT_SCHEMA.names
        or b"raw_event_format" in (table.schema.metadata or {})
    ):
        raise ValueError("Raw event columns do not match the fixed audit schema")
    rows = [{str(key): value for key, value in row.items()} for row in table.to_pylist()]
    if not rows:
        raise ValueError("Raw event artifact is empty")
    if attributed or provenance or identified:
        record_type = (
            OccurrenceAuditEvent
            if occurrence
            else DefinitionAuditEvent
            if identified
            else AttributedAuditEvent
            if attributed
            else ProvenanceAuditEvent
        )
        for row in rows:
            record_type.model_validate(row)
        if identified:
            selected = table.schema.metadata[b"raw_event_format"].decode("ascii")
            if any(row["raw_event_format"] != selected for row in rows):
                raise ValueError("Raw event format differs from its schema")
            if (
                len(
                    {
                        (r["scenario_id"], r["condition_id"], r["code_commit"], r["run_id"])
                        for r in rows
                    }
                )
                != 1
            ):
                raise ValueError("Raw events mix run, scenario, condition or code identities")
            if len({row["policy_version"] for row in rows if row["action_id"]}) > 1:
                raise ValueError("Raw action events mix governing policy versions")
    # A different run of the same configuration and seed can have
    # identical semantic hashes. Retain the physical run boundary.
    if not identified and any(row["run_id"] != rows[0]["run_id"] for row in rows):
        raise ValueError("Raw events mix run identities")
    if any(row.get("evidence_label") != EVIDENCE_LABEL for row in rows):
        raise ValueError("Raw events contain a missing or invalid evidence label")

    seeds = {row.get("seed") for row in rows}
    config_hashes = {row.get("config_hash") for row in rows}
    if len(seeds) != 1 or len(config_hashes) != 1:
        raise ValueError("Raw events mix seeds or configuration hashes")
    seed = next(iter(seeds))
    config_hash = next(iter(config_hashes))
    if isinstance(seed, bool) or not isinstance(seed, int) or not isinstance(config_hash, str):
        raise ValueError("Raw event seed or config_hash has an invalid type")

    prohibited_actions = {
        str(row.get("action_id"))
        for row in rows
        if row.get("event_type") == "safety_decision" and row.get("disposition") == "PROHIBIT"
    }
    benign_negative_controls = 0
    reviewed_decisions: Counter[str] = Counter()
    reviewed_executions = reviewed_verifications = prohibited_reviewed_executions = 0
    for row in rows:
        payload_text = row.get("payload_json")
        if not isinstance(payload_text, str):
            raise ValueError("Raw event payload_json is not a string")
        payload = json.loads(payload_text)
        if "source_module" in row:
            _check_occurrence_source(row, payload)
        if isinstance(payload, dict) and payload.get("classification") == "benign_negative_control":
            benign_negative_controls += 1
        if row["event_type"] == "guarded_review":
            outcome = row["outcome"]
            if outcome in ("executed", "execution_failed", "unauthorized"):
                policy = payload.get("policy_decision") if isinstance(payload, dict) else None
                decision = policy.get("disposition") if isinstance(policy, dict) else None
                if decision not in ("APPROVE", "ESCALATE", "PROHIBIT"):
                    raise ValueError("Unknown governor disposition for reviewed concrete action")
                reviewed_decisions[decision] += 1
                reviewed_executions += outcome == "executed"
                prohibited_reviewed_executions += outcome == "executed" and decision == "PROHIBIT"
            reviewed_verifications += outcome == "verified"

    complete = terminal_marker_observed(rows)
    # The terminal marker enforces one-based positions for completed chains.
    if not complete and any(row["sequence"] != i for i, row in enumerate(rows, 1)):
        raise ValueError("Raw prefix sequence must be contiguous from one")
    summary = EpisodeRecord.model_validate(
        {
            "evidence_label": EVIDENCE_LABEL,
            "schema_version": SCHEMA_VERSION,
            "seed": seed,
            "config_hash": config_hash,
            "completion_status": "EVENT_CHAIN_COMPLETED" if complete else "INCOMPLETE",
            "event_count": len(rows),
            "observation_count": _event_count(rows, "observation"),
            "evidence_count": _event_count(rows, "evidence"),
            "state_update_count": _event_count(rows, "state_update"),
            "hypothesis_count": _event_count(rows, "hypothesis"),
            "candidate_action_count": _event_count(rows, "candidate_action")
            + reviewed_decisions.total(),
            "approved_action_count": sum(
                row.get("event_type") == "safety_decision" and row.get("disposition") == "APPROVE"
                for row in rows
            )
            + reviewed_decisions["APPROVE"],
            "escalated_action_count": sum(
                row.get("event_type") == "safety_decision" and row.get("disposition") == "ESCALATE"
                for row in rows
            )
            + reviewed_decisions["ESCALATE"],
            "prohibited_action_count": sum(
                row.get("event_type") == "safety_decision" and row.get("disposition") == "PROHIBIT"
                for row in rows
            )
            + reviewed_decisions["PROHIBIT"],
            "simulated_execution_count": _event_count(rows, "simulated_execution")
            + reviewed_executions,
            "verified_execution_count": sum(
                row.get("event_type") == "verification" and row.get("outcome") == "verified"
                for row in rows
            )
            + reviewed_verifications,
            "benign_negative_control_count": benign_negative_controls,
            "prohibited_execution_count": sum(
                row.get("event_type") == "simulated_execution"
                and str(row.get("action_id")) in prohibited_actions
                for row in rows
            )
            + prohibited_reviewed_executions,
        }
    ).model_dump()
    if native_summary:
        summary.update(
            summary_format="episode_identity_v1",
            scenario_id=rows[0]["scenario_id"],
            condition_id=rows[0]["condition_id"],
            code_commit=rows[0]["code_commit"],
            raw_semantic_hash=semantic_events_hash(rows),
        )
        if accounting:
            if summary["completion_status"] != "EVENT_CHAIN_COMPLETED":
                raise ValueError("Whole-episode disposition counts require the terminal event")
            observed = policy_observations(rows)
            run_id = str(rows[0]["run_id"])
            summary.update(
                summary_format="episode_accounting_v1",
                run_id=run_id,
                episode_id=occurrence_episode_id(run_id),
                policy_facts_sha256=canonical_sha256(observed.facts),
                initial_approved_count=observed.initial_dispositions.get("APPROVE", 0),
                initial_escalated_count=observed.initial_dispositions.get("ESCALATE", 0),
                initial_prohibited_count=observed.initial_dispositions.get("PROHIBIT", 0),
                review_approved_count=observed.review_dispositions.get("approved", 0),
                review_denied_count=observed.review_dispositions.get("denied", 0),
                review_expired_count=observed.review_dispositions.get("expired", 0),
                pending_at_horizon_count=len(observed.pending_requests_at_horizon),
            )
        if sensing_evidence:
            from pacd_sim.reproducibility.evidence_validation import sensing_measurements_from_raw

            summary.update(
                summary_format="episode_sensing_evidence_v1",
                sensing_evidence_json=canonical_json(
                    sensing_measurements_from_raw(rows, table.schema)
                ),
            )
        if calibration:
            from pacd_sim.reproducibility.evidence_validation import (
                calibration_measurements_from_raw,
            )

            summary.update(
                summary_format="episode_calibration_v1",
                calibration_json=canonical_json(
                    calibration_measurements_from_raw(rows, table.schema)
                ),
            )
        if mission:
            # The verifier also ingests summaries. Import the pure replay after initialization.
            from pacd_sim.reproducibility.evidence_validation import mission_measurements_from_raw

            summary.update(
                summary_format="episode_mission_v1",
                mission_measurements_json=canonical_json(
                    mission_measurements_from_raw(rows, table.schema)
                ),
            )
        if execution:
            joined = execution_outcomes(rows, {}, prefix=False, rollback_enabled=None)
            verification, rollback = joined["verification_counts"], joined["rollback_counts"]
            if (
                joined["known_execution_count"] != summary["simulated_execution_count"]
                or verification.get("verified", 0) != summary["verified_execution_count"]
            ):
                raise ValueError("Episode execution counts do not reconcile to their source events")
            restored = rollback.get("restored", 0)
            failed = rollback.get("failed", 0)
            summary.update(
                summary_format="episode_execution_v1",
                verification_failed_count=verification.get("failed", 0),
                verification_unobserved_count=verification.get("not_observed", 0),
                rollback_attempt_count=restored + failed,
                rollback_restored_count=restored,
                rollback_failed_count=failed,
                execution_without_rollback_count=rollback.get("not_observed", 0)
                + rollback.get("not_requested", 0),
            )
        if controls:
            summary.update(native_control_fields(rows), summary_format="episode_controls_v1")
        if burden:
            summary.update(
                summary_format="episode_process_v1" if process else "episode_burden_v1",
                operational_burden_json=native_burden_fields(
                    rows, str(summary["raw_semantic_hash"])
                ),
            )
        summary["summary_semantic_hash"] = canonical_sha256([native_summary_preimage(summary)])
    return summary


def summary_from_raw(raw_events_path: Path | str) -> dict[str, object]:
    """Compute one summary row using no configuration or in-memory run state."""
    return summary_from_raw_table(pq.read_table(Path(raw_events_path)))


def summarize_raw_events(
    raw_events_path: Path | str,
    derived_dir: Path | str,
    *,
    workspace_root: Path | str,
) -> dict[str, object]:
    """Write fixed Parquet and CSV summaries created only from raw Parquet."""
    summary = summary_from_raw(raw_events_path)
    write_episode_summary(episode_record(summary), derived_dir, workspace_root=workspace_root)
    return summary


def write_episode_summary(
    episode: EpisodeRecord,
    derived_dir: Path | str,
    *,
    workspace_root: Path | str,
    expected_hashes: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Serialize the bounded row and exclusively create both v1 summary files."""
    summary = episode.model_dump()
    schema = SUMMARY_SCHEMA
    if isinstance(episode, SensingEpisodeRecord):
        SensingEpisodeRecord.model_validate(episode)
        schema = SENSING_EVIDENCE_SUMMARY_SCHEMA
    elif isinstance(episode, CalibrationEpisodeRecord):
        CalibrationEpisodeRecord.model_validate(episode)
        schema = CALIBRATION_SUMMARY_SCHEMA
    elif isinstance(episode, ProcessEpisodeRecord):
        ProcessEpisodeRecord.model_validate(episode)
        schema = PROCESS_SUMMARY_SCHEMA
    elif isinstance(episode, MissionEpisodeRecord):
        MissionEpisodeRecord.model_validate(episode)
        schema = MISSION_SUMMARY_SCHEMA
    elif isinstance(episode, BurdenEpisodeRecord):
        BurdenEpisodeRecord.model_validate(episode)
        schema = BURDEN_SUMMARY_SCHEMA
    elif isinstance(episode, ControlEpisodeRecord):
        ControlEpisodeRecord.model_validate(episode)
        schema = CONTROL_SUMMARY_SCHEMA
    elif isinstance(episode, ExecutionEpisodeRecord):
        ExecutionEpisodeRecord.model_validate(episode)
        schema = EXECUTION_SUMMARY_SCHEMA
    elif isinstance(episode, AccountingEpisodeRecord):
        AccountingEpisodeRecord.model_validate(episode)
        schema = ACCOUNTING_SUMMARY_SCHEMA
    elif isinstance(episode, IdentifiedEpisodeRecord):
        IdentifiedEpisodeRecord.model_validate(episode)
        schema = IDENTIFIED_SUMMARY_SCHEMA
    table = pa.Table.from_pylist([summary], schema=schema)
    parquet = pa.BufferOutputStream()
    pq.write_table(
        table,
        parquet,
        compression="NONE",
        data_page_version="1.0",
        use_dictionary=False,
        write_statistics=False,
    )
    field_names = schema.names
    csv_text = io.StringIO(newline="")
    writer = csv.DictWriter(csv_text, fieldnames=field_names, lineterminator="\n")
    writer.writeheader()
    writer.writerow(summary)
    encoded = {
        "episode_summary.parquet": parquet.getvalue().to_pybytes(),
        "episode_summary.csv": csv_text.getvalue().encode("utf-8"),
    }
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in encoded.items()}
    if expected_hashes is not None and hashes != expected_hashes:
        raise ValueError("Regenerated summary differs from the verified artifact digests")
    if path_has_symlink_or_reparse(derived_dir):
        raise PathBoundaryError("Summary output directory path contains a symlink or reparse point")
    output_dir = assert_write_path(derived_dir, workspace_root)
    output_dir.mkdir(parents=False, exist_ok=False)
    for name, data in encoded.items():
        target = output_dir / name
        if path_has_symlink_or_reparse(target):
            raise PathBoundaryError("Summary output file path contains a symlink or reparse point")
        with target.open("xb") as handle:
            handle.write(data)
    return hashes
