"""Shared read-only ownership, failure and retry evidence for local diagnostic attempts."""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pacd_sim.audit.writer import event_schema, parse_event_created_at
from pacd_sim.comparison import ComparisonPlan, PlannedAttempt, RegisteredAttempt
from pacd_sim.constants import EVIDENCE_LABEL, SCHEMA_VERSION
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.failed_peers import (
    FailedAuditUnavailable,
    decode_failed_peers,
    read_failed_peers,
)
from pacd_sim.reproducibility.manifest import RunManifest, occurrence_episode_id, strict_json_loads
from pacd_sim.reproducibility.parquet_bounds import (
    _parquet_identity_is_stable,
    _StableParquetIdentity,
)
from pacd_sim.reproducibility.paths import path_has_symlink_or_reparse
from pacd_sim.reproducibility.raw_prefix import PREFIX_RECORD, CapturedPrefix, PrefixRecord
from pacd_sim.reproducibility.receipts import (
    read_ownership_marker,
    read_stable_bytes,
    receipt_path_for,
)
from pacd_sim.schema import RunSeedIdentity


def direct_stat(path: Path) -> os.stat_result | None:
    if path_has_symlink_or_reparse(path):
        raise ValueError("Indirect evidence path")
    try:
        return path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return None


@dataclass(frozen=True)
class OwnedRun:
    run_id: str
    final: Path
    staging: Path
    identity: tuple[int, int]
    started_at: str


def owned_run(attempt: RegisteredAttempt, workspace: Path, marker: dict[str, object]) -> OwnedRun:
    started = marker["created_at"]
    if not isinstance(started, str):
        raise ValueError("Invalid ownership timestamp")
    created = datetime.fromisoformat(started)
    if created.tzinfo != UTC or created.isoformat() != started:
        raise ValueError("Noncanonical ownership timestamp")
    stamp = created.strftime("%Y%m%dT%H%M%S.%fZ")
    run_id = f"diagnostic-{stamp}-seed-{attempt.seed}-{attempt.invocation_id}"
    final = workspace / "var/runs" / run_id
    staging = workspace / "var/tmp" / f"{run_id}.staging"
    expected = {
        "invocation_id": attempt.invocation_id,
        "seed": attempt.seed,
        "run_id": run_id,
        "final_run_path": str(final),
        "staging_path": str(staging),
        "schema_version": SCHEMA_VERSION,
        "evidence_label": EVIDENCE_LABEL,
    }
    if type(marker["seed"]) is not int or any(marker[k] != v for k, v in expected.items()):
        raise ValueError("Ownership marker does not bind the registered attempt")
    for key in ("capability_sha256", "receipt_capability_sha256"):
        value = marker[key]
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ValueError("Invalid ownership digest")
    device, inode = marker["staging_device"], marker["staging_inode"]
    if type(device) is not int or type(inode) is not int:
        raise ValueError("Invalid owned directory identity")
    return OwnedRun(run_id, final, staging, (device, inode), started)


def directory_present(path: Path, identity: tuple[int, int]) -> bool:
    info = direct_stat(path)
    if info is None:
        return False
    if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) != identity:
        raise ValueError("Owned directory identity mismatch")
    return True


def retained_object(path: Path, limit: int) -> dict[str, object]:
    data = read_stable_bytes(path, max_bytes=limit)
    value = strict_json_loads(data.decode("utf-8"), source=path.name)
    if not isinstance(value, dict) or canonical_json_bytes(value) != data:
        raise ValueError("Invalid retained JSON object")
    return value


@dataclass(frozen=True)
class TerminalEvidence:
    status: Literal["FAILED", "TIMED_OUT", "INVALID", "INCOMPLETE"]
    reason: str
    status_sha256: str | None = None
    manifest_sha256: str | None = None
    raw_prefix: PrefixRecord | None = None


