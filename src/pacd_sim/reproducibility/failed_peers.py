"""Stable, bounded physical reads of a failed invocation's paired raw records."""

import hashlib
import io
from collections.abc import Mapping
from pathlib import Path

import pyarrow as pa

from pacd_sim.audit.writer import (
    AttributedAuditEvent,
    AuditEvent,
    DefinitionAuditEvent,
    OccurrenceAuditEvent,
    ProvenanceAuditEvent,
)
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.parquet_bounds import (
    _MAX_RAW_ARTIFACT_BYTES,
    _MAX_RAW_LINE_BYTES,
    _opened_parquet_identity,
    _parquet_identity_is_stable,
    _preflight_parquet_file,
    _StableParquetIdentity,
    _validate_materialized_table,
    _validate_raw_strings,
)
from pacd_sim.reproducibility.paths import path_has_symlink_or_reparse


class FailedAuditUnavailable(ValueError):
    """A bounded reason that the partial safety view cannot release facts."""


def retained_event_model(schema: pa.Schema) -> type[AuditEvent]:
    """Select the writer contract from the configured schema, never a row's own claim."""
    if "episode_id" in schema.names:
        return OccurrenceAuditEvent
    if "scenario_id" in schema.names:
        return DefinitionAuditEvent
    if "source_module" in schema.names:
        return AttributedAuditEvent
    if "created_at" in schema.names:
        return ProvenanceAuditEvent
    return AuditEvent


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


def read_failed_peers(
    root: Path, encoded_hashes: Mapping[str, str], identities: list[_StableParquetIdentity]
) -> dict[str, bytes]:
    """Verify both file digests and retain their identities through the caller's last check."""
    peers = {}
    for name in ("raw/events.jsonl", "raw/events.parquet"):
        data, identity = _bounded_file(root / name, _MAX_RAW_ARTIFACT_BYTES)
        identities.append(identity)
        if hashlib.sha256(data).hexdigest() != encoded_hashes[name]:
            raise FailedAuditUnavailable("failed_raw_digest_mismatch")
        peers[name] = data
    return peers


def decode_failed_peers(
    peers: Mapping[str, bytes], schema: pa.Schema, expected_count: int
) -> tuple[dict[str, object], ...]:
    """Check sizes, schema and exact row agreement before any semantic interpretation."""
    errors: list[str] = []
    # Each retained peer is read once through stable, bounded, singly-linked file checks.
    # Preflight the captured Parquet bytes before materializing or converting any records.
    source = io.BytesIO(peers["raw/events.parquet"])
    reader, _ = _preflight_parquet_file(
        source,
        artifact_name="Raw Parquet",
        expected_schema=schema,
        expected_row_count=expected_count,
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
        expected_row_count=expected_count,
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
    return rows
