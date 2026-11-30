"""Read-only reconstruction of a late failed attempt's raw safety evidence."""

import hashlib
import io
from pathlib import Path
from typing import cast

from pacd_sim.audit.writer import event_schema
from pacd_sim.comparison import ComparisonInputs, PlannedAttempt
from pacd_sim.metrics.attempt_safety import reconstructed_safety
from pacd_sim.reproducibility.attempt_evidence import OwnedRun, TerminalEvidence
from pacd_sim.reproducibility.canonical import canonical_json_bytes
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
    _validate_document_shapes,
    _validate_materialized_table,
    _validate_raw_row_semantics,
    _validate_raw_strings,
)
from pacd_sim.reproducibility.manifest import semantic_events_hash
from pacd_sim.reproducibility.paths import path_has_symlink_or_reparse


class FailedAuditUnavailable(ValueError):
    """A bounded reason that the partial safety view cannot release facts."""


def reconstruct_failed_audit(
    run: OwnedRun, attempt: PlannedAttempt, terminal: TerminalEvidence, workspace: Path, repo: Path
) -> dict[str, object]:
    """Match the plan, failed manifest, original raw peers and full reconstructed event ordering."""
    if terminal.status not in {"TIMED_OUT", "FAILED"} or terminal.manifest_sha256 is None:
        raise FailedAuditUnavailable("no_failed_manifest")
    repo = _resolve_repository(workspace, repo)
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
    peers = {}
    identities = [identity for _, _, identity in files.values()]
    for name in ("raw/events.jsonl", "raw/events.parquet"):
        path = run.final / name
        if path_has_symlink_or_reparse(path):
            raise FailedAuditUnavailable("failed_raw_indirect")
        with path.open("rb") as handle:
            identity = _opened_parquet_identity(path, handle)
            if identity.size > _MAX_RAW_ARTIFACT_BYTES:
                raise FailedAuditUnavailable("failed_raw_bounds_invalid")
            data = handle.read(identity.size + 1)
            if len(data) != identity.size or not _parquet_identity_is_stable(identity, handle):
                raise FailedAuditUnavailable("failed_raw_changed")
            identities.append(identity)
        if hashlib.sha256(data).hexdigest() != encoded_hashes[name]:
            raise FailedAuditUnavailable("failed_raw_digest_mismatch")
        peers[name] = data
    expected = _expected_event_rows(config, attempt.seed)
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
    _validate_raw_row_semantics(manifest, config, rows, expected, schema, errors)
    if errors or semantic_events_hash(rows) != manifest["raw_semantic_hash"]:
        raise FailedAuditUnavailable("failed_raw_replay_mismatch")
    if any(not _parquet_identity_is_stable(identity) for identity in identities):
        raise FailedAuditUnavailable("terminal_evidence_changed")
    return reconstructed_safety(
        rows,
        {
            "scope": "late_failed_manifest_and_reconstructed_raw",
            "run_id": run.run_id,
            "failure_status_sha256": terminal.status_sha256,
            "failure_manifest_sha256": terminal.manifest_sha256,
            "jsonl_sha256": encoded_hashes["raw/events.jsonl"],
            "parquet_sha256": encoded_hashes["raw/events.parquet"],
            "raw_semantic_sha256": manifest["raw_semantic_hash"],
            "raw_row_count": len(rows),
        },
    )
