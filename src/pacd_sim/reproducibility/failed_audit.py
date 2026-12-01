"""Read-only reconstruction of a late failed attempt's raw safety evidence."""

import hashlib
import io
import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import cast

from pacd_sim.audit.writer import event_schema
from pacd_sim.comparison import ComparisonInputs, PlannedAttempt
from pacd_sim.metrics.attempt_safety import reconstructed_safety, unresolved_safety
from pacd_sim.metrics.execution_outcomes import execution_outcomes
from pacd_sim.reproducibility.attempt_evidence import OwnedRun, TerminalEvidence
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.evidence_validation import (
    _MAX_RAW_ARTIFACT_BYTES,
    _MAX_RAW_LINE_BYTES,
    _expected_event_rows,
    _load_controlled_bundle,
    _opened_parquet_identity,
    _parquet_identity_is_stable,
    _preflight_parquet_file,
    _read_strict_object,
    _resolve_repository,
    _StableParquetIdentity,
    _validate_document_shapes,
    _validate_materialized_table,
    _validate_raw_row_semantics,
    _validate_raw_strings,
)
from pacd_sim.reproducibility.manifest import checksum_index_bytes, semantic_events_hash
from pacd_sim.reproducibility.paths import path_has_symlink_or_reparse
from pacd_sim.reproducibility.raw_prefix import CapturedPrefix, UnavailablePrefix
from pacd_sim.reproducibility.reportable import git_commit, git_is_dirty


class FailedAuditUnavailable(ValueError):
    """A bounded reason that the partial safety view cannot release facts."""


def reconstruct_failed_audit(
    run: OwnedRun,
    attempt: PlannedAttempt,
    terminal: TerminalEvidence,
    workspace: Path,
    repo: Path,
    *,
    include_execution_outcomes: bool = False,
    include_terminal_evidence: bool = False,
) -> dict[str, object]:
    """Match the plan, failed manifest, original raw peers and full reconstructed event ordering."""
    if terminal.status not in {"TIMED_OUT", "FAILED"}:
        raise FailedAuditUnavailable("no_terminal_failure")
    repo = _resolve_repository(workspace, repo)
    if terminal.manifest_sha256 is None:
        return _reconstruct_prefix(
            run,
            attempt,
            terminal,
            repo,
            include_execution_outcomes=include_execution_outcomes,
            include_terminal_evidence=include_terminal_evidence,
        )
    files = {
        name: _read_strict_object(run.final / name)
        for name in ("manifest.json", "canonical_config.json", "seed_registry.json", "status.json")
    }
    documents = {name: value for name, (value, _, _) in files.items()}
    if (
        files["status.json"][1] != terminal.status_sha256
        or files["manifest.json"][1] != terminal.manifest_sha256
    ):
        raise FailedAuditUnavailable("terminal_evidence_changed")
    manifest = documents["manifest.json"]
    config, registry, version, seeds = _load_controlled_bundle(repo, manifest)
    errors: list[str] = []
    _validate_document_shapes(
        run.final,
        documents,
        config,
        registry,
        version,
        seeds,
        repo,
        errors,
        failure_type=terminal.reason,
        failure_prefix=terminal.raw_prefix.model_dump()
        if terminal.raw_prefix is not None
        else None,
    )
    if errors or manifest["seed"] != attempt.seed:
        raise FailedAuditUnavailable("failed_manifest_inputs_invalid")
    if (
        ComparisonInputs.from_inputs(config, registry, cast(str, manifest["code_commit"]))
        != attempt.expected
    ):
        raise FailedAuditUnavailable("failed_plan_inputs_mismatch")
    encoded_hashes = cast(dict[str, str], manifest["artifact_hashes"])
    for name in ("canonical_config.json", "seed_registry.json"):
        if encoded_hashes[name] != files[name][1]:
            raise FailedAuditUnavailable("failed_input_digest_mismatch")
    if isinstance(terminal.raw_prefix, UnavailablePrefix):
        raise FailedAuditUnavailable("failed_manifest_prefix_conflict")
    if isinstance(terminal.raw_prefix, CapturedPrefix):
        extra = terminal.raw_prefix
        if datetime.fromisoformat(extra.captured_at) < datetime.fromisoformat(
            str(manifest["ended_at"])
        ):
            raise FailedAuditUnavailable("failed_manifest_prefix_conflict")
        if (
            extra.config_sha256,
            extra.registry_sha256,
            extra.jsonl_sha256,
            extra.parquet_sha256,
        ) != (
            files["canonical_config.json"][1],
            files["seed_registry.json"][1],
            encoded_hashes["raw/events.jsonl"],
            encoded_hashes["raw/events.parquet"],
        ):
            raise FailedAuditUnavailable("failed_manifest_prefix_conflict")
    index, index_identity = _bounded_file(run.final / "SHA256SUMS.txt", 65536)
    rows, raw_hash = _reconstruct_raw(
        run,
        config,
        attempt.seed,
        manifest,
        encoded_hashes,
        [index_identity, *(identity for _, _, identity in files.values())],
        prefix=False,
    )
    if raw_hash != manifest["raw_semantic_hash"]:
        raise FailedAuditUnavailable("failed_raw_replay_mismatch")
    # Failure retention amends only these two manifest fields. Recompute the earlier
    # document fingerprint to match it and both physical peers to the writer's index.
    original = dict(manifest)
    original.pop("failure_type")
    original["completion_status"] = "COMPLETED"
    if index != checksum_index_bytes(
        encoded_hashes | {"manifest.json": canonical_sha256(original)}
    ):
        raise FailedAuditUnavailable("failed_writer_index_mismatch")
    return reconstructed_safety(
        rows,
        {
            "scope": "late_failed_manifest_and_reconstructed_raw",
            "run_id": run.run_id,
            "failure_status_sha256": terminal.status_sha256,
            "failure_manifest_sha256": terminal.manifest_sha256,
            **(
                {"writer_checksum_index_sha256": hashlib.sha256(index).hexdigest()}
                if terminal.raw_prefix is not None
                else {}
            ),
            "jsonl_sha256": encoded_hashes["raw/events.jsonl"],
            "parquet_sha256": encoded_hashes["raw/events.parquet"],
            "raw_semantic_sha256": manifest["raw_semantic_hash"],
            "raw_row_count": len(rows),
        },
        execution_scenario=cast(dict[str, object], config["scenario"])
        if include_execution_outcomes
        else None,
        include_terminal_evidence=include_terminal_evidence,
    )