def unreceipted_terminal(
    run: OwnedRun,
    attempt: RegisteredAttempt,
    *,
    plan_sha256: str | None = None,
    prefix_binding: tuple[str, str] | None = None,
) -> TerminalEvidence:
    status_path = run.final / "status.json"
    manifest_path = run.final / "manifest.json"
    if direct_stat(status_path) is None:
        if direct_stat(manifest_path) is not None:
            return TerminalEvidence("INVALID", "manifest_without_status")
        return TerminalEvidence("INCOMPLETE", "no_terminal_status")
    status = retained_object(status_path, 65536)
    if status.get("completion_status") == "COMPLETED":
        return TerminalEvidence("INVALID", "completion_without_receipt")
    expected = {
        "evidence_label": EVIDENCE_LABEL,
        "schema_version": SCHEMA_VERSION,
        "reportable": False,
        "seed": attempt.seed,
        "completion_status": "FAILED",
    }
    error = status.get("error_type")
    prefix = None
    extra = {"error_type"}
    # A pinned plan can require a prefix. A retrospective register may authenticate
    # the status extension against this actual marker, without releasing its raw data.
    if prefix_binding is not None and (
        isinstance(attempt, PlannedAttempt) or "raw_prefix" in status
    ):
        extra.add("raw_prefix")
        try:
            prefix = PREFIX_RECORD.validate_python(status.get("raw_prefix"))
        except ValueError:
            return TerminalEvidence("INVALID", "invalid_failure_prefix")
        if (
            canonical_json_bytes(prefix) != canonical_json_bytes(status.get("raw_prefix"))
            or (prefix.plan_sha256, prefix.ownership_sha256) != prefix_binding
            or prefix.run_id != run.run_id
            or prefix.invocation_id != attempt.invocation_id
            or (
                isinstance(attempt, PlannedAttempt)
                and isinstance(prefix, CapturedPrefix)
                and (
                    prefix.registry_sha256 != attempt.expected.seed_registry_sha256
                    or prefix.config_sha256 != attempt.expected.config_sha256
                )
            )
            or datetime.fromisoformat(prefix.captured_at) < datetime.fromisoformat(run.started_at)
        ):
            return TerminalEvidence("INVALID", "invalid_failure_prefix")
    if (
        status.keys() != expected.keys() | extra
        or status["reportable"] is not False
        or type(status["seed"]) is not int
        or any(status[k] != v for k, v in expected.items())
        or not isinstance(error, str)
        or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", error) is None
    ):
        return TerminalEvidence("INVALID", "invalid_failure_status")
    manifest_hash = None
    manifest = None
    if direct_stat(manifest_path) is not None:
        manifest_data = retained_object(manifest_path, 4 * 1024**2)
        manifest = RunManifest.model_validate(manifest_data)
        manifest_hash = canonical_sha256(manifest_data)
        if (
            manifest.run_id != run.run_id
            or manifest.seed != attempt.seed
            or manifest.completion_status != "FAILED"
            or manifest.failure_type != error
            or (
                isinstance(attempt, PlannedAttempt)
                and (
                    manifest.seed_registry_hash != attempt.expected.seed_registry_sha256
                    or manifest.config_hash_start != attempt.expected.config_sha256
                    or manifest.code_commit != attempt.expected.code_commit
                    or (
                        plan_sha256 is not None
                        and manifest.unit_validation_link != attempt.validation_link(plan_sha256)
                    )
                    or (
                        plan_sha256 is not None
                        and manifest.mode_binding != attempt.native_mode(plan_sha256)
                    )
                )
            )
        ):
            return TerminalEvidence("INVALID", "conflicting_failure_manifest")
    if isinstance(attempt, PlannedAttempt):
        required_inputs = manifest is not None or isinstance(prefix, CapturedPrefix)
        for filename, pinned in (
            ("canonical_config.json", attempt.expected.config_sha256),
            ("seed_registry.json", attempt.expected.seed_registry_sha256),
        ):
            path = run.final / filename
            if not required_inputs and direct_stat(path) is None:
                continue
            data = retained_object(path, 4 * 1024**2)
            if canonical_sha256(data) != pinned:
                return TerminalEvidence("INVALID", "conflicting_failure_inputs")
            if (
                filename == "seed_registry.json"
                and manifest is not None
                and manifest.seed_identity != RunSeedIdentity.bind(data, attempt.seed, pinned)
            ):
                return TerminalEvidence("INVALID", "conflicting_failure_registry")
    kind: Literal["TIMED_OUT", "FAILED"] = (
        "TIMED_OUT" if error == "DiagnosticTimeoutError" else "FAILED"
    )
    return TerminalEvidence(
        kind,
        error,
        canonical_sha256(status),
        manifest_hash,
        prefix if isinstance(attempt, PlannedAttempt) else None,
    )


