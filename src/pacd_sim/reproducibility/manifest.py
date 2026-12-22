"""Canonical hashing and manifest construction for diagnostic run artifacts."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self, cast

import pyarrow.parquet as pq
from pydantic import ConfigDict, Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from pacd_sim.constants import (
    CALIBRATION_FIELD_BYTES,
    EVIDENCE_LABEL,
    MISSION_FIELD_BYTES,
    PROCESS_FIELD_BYTES,
    SCHEMA_VERSION,
    SENSING_EVIDENCE_FIELD_BYTES,
)
from pacd_sim.metrics.process_sample import PreterminalProcess
from pacd_sim.metrics.worker_resources import WorkerResources
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.episode_provenance import ManifestRegistryIdentity
from pacd_sim.reproducibility.fixture_scope import FixtureScope
from pacd_sim.reproducibility.metric_definition import MetricDefinitionIdentity
from pacd_sim.reproducibility.paths import assert_write_path
from pacd_sim.schema import (
    ConditionContract,
    DiagnosticRecord,
    DraftExperimentalCharter,
    EnrolledUnitValidation,
    NonemptyText,
    RunModeBinding,
    RunSeedIdentity,
    Sha256Digest,
    Signed64Count,
    StableId,
    StrictFrozenModel,
)


class ConfigurationHashes(StrictFrozenModel):
    """Canonical digests for the five entries of the configuration hash object."""

    aggregate: Sha256Digest
    scenario: Sha256Digest
    safety_policy: Sha256Digest
    baseline_definition: Sha256Digest
    metric_definition: Sha256Digest


class ArtifactHashes(StrictFrozenModel):
    """The completed v1 run's fixed artifact allowlist, keyed by relative wire path."""

    model_config = ConfigDict(serialize_by_alias=True)

    label: Sha256Digest = Field(alias="NON_REPORTABLE_DIAGNOSTIC")
    configuration: Sha256Digest = Field(alias="canonical_config.json")
    summary_csv: Sha256Digest = Field(alias="derived/episode_summary.csv")
    summary_parquet: Sha256Digest = Field(alias="derived/episode_summary.parquet")
    run_log: Sha256Digest = Field(alias="logs/run.log")
    events_jsonl: Sha256Digest = Field(alias="raw/events.jsonl")
    events_parquet: Sha256Digest = Field(alias="raw/events.parquet")
    seeds: Sha256Digest = Field(alias="seed_registry.json")
    status: Sha256Digest = Field(alias="status.json")


class RunLimitations(StrictFrozenModel):
    """Versioned categorical limits bound to one completed diagnostic's provenance."""

    model_config = ConfigDict(revalidate_instances="always")

    profile: Literal["diagnostic_v1"]
    run_id: StableId
    config_hash: Sha256Digest
    fixture: Literal["scripted_identity", "guarded_dependency"]
    verification: Literal["local_cooperative_binding_only"]
    model: Literal["synthetic_identity_state_only", "binary_dependency_availability_only"]
    missingness: Literal["mission_availability_unobserved", "outside_guarded_horizon_unobserved"]

    @model_validator(mode="after")
    def _require_matching_categories(self) -> Self:
        guarded = self.fixture == "guarded_dependency"
        binary_model = self.model == "binary_dependency_availability_only"
        bounded_horizon = self.missingness == "outside_guarded_horizon_unobserved"
        if binary_model != guarded or bounded_horizon != guarded:
            raise ValueError("Run limitation categories must describe the same governed fixture")
        return self

    @classmethod
    def for_run(cls, run_id: str, config_hash: str, *, guarded: bool) -> Self:
        return cls(
            profile="diagnostic_v1",
            run_id=run_id,
            config_hash=config_hash,
            fixture="guarded_dependency" if guarded else "scripted_identity",
            verification="local_cooperative_binding_only",
            model="binary_dependency_availability_only"
            if guarded
            else "synthetic_identity_state_only",
            missingness="outside_guarded_horizon_unobserved"
            if guarded
            else "mission_availability_unobserved",
        )


