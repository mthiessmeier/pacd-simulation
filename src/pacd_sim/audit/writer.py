"""Append-only diagnostic audit output with a fixed raw-event schema."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Final, Literal, Self, TextIO, get_args

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import ConfigDict, Field, field_validator, model_validator

from pacd_sim.audit.attribution import EVENT_SOURCES, SourceModule
from pacd_sim.constants import (
    DEFINITION_EVENT_FORMATS,
    EVIDENCE_LABEL,
    SCHEMA_VERSION,
    RawEventFormat,
)
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import (
    occurrence_episode_id,
    validate_retained_json_text_depth,
)
from pacd_sim.reproducibility.paths import assert_write_path
from pacd_sim.schema import (
    MAX_AUDIT_PAYLOAD_BYTES,
    CommitDigest,
    DiagnosticRecord,
    NonNegativeFloat,
    Sha256Digest,
    Signed64Count,
    StableId,
    StrictFrozenModel,
    validate_audit_text,
)

EventType = Literal[
    "run_started",
    "observation",
    "evidence",
    "state_update",
    "hypothesis",
    "baseline_decision",
    "defender_decision",
    "candidate_action",
    "safety_decision",
    "guarded_review",
    "simulated_execution",
    "verification",
    "mission_effect",
    "external_service_change",
    "external_credential_change",
    "sensor_opportunity",
    "audit",
    "manifest",
]
EVENT_TYPES: Final[frozenset[str]] = frozenset(get_args(EventType))


class AuditEvent(DiagnosticRecord):
    """One v1 raw row, identified within its run by the one-based sequence."""

    run_id: Annotated[str, Field(min_length=1, max_length=200)]
    sequence: Annotated[int, Field(ge=1, lt=2**63)]
    tick: NonNegativeFloat
    seed: Signed64Count
    event_type: EventType
    entity_id: str
    action_id: str
    disposition: str
    outcome: str
    config_hash: Sha256Digest
    payload_json: Annotated[str, Field(max_length=MAX_AUDIT_PAYLOAD_BYTES)]

    @field_validator("entity_id", "action_id", "disposition", "outcome")
    @classmethod
    def _bound_event_text(cls, value: str) -> str:
        return validate_audit_text(value)

    @field_validator("payload_json")
    @classmethod
    def _canonical_payload(cls, value: str) -> str:
        data = value.encode("utf-8")
        if len(data) > MAX_AUDIT_PAYLOAD_BYTES:
            raise ValueError("Audit payload exceeds the 64 KiB diagnostic cap")
        validate_retained_json_text_depth(value, source="audit payload_json")
        decoded = json.loads(value)
        if not isinstance(decoded, dict) or canonical_json_bytes(decoded) != data:
            raise ValueError("Audit payload must be a canonical JSON object")
        return value


def parse_event_created_at(value: str) -> datetime:
    """Require the writer's UTC ISO-8601 wire representation, including six fractional digits."""
    if len(value) != 32 or not value.endswith("+00:00"):
        raise ValueError("created_at must use UTC and six fractional digits")
    parsed = datetime.fromisoformat(value)
    if parsed.isoformat(timespec="microseconds") != value:
        raise ValueError("created_at must be a canonical UTC timestamp")
    return parsed


class _TimedAuditEvent(AuditEvent):
    """Common digest and emission time of opted-in raw formats."""

    model_config = ConfigDict(revalidate_instances="always")
    raw_event_format: str
    configuration_hash: Sha256Digest
    created_at: Annotated[str, Field(min_length=32, max_length=32)]

    @model_validator(mode="after")
    def _validate_provenance(self) -> Self:
        if self.configuration_hash != self.config_hash:
            raise ValueError("configuration_hash must equal config_hash")
        parse_event_created_at(self.created_at)
        return self


class ProvenanceAuditEvent(_TimedAuditEvent):
    raw_event_format: Literal["provenance_v1"]


class _SourcedAuditEvent(_TimedAuditEvent):
    source_module: SourceModule

    @model_validator(mode="after")
    def _permitted_emitter(self) -> Self:
        if self.source_module not in EVENT_SOURCES[self.event_type]:
            raise ValueError("source_module is not permitted for this event type")
        return self


