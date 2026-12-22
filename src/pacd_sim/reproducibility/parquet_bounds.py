"""Shared physical identity and bounded Parquet checks for local retained evidence."""

from __future__ import annotations

import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from pacd_sim.reproducibility.paths import path_has_symlink_or_reparse
from pacd_sim.schema import MAX_AUDIT_PAYLOAD_BYTES

_MAX_RAW_ARTIFACT_BYTES = 64 * 1024 * 1024
_MAX_PARQUET_METADATA_BYTES = 2 * 1024 * 1024
_MAX_PARQUET_ROW_GROUPS = 128
_MAX_PARQUET_COLUMN_CHUNKS = 4096
_MAX_PARQUET_THRIFT_STRING_BYTES = 1024 * 1024
_MAX_PARQUET_THRIFT_CONTAINER_ITEMS = 8192
_MAX_RAW_LINE_BYTES = 128 * 1024
_MAX_RAW_IDENTIFIER_BYTES = 500


@dataclass(frozen=True)
class _StableParquetIdentity:
    """Opened-file identity binding one table and digest to one path."""

    path: Path
    device: int
    inode: int
    size: int
    mtime_ns: int
    link_count: int

    def stat_tuple(self) -> tuple[int, int, int, int, int]:
        return (self.device, self.inode, self.size, self.mtime_ns, self.link_count)


def _opened_parquet_identity(path: Path, handle: BinaryIO) -> _StableParquetIdentity:
    before = path.stat(follow_symlinks=False)
    opened = os.fstat(handle.fileno())
    before_tuple = (
        before.st_dev,
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
        before.st_nlink,
    )
    opened_tuple = (
        opened.st_dev,
        opened.st_ino,
        opened.st_size,
        opened.st_mtime_ns,
        opened.st_nlink,
    )
    if (
        path_has_symlink_or_reparse(path)
        or not stat.S_ISREG(before.st_mode)
        or not stat.S_ISREG(opened.st_mode)
        or before.st_nlink != 1
        or before_tuple != opened_tuple
    ):
        raise ValueError("Parquet path is not a stable, singly linked regular file")
    return _StableParquetIdentity(
        path=path,
        device=opened.st_dev,
        inode=opened.st_ino,
        size=opened.st_size,
        mtime_ns=opened.st_mtime_ns,
        link_count=opened.st_nlink,
    )


def _parquet_identity_is_stable(
    identity: _StableParquetIdentity,
    handle: BinaryIO | None = None,
) -> bool:
    try:
        path_stat = identity.path.stat(follow_symlinks=False)
        if path_has_symlink_or_reparse(identity.path) or identity.stat_tuple() != (
            path_stat.st_dev,
            path_stat.st_ino,
            path_stat.st_size,
            path_stat.st_mtime_ns,
            path_stat.st_nlink,
        ):
            return False
        if handle is not None:
            opened = os.fstat(handle.fileno())
            if identity.stat_tuple() != (
                opened.st_dev,
                opened.st_ino,
                opened.st_size,
                opened.st_mtime_ns,
                opened.st_nlink,
            ):
                return False
    except OSError:
        return False
    return True