class RunManifest(DiagnosticRecord):
    """Typed v1 manifest. A failure can amend an already-built manifest."""

    run_id: StableId
    experimental_charter: DraftExperimentalCharter | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    metric_dictionary: MetricDefinitionIdentity | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    unit_validation_link: EnrolledUnitValidation | SkipJsonSchema[None] = Field(
        default=None, validate_default=False, exclude_if=lambda value: value is None
    )
    fixture_scope: FixtureScope | SkipJsonSchema[None] = Field(
        default=None, validate_default=False, exclude_if=lambda value: value is None
    )
    mode_binding: RunModeBinding | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    registry_identity: ManifestRegistryIdentity | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    limitations: RunLimitations | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    preterminal_process_sha256: Sha256Digest | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    worker_resources: WorkerResources | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    seed: Signed64Count
    started_at: str
    seed_identity: RunSeedIdentity | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    ended_at: str
    completion_status: Literal["COMPLETED", "FAILED"]
    failure_type: StableId | None = Field(default=None, exclude_if=lambda value: value is None)
    reportable: Literal[False]
    code_commit: (
        Annotated[str, Field(pattern=r"^[a-f0-9]{40}$", max_length=40)] | Literal["UNAVAILABLE"]
    )
    dirty_state: bool
    producer_commit: (
        Annotated[str, Field(pattern=r"^[a-f0-9]{40}$", max_length=40)] | SkipJsonSchema[None]
    ) = Field(
        default_factory=lambda: None, validate_default=False, exclude_if=lambda value: value is None
    )
    python_version: StableId
    lockfile_hash: Sha256Digest | Literal["UNAVAILABLE"]
    os_class: StableId
    cpu_worker_count: Annotated[int, Field(ge=1)]
    protocol_version: NonemptyText
    config_hash_start: Sha256Digest
    config_hash_end: Sha256Digest
    configuration_hashes: ConfigurationHashes
    seed_registry_hash: Sha256Digest
    baseline_definition_hash: Sha256Digest
    metric_definition_hash: Sha256Digest
    raw_semantic_hash: Sha256Digest
    summary_semantic_hash: Sha256Digest
    test_status: Literal["NOT_RUN"]
    artifact_hashes: ArtifactHashes

    @field_validator("reportable", mode="before")
    @classmethod
    def _diagnostic_only(cls, value: object) -> Literal[False]:
        if value is not False:
            raise ValueError("Diagnostic manifests require reportable=false")
        return False

    @field_validator("preterminal_process_sha256", mode="before")
    @classmethod
    def _require_process_digest_when_enrolled(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit the process digest for profiles without an early sample")
        return value

    @field_validator("producer_commit", mode="before")
    @classmethod
    def _require_present_producer_sha(cls, value: object) -> object:
        if value is None:
            raise ValueError("producer_commit must be omitted or a canonical Git commit")
        return value

    @model_validator(mode="after")
    def _bind_manifest_fields(self) -> Self:
        if "fixture_scope" in self.model_fields_set:
            if not isinstance(self.fixture_scope, FixtureScope):
                raise ValueError("Manifest scope requires its typed episode limitations")
            scope = FixtureScope.model_validate(self.fixture_scope)
            if (
                scope.run_id,
                scope.config_sha256,
                scope.raw_semantic_sha256,
                scope.scenario_sha256,
                scope.condition_sha256,
            ) != (
                self.run_id,
                self.config_hash_start,
                self.raw_semantic_hash,
                self.configuration_hashes.scenario,
                self.baseline_definition_hash,
            ):
                raise ValueError("Manifest scope differs from its observed source identities")
        if "unit_validation_link" in self.model_fields_set:
            if not isinstance(self.unit_validation_link, EnrolledUnitValidation):
                raise ValueError("Manifest unit validation requires its typed prospective link")
            link = EnrolledUnitValidation.model_validate(self.unit_validation_link)
            if not self.run_id.endswith("-" + link.invocation_id):
                raise ValueError("Unit validation link differs from original invocation")
        if "mode_binding" in self.model_fields_set:
            if not isinstance(self.mode_binding, RunModeBinding) or not isinstance(
                self.mode_binding.contract, ConditionContract
            ):
                raise ValueError("Manifest comparison mode must retain its typed binding")
            mode = RunModeBinding.model_validate(self.mode_binding)
            if (
                mode.contract.definition_sha256 != self.baseline_definition_hash
                or not self.run_id.endswith("-" + mode.invocation_id)
            ):
                raise ValueError("Manifest mode must bind the enrolled condition and invocation")
        if "seed_identity" in self.model_fields_set:
            if not isinstance(self.seed_identity, RunSeedIdentity):
                raise ValueError("A manifest seed identity must be a typed development allocation")
            allocated = RunSeedIdentity.model_validate(self.seed_identity)
            if (
                allocated.selected_seed != self.seed
                or allocated.registry_sha256 != self.seed_registry_hash
            ):
                raise ValueError(
                    "Seed identity differs from the selected seed or governed registry"
                )
        if "registry_identity" in self.model_fields_set:
            if not isinstance(self.registry_identity, ManifestRegistryIdentity):
                raise ValueError("Manifest registries must retain a typed versioned identity")
            bound = ManifestRegistryIdentity.model_validate(self.registry_identity)
            if bound.scenario_sha256 != self.configuration_hashes.scenario:
                raise ValueError("Manifest registries must bind the observed scenario")
        if "metric_dictionary" in self.model_fields_set:
            if not isinstance(self.metric_dictionary, MetricDefinitionIdentity):
                raise ValueError("Manifest metric dictionary must be a typed definition")
            definition = MetricDefinitionIdentity.model_validate(self.metric_dictionary)
            if definition.metric_input_sha256 != self.metric_definition_hash:
                raise ValueError("Metric dictionary input differs from the governed metric input")
        if "experimental_charter" in self.model_fields_set:
            if not isinstance(self.experimental_charter, DraftExperimentalCharter):
                raise ValueError("Manifest charter must be a typed reference when present")
            DraftExperimentalCharter.model_validate(self.experimental_charter)
        if "worker_resources" in self.model_fields_set:
            if not isinstance(self.worker_resources, WorkerResources):
                raise ValueError("Manifest worker resources must be a typed record when present")
            resources = WorkerResources.model_validate(self.worker_resources)
            if resources != self.worker_resources:
                raise ValueError("Manifest worker decisions must retain their validated types")
            if resources.run_id != self.run_id or resources.config_sha256 != self.config_hash_start:
                raise ValueError(
                    "Worker resource measurements must bind the same run and configuration"
                )
        if self.limitations is not None or "limitations" in self.model_fields_set:
            if not isinstance(self.limitations, RunLimitations):
                raise ValueError("Manifest limitations must be a typed record when present")
            # Pydantic can pass an existing parent directly to this validator. model_copy
            # permits unchecked replacements, so validate the child on that path too.
            limits = RunLimitations.model_validate(self.limitations)
            if limits.run_id != self.run_id or limits.config_hash != self.config_hash_start:
                raise ValueError("Manifest limitations must bind the same run and configuration")
        if self.producer_commit is not None and (
            self.producer_commit != self.code_commit or self.dirty_state
        ):
            raise ValueError("Producer commit requires the same clean code revision")
        if self.completion_status == "FAILED":
            if not self.failure_type:
                raise ValueError("A failed manifest must identify its failure type")
        elif "failure_type" in self.model_fields_set:
            raise ValueError("A completed manifest cannot declare a failure type")
        started = datetime.fromisoformat(self.started_at)
        ended = datetime.fromisoformat(self.ended_at)
        if started.utcoffset() is None or ended.utcoffset() is None or ended < started:
            raise ValueError("Manifest start and end times must be zoned and ordered")
        if (
            self.config_hash_start != self.configuration_hashes.aggregate
            or self.config_hash_end != self.config_hash_start
            or self.baseline_definition_hash != self.configuration_hashes.baseline_definition
            or self.metric_definition_hash != self.configuration_hashes.metric_definition
        ):
            raise ValueError("Manifest configuration hash bindings disagree")
        return self


_VOLATILE_KEYS = frozenset(
    {
        "artifact_path",
        "created_at",
        "duration_seconds",
        "ended_at",
        "host_path",
        "path",
        "run_dir",
        "run_directory",
        "run_id",
        "started_at",
        "timestamp",
        "wall_time",
    }
)
_INTEGER_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)$")
_FLOAT_RE = re.compile(r"^-?(?:(?:0|[1-9][0-9]*)\.[0-9]+|(?:0|[1-9][0-9]*)[eE][+-]?[0-9]+)$")
_SUMMARY_INTEGER_FIELDS = frozenset(
    {
        "seed",
        "event_count",
        "observation_count",
        "evidence_count",
        "state_update_count",
        "hypothesis_count",
        "candidate_action_count",
        "approved_action_count",
        "escalated_action_count",
        "prohibited_action_count",
        "simulated_execution_count",
        "verified_execution_count",
        "benign_negative_control_count",
        "prohibited_execution_count",
        "initial_approved_count",
        "initial_escalated_count",
        "initial_prohibited_count",
        "review_approved_count",
        "review_denied_count",
        "review_expired_count",
        "pending_at_horizon_count",
        "verification_failed_count",
        "verification_unobserved_count",
        "rollback_attempt_count",
        "rollback_restored_count",
        "rollback_failed_count",
        "execution_without_rollback_count",
        "benign_case_count",
    }
)