class AttributedAuditEvent(_SourcedAuditEvent):
    raw_event_format: Literal["attributed_v1"]


class EventDefinitionBinding(StrictFrozenModel):
    """Run-wide content identities of the two named definitions and effective policy version."""

    model_config = ConfigDict(revalidate_instances="always")
    scenario_id: Sha256Digest
    condition_id: Sha256Digest
    policy_version: StableId
    code_commit: CommitDigest


class _DefinedAuditEvent(_SourcedAuditEvent):
    scenario_id: Sha256Digest
    condition_id: Sha256Digest
    policy_version: Annotated[str, Field(max_length=256)]
    code_commit: CommitDigest

    @model_validator(mode="after")
    def _bind_action_policy(self) -> Self:
        if bool(self.action_id) != bool(self.policy_version):
            raise ValueError("Action rows require their governing policy version")
        payload = json.loads(self.payload_json)
        decision = (
            payload if self.event_type == "safety_decision" else payload.get("policy_decision")
        )
        if decision is not None and (
            not isinstance(decision, dict) or decision.get("policy_version") != self.policy_version
        ):
            raise ValueError("Raw policy version differs from the retained decision")
        return self


class DefinitionAuditEvent(_DefinedAuditEvent):
    raw_event_format: Literal[
        "definition_ids_v1",
        "episode_ids_v1",
        "episode_accounting_v1",
        "episode_execution_v1",
        "episode_controls_v1",
        "episode_burden_v1",
        "episode_mission_v1",
        "episode_process_v1",
        "episode_calibration_v1",
        "episode_sensing_evidence_v1",
    ]


class OccurrenceAuditEvent(_DefinedAuditEvent):
    """Every row belongs to the single episode of its enclosing run."""

    raw_event_format: Literal["episode_occurrence_v1"]
    episode_id: Sha256Digest

    @model_validator(mode="after")
    def _bind_episode(self) -> Self:
        if self.episode_id != occurrence_episode_id(self.run_id):
            raise ValueError("Raw episode_id differs from the run occurrence")
        return self


EVENT_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        pa.field("evidence_label", pa.string(), nullable=False),
        pa.field("schema_version", pa.string(), nullable=False),
        pa.field("run_id", pa.string(), nullable=False),
        pa.field("sequence", pa.int64(), nullable=False),
        pa.field("tick", pa.float64(), nullable=False),
        pa.field("seed", pa.int64(), nullable=False),
        pa.field("event_type", pa.string(), nullable=False),
        pa.field("entity_id", pa.string(), nullable=False),
        pa.field("action_id", pa.string(), nullable=False),
        pa.field("disposition", pa.string(), nullable=False),
        pa.field("outcome", pa.string(), nullable=False),
        pa.field("config_hash", pa.string(), nullable=False),
        pa.field("payload_json", pa.string(), nullable=False),
    ],
    metadata={
        b"evidence_label": EVIDENCE_LABEL.encode("ascii"),
        b"schema_version": SCHEMA_VERSION.encode("ascii"),
    },
)


PROVENANCE_EVENT_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        *EVENT_SCHEMA,
        pa.field("raw_event_format", pa.string(), nullable=False),
        pa.field("configuration_hash", pa.string(), nullable=False),
        pa.field("created_at", pa.string(), nullable=False),
    ],
    metadata={**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"provenance_v1"},
)


ATTRIBUTED_EVENT_SCHEMA: Final[pa.Schema] = PROVENANCE_EVENT_SCHEMA.append(
    pa.field("source_module", pa.string(), nullable=False)
).with_metadata({**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"attributed_v1"})

DEFINITION_EVENT_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        *ATTRIBUTED_EVENT_SCHEMA,
        *(
            pa.field(name, pa.string(), nullable=False)
            for name in ("scenario_id", "condition_id", "policy_version", "code_commit")
        ),
    ],
    metadata={**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"definition_ids_v1"},
)