class RetryParentBindingMismatch(ValueError):
    """A retained capture contradicts its physical records or declared occurrence."""


def _check_retry_capture(
    run: OwnedRun,
    parent: PlannedAttempt,
    failure: TerminalEvidence,
    identities: list[_StableParquetIdentity],
) -> None:
    """Authenticate captured records without inferring any failed-run outcome from them."""
    capture = failure.raw_prefix
    if not isinstance(capture, CapturedPrefix):
        # A declared unavailable prefix cannot attest to a finalized manifest.
        # Preserve genuine pre-raw interruptions and non-prefix plans.
        if capture is not None and failure.manifest_sha256 is not None:
            raise RetryParentBindingMismatch("Retry parent lacks the declared manifest capture")
        return
    hashes = {
        "raw/events.jsonl": capture.jsonl_sha256,
        "raw/events.parquet": capture.parquet_sha256,
    }
    started = datetime.fromisoformat(run.started_at)
    ended = datetime.fromisoformat(capture.captured_at)
    if failure.manifest_sha256 is not None:
        document = retained_object(run.final / "manifest.json", 4 * 1024**2)
        manifest = RunManifest.model_validate(document)
        artifacts = manifest.artifact_hashes
        if (
            canonical_sha256(document) != failure.manifest_sha256
            or artifacts.configuration != capture.config_sha256
            or artifacts.seeds != capture.registry_sha256
            or artifacts.events_jsonl != capture.jsonl_sha256
            or artifacts.events_parquet != capture.parquet_sha256
            or datetime.fromisoformat(manifest.ended_at) > ended
        ):
            raise RetryParentBindingMismatch("Retry parent capture conflicts with its manifest")
        ended = datetime.fromisoformat(manifest.ended_at)
    config = retained_object(run.final / "canonical_config.json", 4 * 1024**2)
    definition = config.get("metric_definition")
    if canonical_sha256(config) != capture.config_sha256 or not isinstance(definition, dict):
        raise RetryParentBindingMismatch("Retry parent capture conflicts with its configuration")
    raw_format = definition.get("raw_event_format")
    schema = event_schema(raw_format)
    required: dict[str, object] = {
        "evidence_label": EVIDENCE_LABEL,
        "schema_version": SCHEMA_VERSION,
        "run_id": run.run_id,
        "seed": parent.seed,
        "config_hash": capture.config_sha256,
    }
    if "raw_event_format" in schema.names:
        required.update(raw_event_format=raw_format, configuration_hash=capture.config_sha256)
    if "episode_id" in schema.names:
        required["episode_id"] = occurrence_episode_id(run.run_id)
    policy_version = ""
    if "scenario_id" in schema.names:
        # Use the same policy builder as the writer and completed-run verifier.
        # The harness also calls this module when allocating a retry.
        from pacd_sim.harness.run import _build_policy

        policy = config.get("safety_policy")
        if not isinstance(policy, dict):
            raise RetryParentBindingMismatch("Retry parent lacks the pinned safety policy")
        policy_version = _build_policy(policy).policy_version
        if not {"scenario", "baseline_definition"} <= config.keys():
            raise RetryParentBindingMismatch("Retry parent lacks the raw definition identities")
        required.update(
            scenario_id=canonical_sha256(config["scenario"]),
            condition_id=canonical_sha256(config["baseline_definition"]),
            code_commit=parent.expected.code_commit,
        )
    try:
        peers = read_failed_peers(run.final, hashes, identities)
    except FailedAuditUnavailable as error:
        if str(error) != "failed_raw_digest_mismatch":
            raise
        raise RetryParentBindingMismatch(
            "Retry parent raw evidence conflicts with capture"
        ) from error
    except MemoryError as error:
        raise ValueError("Retry parent raw evidence unavailable") from error
    raw = peers["raw/events.jsonl"]
    count = raw.count(b"\n")
    # Even the identity fields alone must fit once per row before Parquet materialization.
    if count == 0 or count * len(canonical_json_bytes(required)) > len(raw):
        raise RetryParentBindingMismatch("Retry parent capture has an invalid record count")
    try:
        rows = decode_failed_peers(peers, schema, count)
        for sequence, row in enumerate(rows, 1):
            if row["sequence"] != sequence or any(row[k] != v for k, v in required.items()):
                raise ValueError("Raw row does not match its parent")
            if "policy_version" in schema.names:
                expected = policy_version if row["action_id"] else ""
                if row["policy_version"] != expected:
                    raise ValueError("Raw policy does not match the parent action")
            if "created_at" in row:
                created = row["created_at"]
                if (
                    not isinstance(created, str)
                    or not started <= parse_event_created_at(created) <= ended
                ):
                    raise ValueError("Raw row falls outside its parent occurrence")
    except MemoryError as error:
        raise ValueError("Retry parent raw records unavailable") from error
    except (
        IndexError,
        KeyError,
        OSError,
        OverflowError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as error:
        raise RetryParentBindingMismatch(
            "Retry parent raw records disagree or are invalid"
        ) from error


def retry_parent_evidence(
    workspace: Path, plan: ComparisonPlan, attempt: PlannedAttempt, plan_sha256: str
) -> dict[str, object] | None:
    """Bind each retry to the retained terminal evidence and marker of its declared predecessor."""
    by_id = {row.attempt_id: row for row in plan.attempts}
    ancestors = []
    current = attempt
    while current.retry_of is not None:
        # Plan validation requires an earlier slot in the same cell.
        current = by_id[current.retry_of]
        ancestors.append(current)
    proof: dict[str, object] | None = None
    identities: list[_StableParquetIdentity] = []
    for parent in reversed(ancestors):
        marker, marker_hash = read_ownership_marker(workspace, parent.invocation_id)
        previous_hash = canonical_sha256(proof) if proof is not None else None
        if (
            marker.get("plan_sha256") != plan_sha256
            or marker.get("retry_parent_sha256") != previous_hash
            or marker.get("worker_policy")
            != (plan.worker_policy.model_dump() if plan.worker_policy else None)
        ):
            raise ValueError("Retry parent does not bind the plan and its declared ancestry")
        run = owned_run(parent, workspace, marker)
        receipt = receipt_path_for(workspace, parent.invocation_id)
        if (
            direct_stat(receipt) is not None
            or directory_present(run.staging, run.identity)
            or not directory_present(run.final, run.identity)
        ):
            raise ValueError("Retry requires a retained failed or timed-out parent")
        prefix_binding = (plan_sha256, marker_hash) if plan.failure_audit else None
        failure = unreceipted_terminal(
            run, parent, plan_sha256=plan_sha256, prefix_binding=prefix_binding
        )
        if failure.status not in {"FAILED", "TIMED_OUT"}:
            raise ValueError("Retry requires a retained failed or timed-out parent")
        _check_retry_capture(run, parent, failure, identities)
        if (
            read_ownership_marker(workspace, parent.invocation_id)[1] != marker_hash
            or direct_stat(receipt) is not None
            or directory_present(run.staging, run.identity)
            or not directory_present(run.final, run.identity)
            or unreceipted_terminal(
                run, parent, plan_sha256=plan_sha256, prefix_binding=prefix_binding
            )
            != failure
        ):
            raise ValueError("Retry parent evidence changed during observation")
        proof = {
            "attempt_id": parent.attempt_id,
            "invocation_id": parent.invocation_id,
            "run_id": run.run_id,
            "status": failure.status,
            "error_type": failure.reason,
            "ownership_sha256": marker_hash,
            "status_sha256": failure.status_sha256,
            "failure_manifest_sha256": failure.manifest_sha256,
        }
    if any(not _parquet_identity_is_stable(identity) for identity in identities):
        raise ValueError("Retry parent raw evidence changed during observation")
    return proof