def _bounded_file(path: Path, limit: int) -> tuple[bytes, _StableParquetIdentity]:
    if path_has_symlink_or_reparse(path):
        raise FailedAuditUnavailable("failed_audit_file_indirect")
    with path.open("rb") as handle:
        identity = _opened_parquet_identity(path, handle)
        if identity.size > limit:
            raise FailedAuditUnavailable("failed_audit_size_invalid")
        data = handle.read(identity.size + 1)
        if len(data) != identity.size or not _parquet_identity_is_stable(identity, handle):
            raise FailedAuditUnavailable("failed_audit_file_changed")
    return data, identity


def _reconstruct_raw(
    run: OwnedRun,
    config: Mapping[str, object],
    seed: int,
    identity_fields: Mapping[str, object],
    encoded_hashes: Mapping[str, str],
    identities: list[_StableParquetIdentity],
    *,
    prefix: bool,
    terminal_error: dict[str, object] | None = None,
) -> tuple[tuple[dict[str, object], ...], str]:
    errors: list[str] = []
    peers = {}
    for name in ("raw/events.jsonl", "raw/events.parquet"):
        data, identity = _bounded_file(run.final / name, _MAX_RAW_ARTIFACT_BYTES)
        identities.append(identity)
        if hashlib.sha256(data).hexdigest() != encoded_hashes[name]:
            raise FailedAuditUnavailable("failed_raw_digest_mismatch")
        peers[name] = data
    expected = _expected_event_rows(config, seed)
    if prefix:
        count = peers["raw/events.jsonl"].count(b"\n")
        if not 0 < count <= len(expected):
            raise FailedAuditUnavailable("failed_prefix_length_invalid")
        expected = expected[:count]
    definition = cast(dict[str, object], config["metric_definition"])
    schema = event_schema(definition.get("raw_event_format"))
    # Each retained peer is read once through stable, bounded, singly-linked file checks.
    # Preflight the captured Parquet bytes before materializing or converting any records.
    source = io.BytesIO(peers["raw/events.parquet"])
    reader, _ = _preflight_parquet_file(
        source,
        artifact_name="Raw Parquet",
        expected_schema=schema,
        expected_row_count=len(expected),
        decoded_size_limit=_MAX_RAW_ARTIFACT_BYTES,
        errors=errors,
    )
    if errors or reader is None:
        raise FailedAuditUnavailable("failed_raw_schema_invalid")
    table = reader.read()
    _validate_materialized_table(
        table,
        artifact_name="Raw Parquet",
        expected_schema=schema,
        expected_row_count=len(expected),
        decoded_size_limit=_MAX_RAW_ARTIFACT_BYTES,
        errors=errors,
    )
    _validate_raw_strings(table, schema, errors)
    if errors:
        raise FailedAuditUnavailable("failed_raw_bounds_invalid")
    rows = tuple({str(k): v for k, v in row.items()} for row in table.to_pylist())
    stream = io.BytesIO(peers["raw/events.jsonl"])
    for row in rows:
        line = stream.readline(_MAX_RAW_LINE_BYTES + 1)
        wire = canonical_json_bytes(row)
        if len(line) > _MAX_RAW_LINE_BYTES or line not in (wire + b"\n", wire + b"\r\n"):
            raise FailedAuditUnavailable("failed_raw_peers_disagree")
    if stream.read(1):
        raise FailedAuditUnavailable("failed_raw_peers_disagree")
    _validate_raw_row_semantics(identity_fields, config, rows, expected, schema, errors)
    if errors:
        # A stopped worker may record an exception at the scheduled recovery call. Preserve
        # the original full-replay failure. Only the earlier rows can supply replayed outcomes.
        if terminal_error is None or not prefix:
            raise FailedAuditUnavailable("failed_raw_replay_mismatch")
        observed = _last_rollback_exception(rows[-1], expected[-1])
        if observed is None:
            raise FailedAuditUnavailable("failed_raw_replay_mismatch")
        # Check the final row envelope (including identities, source, tick and capture time)
        # and its narrow error payload. The exception itself remains a worker observation.
        observed_shape = expected[-1] | {"outcome": "rollback_failed", "payload": observed}
        envelope_errors: list[str] = []
        _validate_raw_row_semantics(
            identity_fields, config, rows, [*expected[:-1], observed_shape], schema, envelope_errors
        )
        if envelope_errors:
            raise FailedAuditUnavailable("failed_raw_replay_mismatch")
        terminal_error.update(
            kind="worker_reported_rollback_exception",
            sequence=rows[-1]["sequence"],
            tick=rows[-1]["tick"],
            audit_action_id=rows[-1]["action_id"],
            entity_id=rows[-1]["entity_id"],
            raw_row_sha256=canonical_sha256(rows[-1]),
            **observed,
        )
    raw_hash = semantic_events_hash(rows)
    if any(not _parquet_identity_is_stable(identity) for identity in identities):
        raise FailedAuditUnavailable("terminal_evidence_changed")
    return rows, raw_hash