EPISODE_EVENT_SCHEMA: Final[pa.Schema] = DEFINITION_EVENT_SCHEMA.with_metadata(
    {**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_ids_v1"}
)
ACCOUNTING_EVENT_SCHEMA: Final[pa.Schema] = DEFINITION_EVENT_SCHEMA.with_metadata(
    {**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_accounting_v1"}
)
OCCURRENCE_EVENT_SCHEMA: Final[pa.Schema] = pa.schema(
    [*DEFINITION_EVENT_SCHEMA, pa.field("episode_id", pa.string(), nullable=False)],
    metadata={**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_occurrence_v1"},
)
EXECUTION_EVENT_SCHEMA: Final[pa.Schema] = DEFINITION_EVENT_SCHEMA.with_metadata(
    {**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_execution_v1"}
)
CONTROL_EVENT_SCHEMA: Final[pa.Schema] = DEFINITION_EVENT_SCHEMA.with_metadata(
    {**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_controls_v1"}
)
BURDEN_EVENT_SCHEMA: Final[pa.Schema] = DEFINITION_EVENT_SCHEMA.with_metadata(
    {**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_burden_v1"}
)


MISSION_EVENT_SCHEMA: Final[pa.Schema] = DEFINITION_EVENT_SCHEMA.with_metadata(
    {**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_mission_v1"}
)


PROCESS_EVENT_SCHEMA: Final[pa.Schema] = DEFINITION_EVENT_SCHEMA.with_metadata(
    {**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_process_v1"}
)


CALIBRATION_EVENT_SCHEMA: Final[pa.Schema] = DEFINITION_EVENT_SCHEMA.with_metadata(
    {**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_calibration_v1"}
)


SENSING_EVIDENCE_EVENT_SCHEMA: Final[pa.Schema] = DEFINITION_EVENT_SCHEMA.with_metadata(
    {**(EVENT_SCHEMA.metadata or {}), b"raw_event_format": b"episode_sensing_evidence_v1"}
)


def event_schema(raw_event_format: object) -> pa.Schema:
    if raw_event_format is None:
        return EVENT_SCHEMA
    if raw_event_format == "provenance_v1":
        return PROVENANCE_EVENT_SCHEMA
    if raw_event_format == "attributed_v1":
        return ATTRIBUTED_EVENT_SCHEMA
    if raw_event_format == "definition_ids_v1":
        return DEFINITION_EVENT_SCHEMA
    if raw_event_format == "episode_ids_v1":
        return EPISODE_EVENT_SCHEMA
    if raw_event_format == "episode_accounting_v1":
        return ACCOUNTING_EVENT_SCHEMA
    if raw_event_format == "episode_occurrence_v1":
        return OCCURRENCE_EVENT_SCHEMA
    if raw_event_format == "episode_execution_v1":
        return EXECUTION_EVENT_SCHEMA
    if raw_event_format == "episode_controls_v1":
        return CONTROL_EVENT_SCHEMA
    if raw_event_format == "episode_sensing_evidence_v1":
        return SENSING_EVIDENCE_EVENT_SCHEMA
    if raw_event_format == "episode_calibration_v1":
        return CALIBRATION_EVENT_SCHEMA
    if raw_event_format == "episode_process_v1":
        return PROCESS_EVENT_SCHEMA
    if raw_event_format == "episode_mission_v1":
        return MISSION_EVENT_SCHEMA
    if raw_event_format == "episode_burden_v1":
        return BURDEN_EVENT_SCHEMA
    raise ValueError("Unsupported raw_event_format")


class AuditWriter:
    """Write JSONL immediately and consolidate the same rows to fixed Parquet."""

    def __init__(
        self,
        run_dir: Path | str,
        run_id: str,
        config_hash: str,
        seed: int,
        *,
        workspace_root: Path | str,
        raw_event_format: RawEventFormat | None = None,
        definition_binding: EventDefinitionBinding | None = None,
    ) -> None:
        if not run_id or len(run_id) > 200:
            raise ValueError("run_id must contain 1-200 characters")
        if len(config_hash) != 64 or any(
            character not in "0123456789abcdef" for character in config_hash
        ):
            raise ValueError("config_hash must be a lowercase SHA-256 digest")
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**63:
            raise ValueError("seed must be a nonnegative signed 64-bit integer")

        self._schema = event_schema(raw_event_format)
        if (definition_binding is not None) != (raw_event_format in DEFINITION_EVENT_FORMATS):
            raise ValueError("The raw definition format requires its governed definition binding")
        self._definitions = (
            EventDefinitionBinding.model_validate(definition_binding)
            if definition_binding is not None
            else None
        )
        self._raw_event_format = raw_event_format
        self._workspace_root = Path(workspace_root)
        self._run_dir = assert_write_path(run_dir, workspace_root)
        raw_dir = assert_write_path(self._run_dir / "raw", workspace_root)
        raw_dir.mkdir(parents=False, exist_ok=False)
        self.jsonl_path = assert_write_path(raw_dir / "events.jsonl", workspace_root)
        self.parquet_path = assert_write_path(raw_dir / "events.parquet", workspace_root)
        self._jsonl: TextIO = self.jsonl_path.open("x", encoding="utf-8", newline="\n")
        self._run_id = run_id
        self._config_hash = config_hash
        self._seed = seed
        self._sequence = 0
        self._rows: list[dict[str, object]] = []
        self._closed = False

    @property
    def events(self) -> tuple[dict[str, object], ...]:
        """Return copies of rows emitted so far for diagnostics and tests."""
        return tuple(dict(row) for row in self._rows)

    def emit(
        self,
        event_type: str,
        *,
        tick: float,
        entity_id: str = "",
        action_id: str = "",
        disposition: str = "",
        outcome: str = "",
        payload: Mapping[str, object] | None = None,
        source_module: SourceModule | None = None,
    ) -> dict[str, object]:
        """Append one validated event to the human-readable raw stream."""
        if self._closed:
            raise RuntimeError("AuditWriter is closed")
        payload_dict = dict(payload or {})
        payload_text = canonical_json_bytes(payload_dict).decode("utf-8")
        fields: dict[str, object] = {
            "evidence_label": EVIDENCE_LABEL,
            "schema_version": SCHEMA_VERSION,
            "run_id": self._run_id,
            "sequence": self._sequence + 1,
            "tick": tick,
            "seed": self._seed,
            "event_type": event_type,
            "entity_id": entity_id,
            "action_id": action_id,
            "disposition": disposition,
            "outcome": outcome,
            "config_hash": self._config_hash,
            "payload_json": payload_text,
        }
        if self._raw_event_format is None:
            record = AuditEvent.model_validate(fields)
        else:
            fields.update(
                raw_event_format=self._raw_event_format,
                configuration_hash=self._config_hash,
                created_at=datetime.now(UTC).isoformat(timespec="microseconds"),
            )
            if self._definitions is not None:
                fields.update(
                    source_module=source_module,
                    scenario_id=self._definitions.scenario_id,
                    condition_id=self._definitions.condition_id,
                    code_commit=self._definitions.code_commit,
                    policy_version=self._definitions.policy_version if action_id else "",
                )
                if self._raw_event_format == "episode_occurrence_v1":
                    fields["episode_id"] = occurrence_episode_id(self._run_id)
                    record = OccurrenceAuditEvent.model_validate(fields)
                else:
                    record = DefinitionAuditEvent.model_validate(fields)
            elif self._raw_event_format == "attributed_v1":
                record = AttributedAuditEvent.model_validate(
                    dict(fields, source_module=source_module)
                )
            else:
                record = ProvenanceAuditEvent.model_validate(fields)
        row = record.model_dump()
        self._jsonl.write(canonical_json_bytes(row).decode("utf-8") + "\n")
        self._jsonl.flush()
        self._rows.append(row)
        self._sequence = record.sequence
        return dict(row)

    def close(self) -> tuple[Path, Path]:
        """Close JSONL and create the deterministic fixed-schema Parquet peer."""
        if self._closed:
            return self.jsonl_path, self.parquet_path
        self._jsonl.flush()
        self._jsonl.close()
        if self.parquet_path.exists():
            raise FileExistsError(f"Refusing to overwrite raw event artifact: {self.parquet_path}")
        table = pa.Table.from_pylist(self._rows, schema=self._schema)
        pq.write_table(
            table,
            self.parquet_path,
            compression="NONE",
            data_page_version="1.0",
            use_dictionary=False,
            write_statistics=False,
        )
        self._closed = True
        return self.jsonl_path, self.parquet_path

    def __enter__(self) -> AuditWriter:
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        if exc_type is None:
            self.close()
        elif not self._jsonl.closed:
            self._jsonl.flush()
            self._jsonl.close()