# Each independently decoded retained JSON document or embedded payload uses
# depth 1 at its own root. An enclosing event-record field is not charged again
# after its payload was independently decoded and checked against this limit.
MAX_RETAINED_PAYLOAD_DEPTH = 64


def validate_retained_json_text_depth(text: str, *, source: str) -> None:
    """Reject JSON syntax whose container nesting exceeds the retained-data limit.

    The scan is iterative and string-aware, so deeply nested hostile syntax is
    rejected before it reaches CPython's recursive JSON decoder. Full syntax
    validation remains the responsibility of the decoder that follows.
    """

    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > MAX_RETAINED_PAYLOAD_DEPTH:
                raise ValueError(
                    f"Excessively nested JSON/payload in {source}: documented maximum depth "
                    f"{MAX_RETAINED_PAYLOAD_DEPTH} exceeded"
                )
        elif character in "]}" and depth:
            depth -= 1


def validate_retained_value_depth(value: object, *, source: str) -> None:
    """Iteratively enforce the retained-data depth limit on decoded values."""

    stack: list[tuple[object, int]] = [(value, 0)]
    while stack:
        item, parent_depth = stack.pop()
        if isinstance(item, Mapping):
            depth = parent_depth + 1
            if depth > MAX_RETAINED_PAYLOAD_DEPTH:
                raise ValueError(
                    f"Excessively nested JSON/payload in {source}: documented maximum depth "
                    f"{MAX_RETAINED_PAYLOAD_DEPTH} exceeded"
                )
            stack.extend((child, depth) for child in item.values())
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)):
            depth = parent_depth + 1
            if depth > MAX_RETAINED_PAYLOAD_DEPTH:
                raise ValueError(
                    f"Excessively nested JSON/payload in {source}: documented maximum depth "
                    f"{MAX_RETAINED_PAYLOAD_DEPTH} exceeded"
                )
            stack.extend((child, depth) for child in item)