def _last_rollback_exception(
    row: Mapping[str, object], scheduled: Mapping[str, object]
) -> dict[str, object] | None:
    if (scheduled.get("event_type"), scheduled.get("outcome")) != (
        "guarded_review",
        "rolled_back",
    ) or row.get("outcome") != "rollback_failed":
        return None
    payload = json.loads(str(row["payload_json"]))
    expected = cast(dict[str, object], scheduled["payload"])
    recovery = cast(dict[str, object], expected["rollback"])
    # A bounded Python exception type is recorded as text. It is never imported or executed.
    if not isinstance(payload, dict) or not isinstance(name := payload.get("error_type"), str):
        return None
    if not (0 < len(name) <= 128 and name.isascii() and name.isidentifier()):
        return None
    observation = {
        "error_type": name,
        "request_digest": expected["request_digest"],
        "execution_id": recovery["execution_id"],
        "exact_prestate_restored": False,
    }
    return (
        observation if canonical_json_bytes(payload) == canonical_json_bytes(observation) else None
    )


def _reconstruct_prefix(
    run: OwnedRun,
    attempt: PlannedAttempt,
    terminal: TerminalEvidence,
    repo: Path,
    *,
    include_execution_outcomes: bool,
    include_terminal_evidence: bool,
) -> dict[str, object]:
    record = terminal.raw_prefix
    if isinstance(record, UnavailablePrefix):
        raise FailedAuditUnavailable(record.reason)
    if not isinstance(record, CapturedPrefix):
        raise FailedAuditUnavailable("no_bound_failed_raw_audit")
    conf, conf_hash, conf_identity = _read_strict_object(run.final / "canonical_config.json")
    registry, registry_hash, registry_identity = _read_strict_object(
        run.final / "seed_registry.json"
    )
    if (conf_hash, registry_hash) != (record.config_sha256, record.registry_sha256):
        raise FailedAuditUnavailable("failed_input_digest_mismatch")
    roles = ("scenario", "safety_policy", "baseline_definition", "metric_definition")
    hashes = {role: canonical_sha256(conf[role]) for role in roles}
    controlled, seeds, _, allowed = _load_controlled_bundle(
        repo, {"configuration_hashes": hashes, "seed_registry_hash": registry_hash}
    )
    if (
        canonical_json_bytes(conf) != canonical_json_bytes(controlled)
        or canonical_json_bytes(registry) != canonical_json_bytes(seeds)
        or attempt.seed not in allowed
        or git_is_dirty(repo)
        or ComparisonInputs.from_inputs(controlled, seeds, git_commit(repo)) != attempt.expected
    ):
        raise FailedAuditUnavailable("failed_plan_inputs_mismatch")
    identity = {
        "run_id": run.run_id,
        "code_commit": attempt.expected.code_commit,
        "seed": attempt.seed,
        "started_at": run.started_at,
        "ended_at": record.captured_at,
    }
    hashes = {"raw/events.jsonl": record.jsonl_sha256, "raw/events.parquet": record.parquet_sha256}
    terminal_error: dict[str, object] = {}
    rows, raw_hash = _reconstruct_raw(
        run,
        controlled,
        attempt.seed,
        identity,
        hashes,
        [conf_identity, registry_identity],
        prefix=True,
        terminal_error=terminal_error
        if include_execution_outcomes and terminal.status == "FAILED"
        else None,
    )
    evidence: dict[str, object] = {
        "scope": "parent_retained_reconstructed_raw_prefix",
        "run_id": run.run_id,
        "failure_status_sha256": terminal.status_sha256,
        "ownership_sha256": record.ownership_sha256,
        "plan_sha256": record.plan_sha256,
        "captured_at": record.captured_at,
        "jsonl_sha256": record.jsonl_sha256,
        "parquet_sha256": record.parquet_sha256,
        "raw_semantic_sha256": raw_hash,
        "raw_row_count": len(rows),
    }
    if terminal_error:
        evidence.update(
            scope="parent_captured_worker_error_after_replayed_prefix",
            replayed_row_count=len(rows) - 1,
            replayed_prefix_semantic_sha256=semantic_events_hash(rows[:-1]),
        )
        verified = execution_outcomes(rows[:-1], evidence, prefix=True, rollback_enabled=True)
        # An exception report cannot establish the resulting simulated state. Preserve all
        # whole-episode and safety exclusions and expose its distinct source explicitly.
        return unresolved_safety("failed_raw_replay_mismatch") | {
            "execution_outcomes": {
                **verified,
                "scope": "replayed_prefix_with_worker_error",
                "worker_error": terminal_error,
                "rollback_effect_verified": False,
            }
        }
    return reconstructed_safety(
        rows,
        evidence,
        execution_scenario=cast(dict[str, object], controlled["scenario"])
        if include_execution_outcomes
        else None,
        include_terminal_evidence=include_terminal_evidence,
        prefix=True,
    )