def _preflight_parquet_file(
    source: BinaryIO,
    *,
    artifact_name: str,
    expected_schema: pa.Schema,
    expected_row_count: int,
    decoded_size_limit: int,
    errors: list[str],
) -> tuple[Any | None, int]:
    """Open only Parquet metadata and reject unbounded or inexact structures."""
    try:
        starting_error_count = len(errors)
        parquet_file = pq.ParquetFile(
            source,
            thrift_string_size_limit=_MAX_PARQUET_THRIFT_STRING_BYTES,
            thrift_container_size_limit=_MAX_PARQUET_THRIFT_CONTAINER_ITEMS,
        )
        metadata = parquet_file.metadata
        if not parquet_file.schema_arrow.equals(expected_schema, check_metadata=True):
            errors.append(f"{artifact_name} schema is not exact")
        if metadata.num_rows != expected_row_count:
            if artifact_name == "Raw Parquet":
                errors.append(
                    "Raw event count does not match the independently reconstructed "
                    "diagnostic chain"
                )
            else:
                errors.append(
                    f"{artifact_name} row count is not exactly {expected_row_count}: "
                    f"{metadata.num_rows}"
                )
        if metadata.num_columns != len(expected_schema):
            errors.append(f"{artifact_name} column metadata count is not exact")
        if not 1 <= metadata.num_row_groups <= min(_MAX_PARQUET_ROW_GROUPS, expected_row_count):
            errors.append(f"{artifact_name} row-group metadata exceeds the bounded limit")
        serialized_size = metadata.serialized_size
        if serialized_size < 0 or serialized_size > _MAX_PARQUET_METADATA_BYTES:
            errors.append(f"{artifact_name} footer metadata exceeds the bounded limit")
        if len(errors) != starting_error_count:
            return parquet_file, 0

        decoded_column_bytes = 0
        column_chunks = 0
        row_group_rows = 0
        for row_group_index in range(metadata.num_row_groups):
            row_group = metadata.row_group(row_group_index)
            row_group_rows += row_group.num_rows
            if row_group.num_rows <= 0 or row_group.num_rows > expected_row_count:
                errors.append(f"{artifact_name} row-group row count is invalid")
            if row_group.num_columns != len(expected_schema):
                errors.append(f"{artifact_name} row-group column count is not exact")
                continue
            if row_group.total_byte_size < 0 or row_group.total_byte_size > decoded_size_limit:
                errors.append(f"{artifact_name} row-group decoded size exceeds the bounded limit")
            for column_index in range(row_group.num_columns):
                column_chunks += 1
                if column_chunks > _MAX_PARQUET_COLUMN_CHUNKS:
                    errors.append(f"{artifact_name} column metadata exceeds the bounded limit")
                    break
                column = row_group.column(column_index)
                decoded_size = column.total_uncompressed_size
                encoded_size = column.total_compressed_size
                if decoded_size < 0 or encoded_size < 0:
                    errors.append(f"{artifact_name} column metadata contains an invalid size")
                    continue
                if column.num_values != row_group.num_rows:
                    errors.append(f"{artifact_name} column value count is not exact")
                decoded_column_bytes += decoded_size
                if decoded_column_bytes > decoded_size_limit:
                    errors.append(f"{artifact_name} decoded column data exceeds the bounded cap")
                    break
        if row_group_rows != metadata.num_rows:
            errors.append(f"{artifact_name} row-group totals do not match its row count")
        return parquet_file, decoded_column_bytes
    except (
        IndexError,
        MemoryError,
        OSError,
        OverflowError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as error:
        errors.append(f"Could not preflight {artifact_name}: {error}")
        return None, 0


def _validate_materialized_table(
    table: pa.Table,
    *,
    artifact_name: str,
    expected_schema: pa.Schema,
    expected_row_count: int,
    decoded_size_limit: int,
    errors: list[str],
) -> None:
    """Validate the bounded table before exposing it to any verifier consumer."""
    if not table.schema.equals(expected_schema, check_metadata=True):
        errors.append(f"Materialized {artifact_name} schema is not exact")
    if table.num_rows != expected_row_count:
        errors.append(f"Materialized {artifact_name} row count is not exact")
    if table.nbytes > decoded_size_limit:
        errors.append(f"Materialized {artifact_name} exceeds the decoded-size cap")


def _validate_string_bounds(
    table: pa.Table,
    *,
    artifact_name: str,
    field_limits: Mapping[str, int],
    errors: list[str],
) -> None:
    """Enforce Arrow-buffer UTF-8 bounds before rows reach Python consumers."""
    try:
        for field_name, byte_limit in field_limits.items():
            column = table[field_name]
            if column.null_count:
                errors.append(f"{artifact_name} field {field_name} contains a null value")
                continue
            maximum = pc.max(pc.binary_length(column)).as_py()
            if not isinstance(maximum, int) or maximum > byte_limit:
                errors.append(f"{artifact_name} field {field_name} exceeds its bounded UTF-8 limit")
    except (
        IndexError,
        KeyError,
        MemoryError,
        OverflowError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as error:
        errors.append(f"Could not validate {artifact_name} string bounds: {error}")


def _validate_raw_strings(raw_table: pa.Table, raw_schema: pa.Schema, errors: list[str]) -> None:
    _validate_string_bounds(
        raw_table,
        artifact_name="Raw Parquet",
        field_limits={
            "evidence_label": _MAX_RAW_IDENTIFIER_BYTES,
            "schema_version": _MAX_RAW_IDENTIFIER_BYTES,
            "run_id": _MAX_RAW_IDENTIFIER_BYTES,
            "event_type": _MAX_RAW_IDENTIFIER_BYTES,
            "entity_id": _MAX_RAW_IDENTIFIER_BYTES,
            "action_id": _MAX_RAW_IDENTIFIER_BYTES,
            "disposition": _MAX_RAW_IDENTIFIER_BYTES,
            "outcome": _MAX_RAW_IDENTIFIER_BYTES,
            "config_hash": _MAX_RAW_IDENTIFIER_BYTES,
            "payload_json": MAX_AUDIT_PAYLOAD_BYTES,
            **(
                {
                    "raw_event_format": len(raw_schema.metadata[b"raw_event_format"]),
                    "configuration_hash": 64,
                    "created_at": 32,
                }
                if "raw_event_format" in raw_schema.names
                else {}
            ),
            **({"source_module": 64} if "source_module" in raw_schema.names else {}),
            **({"episode_id": 64} if "episode_id" in raw_schema.names else {}),
            **(
                {"scenario_id": 64, "condition_id": 64, "policy_version": 256, "code_commit": 40}
                if "scenario_id" in raw_schema.names
                else {}
            ),
        },
        errors=errors,
    )