def sha256_file(path: Path | str) -> str:
    """Stream a file into SHA-256 without loading a potentially large artifact."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_canonical_json(
    path: Path | str,
    value: object,
    *,
    workspace_root: Path | str,
) -> Path:
    """Create (never overwrite) a confined canonical JSON file."""
    target = assert_write_path(path, workspace_root)
    with target.open("xb") as handle:
        handle.write(canonical_json_bytes(value))
    return target


def _reject_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key is prohibited: {key}")
        result[key] = value
    return result


def _reject_nonfinite_json(value: str) -> None:
    raise ValueError(f"JSON NaN or infinity is prohibited: {value}")


def strict_json_loads(text: str, *, source: str) -> object:
    """Decode strict, depth-bounded JSON.

    ``MAX_RETAINED_PAYLOAD_DEPTH`` is the one documented container-depth limit
    for retained documents, JSONL records, and embedded payloads.
    """

    validate_retained_json_text_depth(text, source=source)
    try:
        value = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite_json,
        )
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in {source}: {error}") from error
    except RecursionError as error:
        raise ValueError(f"Excessively nested JSON in {source}") from error
    validate_retained_value_depth(value, source=source)
    return value


def _normalize_semantic(value: object, *, key: str | None = None) -> object:
    if key is not None and (key in _VOLATILE_KEYS or key.endswith("_path")):
        return None
    if isinstance(value, Mapping):
        normalized: dict[str, object] = {}
        for raw_key, item in value.items():
            item_key = str(raw_key)
            if item_key in _VOLATILE_KEYS or item_key.endswith("_path"):
                continue
            normalized[item_key] = _normalize_semantic(item, key=item_key)
        return normalized
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_normalize_semantic(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Semantic records may not contain NaN or infinity")
        return 0.0 if value == 0.0 else value
    return value


def _load_bounded_json(text: str, *, source: str) -> object:
    """Decode JSON only after iterative syntax-depth preflight."""

    validate_retained_json_text_depth(text, source=source)
    try:
        value = json.loads(text)
    except RecursionError as error:
        raise ValueError(f"Excessively nested JSON/payload in {source}") from error
    validate_retained_value_depth(value, source=source)
    return value


def _decode_payload(record: Mapping[str, object]) -> dict[str, object]:
    decoded = dict(record)
    payload = decoded.get("payload_json")
    if isinstance(payload, str):
        parsed = _load_bounded_json(payload, source="semantic payload_json")
        decoded["payload_json"] = parsed
    if (
        decoded.get("raw_event_format") == "episode_process_v1"
        and decoded.get("event_type") == "manifest"
        and isinstance(decoded.get("payload_json"), dict)
    ):
        fields = dict(cast(dict[str, object], decoded["payload_json"]))
        observation = PreterminalProcess.from_wire(fields.get("process_observation"))
        fields["process_observation"] = observation.comparison_contract()
        decoded["payload_json"] = fields
    return decoded


def _bounded_csv_fields(columns: list[str], values: list[str]) -> bool:
    cells = dict(zip(columns, values, strict=True))
    for name, value in cells.items():
        limit = 1024
        if (name, cells.get("summary_format")) == (
            "mission_measurements_json",
            "episode_mission_v1",
        ):
            limit = MISSION_FIELD_BYTES
        elif (name, cells.get("summary_format")) == (
            "sensing_evidence_json",
            "episode_sensing_evidence_v1",
        ):
            limit = SENSING_EVIDENCE_FIELD_BYTES
        elif (name, cells.get("summary_format")) == ("calibration_json", "episode_calibration_v1"):
            limit = CALIBRATION_FIELD_BYTES
        elif (name, cells.get("summary_format")) == (
            "operational_burden_json",
            "episode_process_v1",
        ):
            limit = PROCESS_FIELD_BYTES
        if len(value.encode("utf-8")) > limit:
            return False
    return True


def _records_from_path(path: Path) -> list[dict[str, object]]:
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        parquet_rows = cast(list[dict[object, object]], pq.read_table(path).to_pylist())
        return [{str(key): value for key, value in row.items()} for row in parquet_rows]
    if suffix == ".jsonl":
        jsonl_rows: list[dict[str, object]] = []
        with path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                value = strict_json_loads(
                    line,
                    source=f"{path.name} row {line_number}",
                )
                if not isinstance(value, dict):
                    raise ValueError(f"JSONL row {line_number} is not an object")
                jsonl_rows.append({str(key): item for key, item in value.items()})
        return jsonl_rows
    if suffix == ".csv":
        with path.open("r", encoding="utf-8", newline="") as handle:
            try:
                reader = csv.reader(handle, strict=True)
                header = next(reader, [])
                if len(header) != len(set(header)) or "" in header:
                    raise ValueError("Summary CSV contains duplicate or empty column names")
                result: list[dict[str, object]] = []
                for values in reader:
                    if not values:
                        continue
                    if len(values) != len(header):
                        raise ValueError("Summary CSV row width differs from its header")
                    if "summary_format" in header and (
                        result or not _bounded_csv_fields(header, values)
                    ):
                        raise ValueError("Identified summary CSV requires one bounded row")
                    result.append(
                        {k: _coerce_csv_scalar(k, v) for k, v in zip(header, values, strict=True)}
                    )
                return result
            except csv.Error as error:
                raise ValueError("Malformed summary CSV") from error
    if suffix == ".json":
        value = _load_bounded_json(
            path.read_text(encoding="utf-8"),
            source=path.name,
        )
        if isinstance(value, dict):
            return [{str(key): item for key, item in value.items()}]
        if isinstance(value, list) and all(isinstance(item, dict) for item in value):
            return [{str(key): item_value for key, item_value in item.items()} for item in value]
        raise ValueError("JSON semantic source must be an object or list of objects")
    raise ValueError(f"Unsupported semantic-record format: {path.suffix}")


def _coerce_csv_scalar(field_name: str, value: str | None) -> object:
    if value is None or value == "":
        return ""
    if field_name in _SUMMARY_INTEGER_FIELDS and _INTEGER_RE.fullmatch(value):
        return int(value)
    if field_name in _SUMMARY_INTEGER_FIELDS and _FLOAT_RE.fullmatch(value):
        return float(value)
    return value


def semantic_records_hash(
    records: Path | str | Iterable[Mapping[str, object]],
    *,
    sort_fields: tuple[str, ...] = ("sequence",),
) -> str:
    """Hash records after excluding wall-clock, run-id, and path metadata."""
    try:
        if isinstance(records, (str, Path)):
            loaded = _records_from_path(Path(records))
        else:
            loaded = [dict(record) for record in records]
        if raw_episode_id(loaded) is not None:
            # The verified occurrence is physical provenance, like its parent run ID.
            for row in loaded:
                del row["episode_id"]
        decoded = [_decode_payload(record) for record in loaded]
        for index, record in enumerate(decoded, start=1):
            for field, value in record.items():
                validate_retained_value_depth(
                    value,
                    source=f"semantic record {index} field {field}",
                )
        if sort_fields and all(all(field in row for field in sort_fields) for row in decoded):
            decoded.sort(key=lambda row: tuple(row[field] for field in sort_fields))
        normalized = [_normalize_semantic(record) for record in decoded]
        return canonical_sha256(normalized)
    except RecursionError as error:
        raise ValueError("Excessively nested retained data reached semantic hashing") from error


def semantic_events_hash(events: Path | str | Iterable[Mapping[str, object]]) -> str:
    """Return the normalized raw-event hash used for same-seed replay."""
    return semantic_records_hash(events, sort_fields=("sequence",))


def read_episode_csv(
    path: Path, expected_columns: Sequence[str] | None = None
) -> dict[str, object]:
    """Decode one bounded summary peer without losing duplicated columns or extra cells."""
    with path.open("rb") as stream:
        contents = stream.read(65537)
    if len(contents) > 65536:
        raise ValueError("Episode summary CSV exceeds the 64 KiB limit")
    try:
        reader = csv.reader(io.StringIO(contents.decode("utf-8"), newline=""), strict=True)
        columns = next(reader, [])
        values = next(reader, [])
        if (
            not columns
            or len(columns) != len(set(columns))
            or "" in columns
            or len(values) != len(columns)
            or next(reader, None) is not None
            or (expected_columns is not None and list(expected_columns) != columns)
        ):
            raise ValueError("Episode summary CSV columns or row shape differ from its schema")
        if not _bounded_csv_fields(columns, values):
            raise ValueError("Episode summary CSV scalar exceeds the bounded size")
        return {k: _coerce_csv_scalar(k, v) for k, v in zip(columns, values, strict=True)}
    except csv.Error as error:
        raise ValueError("Malformed episode summary CSV") from error


def occurrence_episode_id(run_id: str) -> str:
    """The current invocation produces exactly one episode."""
    return canonical_sha256({"format": "pacd-run-episode-v1", "run_id": run_id, "episode_index": 0})


def raw_episode_id(rows: Sequence[Mapping[str, object]]) -> str | None:
    """Validate the one occurrence before projecting it out of semantic replay."""
    if not any(row.get("raw_event_format") == "episode_occurrence_v1" for row in rows):
        return None
    run_id = rows[0].get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("Episode occurrence requires an enclosing run")
    episode_id = occurrence_episode_id(run_id)
    seen: set[int] = set()
    for row in rows:
        position = row.get("sequence")
        if (
            row.get("raw_event_format") != "episode_occurrence_v1"
            or row.get("run_id") != run_id
            or row.get("episode_id") != episode_id
            or type(position) is not int
            or position <= 0
            or position in seen
        ):
            raise ValueError("Mixed or invalid raw episode occurrence or position")
        seen.add(position)
    return episode_id


def native_summary_preimage(row: Mapping[str, object]) -> dict[str, object]:
    fields = dict(row)
    fields.pop("summary_semantic_hash", None)
    if fields.get("summary_format") == "episode_process_v1":
        burden = strict_json_loads(str(fields["operational_burden_json"]), source="sampled burden")
        if not isinstance(burden, dict):
            raise ValueError("Sampled burden requires the native process observation")
        observation = PreterminalProcess.from_wire(burden.get("process_observation"))
        if burden.get("process_observation_sha256") != canonical_sha256(observation):
            raise ValueError("Process observation differs from its occurrence digest")
        fields["operational_burden_json"] = {
            **{
                k: v
                for k, v in burden.items()
                if k not in ("process_observation", "process_observation_sha256")
            },
            "process_observation": observation.comparison_contract(),
        }
    if fields.get("summary_format") in (
        "episode_accounting_v1",
        "episode_execution_v1",
        "episode_controls_v1",
        "episode_burden_v1",
        "episode_mission_v1",
        "episode_process_v1",
        "episode_calibration_v1",
        "episode_sensing_evidence_v1",
    ):
        run_id = fields.pop("run_id", None)
        if not isinstance(run_id, str) or fields.pop("episode_id", None) != occurrence_episode_id(
            run_id
        ):
            raise ValueError("Episode occurrence does not identify its original run")
    return fields


def semantic_summary_hash(summary: Path | str | Iterable[Mapping[str, object]]) -> str:
    """Check a versioned row's self-digest and return the normalized summary identity."""
    if isinstance(summary, (Path, str)):
        path = Path(summary)
        rows: list[Mapping[str, object]] = list(_records_from_path(path))
    else:
        rows = list(summary)
    if any(
        row.get("summary_format")
        in (
            "episode_identity_v1",
            "episode_accounting_v1",
            "episode_execution_v1",
            "episode_controls_v1",
            "episode_burden_v1",
            "episode_mission_v1",
            "episode_process_v1",
            "episode_calibration_v1",
            "episode_sensing_evidence_v1",
        )
        for row in rows
    ):
        if len(rows) != 1:
            raise ValueError("The identified summary requires exactly one episode")
        row = rows[0]
        digest = canonical_sha256([native_summary_preimage(row)])
        if row.get("summary_semantic_hash") != digest:
            raise ValueError("The retained summary semantic hash differs from its row")
        return digest
    return semantic_records_hash(rows, sort_fields=())


def collect_artifact_hashes(run_dir: Path | str, relative_paths: Iterable[str]) -> dict[str, str]:
    """Hash an explicit artifact allowlist in stable relative-path order."""
    root = Path(run_dir).resolve(strict=True)
    hashes: dict[str, str] = {}
    for relative_name in sorted(set(relative_paths)):
        relative = Path(relative_name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Artifact path is not relative and confined: {relative_name}")
        artifact = (root / relative).resolve(strict=True)
        try:
            artifact.relative_to(root)
        except ValueError as error:
            raise ValueError(f"Artifact escapes run directory: {relative_name}") from error
        if not artifact.is_file():
            raise ValueError(f"Artifact is not a regular file: {relative_name}")
        hashes[relative.as_posix()] = sha256_file(artifact)
    return hashes


def build_manifest(
    *,
    run_id: str,
    seed: int,
    started_at: str,
    ended_at: str,
    completion_status: str,
    code_commit: str,
    dirty_state: bool,
    python_version: str,
    lockfile_hash: str,
    os_class: str,
    cpu_worker_count: int,
    protocol_version: str,
    config_hash_start: str,
    config_hash_end: str,
    scenario_hash: str,
    safety_policy_hash: str,
    seed_registry_hash: str,
    baseline_definition_hash: str,
    metric_definition_hash: str,
    raw_semantic_hash: str,
    summary_semantic_hash: str,
    artifact_hashes: Mapping[str, str],
    test_status: str = "NOT_RUN",
    producer_commit: str | None = None,
    limitations: RunLimitations | None = None,
    worker_resources: WorkerResources | None = None,
    preterminal_process_sha256: str | None = None,
    experimental_charter: DraftExperimentalCharter | None = None,
    metric_dictionary: MetricDefinitionIdentity | None = None,
    registry_identity: ManifestRegistryIdentity | None = None,
    mode_binding: RunModeBinding | None = None,
    unit_validation_link: EnrolledUnitValidation | None = None,
    fixture_scope: FixtureScope | None = None,
    seed_identity: RunSeedIdentity | None = None,
) -> dict[str, object]:
    """Build the manifest data structure without performing any write."""
    return RunManifest.model_validate(
        {
            "evidence_label": EVIDENCE_LABEL,
            "schema_version": SCHEMA_VERSION,
            "run_id": run_id,
            "seed": seed,
            "started_at": started_at,
            "ended_at": ended_at,
            "completion_status": completion_status,
            "reportable": False,
            "code_commit": code_commit,
            **({"producer_commit": producer_commit} if producer_commit is not None else {}),
            **({"limitations": limitations} if limitations is not None else {}),
            **(
                {"preterminal_process_sha256": preterminal_process_sha256}
                if preterminal_process_sha256 is not None
                else {}
            ),
            **({"worker_resources": worker_resources} if worker_resources is not None else {}),
            **({"metric_dictionary": metric_dictionary} if metric_dictionary is not None else {}),
            **({"registry_identity": registry_identity} if registry_identity is not None else {}),
            **({"mode_binding": mode_binding} if mode_binding is not None else {}),
            **({"fixture_scope": fixture_scope} if fixture_scope is not None else {}),
            **(
                {"unit_validation_link": unit_validation_link}
                if unit_validation_link is not None
                else {}
            ),
            **({"seed_identity": seed_identity} if seed_identity is not None else {}),
            **(
                {"experimental_charter": experimental_charter}
                if experimental_charter is not None
                else {}
            ),
            "dirty_state": dirty_state,
            "python_version": python_version,
            "lockfile_hash": lockfile_hash,
            "os_class": os_class,
            "cpu_worker_count": cpu_worker_count,
            "protocol_version": protocol_version,
            "config_hash_start": config_hash_start,
            "config_hash_end": config_hash_end,
            "configuration_hashes": {
                "aggregate": config_hash_start,
                "scenario": scenario_hash,
                "safety_policy": safety_policy_hash,
                "baseline_definition": baseline_definition_hash,
                "metric_definition": metric_definition_hash,
            },
            "seed_registry_hash": seed_registry_hash,
            "baseline_definition_hash": baseline_definition_hash,
            "metric_definition_hash": metric_definition_hash,
            "raw_semantic_hash": raw_semantic_hash,
            "summary_semantic_hash": summary_semantic_hash,
            "test_status": test_status,
            "artifact_hashes": artifact_hashes,
        }
    ).model_dump(by_alias=True)


def write_manifest(
    run_dir: Path | str,
    manifest: Mapping[str, object],
    *,
    workspace_root: Path | str,
) -> Path:
    """Write a new manifest with mandatory diagnostic labeling."""
    record = RunManifest.model_validate(manifest)
    return write_canonical_json(
        Path(run_dir) / "manifest.json", record, workspace_root=workspace_root
    )


def write_sha256s(
    run_dir: Path | str,
    hashes: Mapping[str, str],
    *,
    workspace_root: Path | str,
) -> Path:
    """Create the conventional checksum list with a diagnostic-label header."""
    target = assert_write_path(Path(run_dir) / "SHA256SUMS.txt", workspace_root)
    encoded = checksum_index_bytes(hashes)
    with target.open("xb") as handle:
        handle.write(encoded)
    return target


def checksum_index_bytes(hashes: Mapping[str, str]) -> bytes:
    """Canonical physical checksum index retained before the final manifest write."""
    lines = [f"# evidence_label={EVIDENCE_LABEL}"]
    for relative_name, digest in sorted(hashes.items()):
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"Invalid SHA-256 digest for {relative_name}")
        relative = Path(relative_name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Unsafe checksum path: {relative_name}")
        lines.append(f"{digest}  {relative.as_posix()}")
    return ("\n".join(lines) + "\n").encode("utf-8")
