"""Strict, checkout-anchored validation of retained diagnostic evidence."""

from __future__ import annotations

import hashlib
import math
import os
import platform
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, BinaryIO, cast

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.audit.attribution import EVENT_SOURCES, SourceModule
from pacd_sim.audit.writer import (
    EVENT_TYPES,
    event_schema,
    parse_event_created_at,
)
from pacd_sim.comparison import condition_contract
from pacd_sim.configuration import CalibrationStudy, MissionModelStudy, ScenarioConfig
from pacd_sim.constants import (
    CALIBRATION_FIELD_BYTES,
    DEFAULT_METRIC_FILE,
    DEFAULT_SEED_FILE,
    DEVELOPMENT_SEED_FILES,
    DIAGNOSTIC_BASELINE_FILES,
    DIAGNOSTIC_COMPROMISE_THRESHOLD,
    DIAGNOSTIC_SCENARIO_FILES,
    EVIDENCE_LABEL,
    MATCHED_REVIEW_NAMES,
    METRIC_EVENT_FORMATS,
    MISSION_FIELD_BYTES,
    PROCESS_FIELD_BYTES,
    SCHEMA_VERSION,
    SENSING_EVIDENCE_FIELD_BYTES,
    diagnostic_pair_supported,
    policy_file_for_scenario,
)
from pacd_sim.defenders.base import DefenderContext
from pacd_sim.defenders.baselines.static import STATIC_REVIEW_VERSION
from pacd_sim.defenders.observations import BaselineObservation
from pacd_sim.defenders.pacd import corroboration
from pacd_sim.defenders.pacd.diagnostic import DiagnosticPACDDefender
from pacd_sim.engine.scheduler import DeterministicScheduler
from pacd_sim.environment.availability import continuity_transition, evaluate_availability
from pacd_sim.environment.model import EnvironmentState
from pacd_sim.evidence.context import MAX_AGE_TICKS, EvidenceReading, evidence_trace_with_readings
from pacd_sim.evidence.normalize import EvidenceItem, normalize_observation
from pacd_sim.execution.verification import expected_isolation
from pacd_sim.governance.governor import GovernanceContext, SafetyGovernor
from pacd_sim.harness.run import (
    ConfigurationError,
    _build_actions,
    _build_environment,
    _build_events,
    _build_policy,
    _load_seed_registry,
    _proposal_matches_candidate,
    _validate_loaded_configuration_bundle,
    _validate_metric_source,
    _validate_sensing_sources,
    load_yaml_config,
)
from pacd_sim.harness.static_review import (
    review_action,
    review_detector_options,
    sensor_reading,
    static_review_candidate,
)
from pacd_sim.hypotheses.update import BeliefState, update_beliefs
from pacd_sim.metrics.calibration import CalibrationEpisode, calibration_from_rows
from pacd_sim.metrics.mission_impact import (
    critical_outage,
    function_availability,
    mission_collateral,
    mission_loss,
)
from pacd_sim.metrics.mission_model_error import mission_model_sensitivity
from pacd_sim.metrics.mission_recovery import mission_recovery
from pacd_sim.metrics.native_mission import NativeMission, native_mission
from pacd_sim.metrics.process_sample import PreterminalProcess
from pacd_sim.metrics.profile_reliability import profile_reliability
from pacd_sim.metrics.sensing_episode import SensingEpisode, native_sensing
from pacd_sim.metrics.summarize import (
    ACCOUNTING_SUMMARY_SCHEMA,
    BURDEN_SUMMARY_SCHEMA,
    CALIBRATION_SUMMARY_SCHEMA,
    CONTROL_SUMMARY_SCHEMA,
    EXECUTION_SUMMARY_SCHEMA,
    IDENTIFIED_SUMMARY_SCHEMA,
    MISSION_SUMMARY_SCHEMA,
    PROCESS_SUMMARY_SCHEMA,
    SENSING_EVIDENCE_SUMMARY_SCHEMA,
    SUMMARY_SCHEMA,
)
from pacd_sim.metrics.user_service_friction import GuardedStatePoint, user_service_friction
from pacd_sim.metrics.worker_resources import WorkerResources, verified_worker_resources
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.episode_provenance import ManifestRegistryIdentity
from pacd_sim.reproducibility.guarded_review import (
    ExpectedReviewQueue,
    ReplayedMissionState,
    expected_availability,
    guarded_state_point,
)
from pacd_sim.reproducibility.manifest import (
    RunLimitations,
    sha256_file,
)
from pacd_sim.reproducibility.manifest import (
    strict_json_loads as strict_json_loads,
)
from pacd_sim.reproducibility.matched_review import ExpectedMatchedReview
from pacd_sim.reproducibility.metric_definition import MetricDefinitionIdentity
from pacd_sim.reproducibility.paths import path_has_symlink_or_reparse
from pacd_sim.reproducibility.reportable import git_commit, git_is_dirty
from pacd_sim.reproducibility.source_replay import expected_source_records
from pacd_sim.schema import (
    MAX_AUDIT_PAYLOAD_BYTES,
    EnrolledUnitValidation,
    PolicyDisposition,
    RunModeBinding,
)
from pacd_sim.state.snapshot import create_snapshot
from pacd_sim.telemetry.generator import DetectorProfile, Sensor, SyntheticTelemetryGenerator

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_RUN_ID_RE = re.compile(r"^diagnostic-(\d{8}T\d{6}\.\d{6}Z)-seed-([0-9]+)(?:-[0-9a-f]{32})?$")
_MAX_RETAINED_JSON_BYTES = 4 * 1024 * 1024
_MAX_RAW_ARTIFACT_BYTES = 64 * 1024 * 1024
_MAX_SUMMARY_ARTIFACT_BYTES = 4 * 1024 * 1024
_MAX_PARQUET_AGGREGATE_ENCODED_BYTES = 64 * 1024 * 1024
_MAX_PARQUET_AGGREGATE_DECODED_BYTES = 64 * 1024 * 1024
_MAX_PARQUET_METADATA_BYTES = 2 * 1024 * 1024
_MAX_PARQUET_ROW_GROUPS = 128
_MAX_PARQUET_COLUMN_CHUNKS = 4096
_MAX_PARQUET_THRIFT_STRING_BYTES = 1024 * 1024
_MAX_PARQUET_THRIFT_CONTAINER_ITEMS = 8192
_MAX_RAW_LINE_BYTES = 128 * 1024
_MAX_RAW_IDENTIFIER_BYTES = 500
_MAX_SUMMARY_STRING_BYTES = 1024
_ACTION_EVENT_TYPES = frozenset(
    {
        "candidate_action",
        "safety_decision",
        "guarded_review",
        "simulated_execution",
        "verification",
        "mission_effect",
        "audit",
    }
)
_CANONICAL_CONFIG_KEYS = frozenset(
    {
        "evidence_label",
        "schema_version",
        "protocol_version",
        "scenario",
        "safety_policy",
        "baseline_definition",
        "metric_definition",
    }
)
_SEED_REGISTRY_KEYS = frozenset({"evidence_label", "schema_version", "seeds"})
_STATUS_KEYS = frozenset(
    {"evidence_label", "schema_version", "completion_status", "reportable", "seed"}
)
_CONFIGURATION_HASH_KEYS = frozenset(
    {"aggregate", "scenario", "safety_policy", "baseline_definition", "metric_definition"}
)
_MANIFEST_KEYS = frozenset(
    {
        "evidence_label",
        "schema_version",
        "run_id",
        "seed",
        "started_at",
        "ended_at",
        "completion_status",
        "reportable",
        "code_commit",
        "dirty_state",
        "python_version",
        "lockfile_hash",
        "os_class",
        "cpu_worker_count",
        "protocol_version",
        "config_hash_start",
        "config_hash_end",
        "configuration_hashes",
        "seed_registry_hash",
        "baseline_definition_hash",
        "metric_definition_hash",
        "raw_semantic_hash",
        "summary_semantic_hash",
        "test_status",
        "artifact_hashes",
    }
)
_MANIFEST_ARTIFACTS = frozenset(
    {
        "NON_REPORTABLE_DIAGNOSTIC",
        "canonical_config.json",
        "derived/episode_summary.csv",
        "derived/episode_summary.parquet",
        "logs/run.log",
        "raw/events.jsonl",
        "raw/events.parquet",
        "seed_registry.json",
        "status.json",
    }
)


class _StrictDocumentError(ValueError):
    """Bounded parse failure that preserves the exact opened-file snapshot."""

    def __init__(
        self,
        message: str,
        *,
        digest: str,
        identity: _StableParquetIdentity,
    ) -> None:
        super().__init__(message)
        self.digest = digest
        self.identity = identity


def _read_strict_object(
    path: Path,
) -> tuple[dict[str, object], str, _StableParquetIdentity]:
    if path_has_symlink_or_reparse(path):
        raise ValueError(f"Retained JSON document path is indirect: {path.name}")
    before = path.stat(follow_symlinks=False)
    if (
        not stat.S_ISREG(before.st_mode)
        or before.st_nlink != 1
        or before.st_size > _MAX_RETAINED_JSON_BYTES
    ):
        raise ValueError(f"Retained JSON document is not bounded and singly linked: {path.name}")
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        before_identity = (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
            before.st_nlink,
        )
        if before_identity != (
            opened.st_dev,
            opened.st_ino,
            opened.st_size,
            opened.st_mtime_ns,
            opened.st_nlink,
        ):
            raise ValueError(f"Opened retained JSON identity differs: {path.name}")
        encoded = handle.read(_MAX_RETAINED_JSON_BYTES + 1)
        opened_after = os.fstat(handle.fileno())
    after = path.stat(follow_symlinks=False)
    if (
        len(encoded) > _MAX_RETAINED_JSON_BYTES
        or before_identity
        != (
            opened_after.st_dev,
            opened_after.st_ino,
            opened_after.st_size,
            opened_after.st_mtime_ns,
            opened_after.st_nlink,
        )
        or before_identity
        != (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_nlink,
        )
    ):
        raise ValueError(f"Retained JSON document changed during bounded read: {path.name}")
    identity = _StableParquetIdentity(
        path=path,
        device=before.st_dev,
        inode=before.st_ino,
        size=before.st_size,
        mtime_ns=before.st_mtime_ns,
        link_count=before.st_nlink,
    )
    digest = hashlib.sha256(encoded).hexdigest()
    try:
        text = encoded.decode("utf-8")
        value = strict_json_loads(text, source=path.name)
        if not isinstance(value, dict):
            raise ValueError(f"Expected a JSON object: {path.name}")
        result = {str(key): item for key, item in value.items()}
        if text.encode("utf-8") != canonical_json_bytes(result):
            raise ValueError(f"JSON document is not canonical: {path.name}")
    except (RecursionError, UnicodeError, ValueError) as error:
        raise _StrictDocumentError(
            str(error),
            digest=digest,
            identity=identity,
        ) from error
    return result, digest, identity


def _exact_keys(
    value: Mapping[str, object], expected: frozenset[str], name: str, errors: list[str]
) -> bool:
    actual = frozenset(value)
    if actual == expected:
        return True
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    errors.append(f"{name} keys are not exact: missing={missing}; extra={extra}")
    return False


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256_RE.fullmatch(value) is not None


def _resolve_repository(workspace: Path, repo_root: Path | str | None) -> Path:
    repo_parent = (workspace / "repo").resolve(strict=True)
    if repo_root is None:
        candidates = tuple(
            path
            for path in repo_parent.iterdir()
            if path.is_dir() and (path / "pyproject.toml").is_file() and (path / "configs").is_dir()
        )
        if len(candidates) != 1:
            raise ValueError(
                "Verifier could not identify exactly one controlled repository; pass repo_root"
            )
        repository = candidates[0]
    else:
        repository = Path(repo_root)
    if path_has_symlink_or_reparse(repository):
        raise ValueError("Verifier repository path contains a symlink or reparse point")
    repository = repository.resolve(strict=True)
    if repository.parent != repo_parent:
        raise ValueError(
            "Verifier repository must be a direct child of the designated workspace repo directory"
        )
    controlled_paths = (
        repository / ".git",
        repository / "uv.lock",
        repository / "configs" / "seeds" / "diagnostic_seeds.json",
        repository / "configs" / "metrics" / DEFAULT_METRIC_FILE,
    )
    for path in controlled_paths:
        if not path.exists() or path_has_symlink_or_reparse(path):
            raise ValueError(f"Controlled verifier input is absent or indirect: {path.name}")
    return repository


def _select_controlled_yaml(
    directory: Path, filenames: tuple[str, ...], digest: object, component: str
) -> tuple[str, dict[str, object]]:
    if not _is_sha256(digest):
        raise ValueError(f"Manifest configuration_hashes lacks a valid {component} digest")
    # The manifest selects by content. Only checkout-owned filenames may reach the loader.
    for filename in filenames:
        path = directory / filename
        try:
            path.lstat()
        except FileNotFoundError:
            # Later readers know additional fixture names absent from an older producer.
            continue
        fixture = load_yaml_config(path)
        if canonical_sha256(fixture) == digest:
            return filename, fixture
    raise ValueError(
        f"{component.capitalize()} digest does not match any fixture in the controlled repository"
    )


def _load_controlled_bundle(
    repository: Path,
    manifest: Mapping[str, object],
) -> tuple[dict[str, object], dict[str, object], str, tuple[int, ...]]:
    hashes = manifest.get("configuration_hashes")
    if not isinstance(hashes, dict):
        raise ValueError("Manifest configuration_hashes is missing or invalid")
    scenario_file, scenario = _select_controlled_yaml(
        repository / "configs" / "scenarios",
        DIAGNOSTIC_SCENARIO_FILES,
        hashes.get("scenario"),
        "scenario",
    )
    policy_path = repository / "configs" / "policies" / policy_file_for_scenario(scenario_file)
    policy = load_yaml_config(policy_path)
    directory = repository / "configs/seeds"
    seed_registry = _load_seed_registry(repository, directory / DEFAULT_SEED_FILE)
    seed_digest = manifest.get("seed_registry_hash")
    if seed_digest is not None and canonical_sha256(seed_registry) != seed_digest:
        for name in DEVELOPMENT_SEED_FILES:
            if not (directory / name).is_file():
                continue
            selected = _load_seed_registry(repository, directory / name)
            if canonical_sha256(selected) == seed_digest:
                seed_registry = selected
                break
        else:
            raise ValueError("Seed registry digest differs from all governed allocations")
    defender_file, baseline = _select_controlled_yaml(
        repository / "configs" / "defenders",
        DIAGNOSTIC_BASELINE_FILES,
        hashes.get("baseline_definition"),
        "baseline_definition",
    )
    if not diagnostic_pair_supported(scenario_file, defender_file):
        raise ValueError("Selected scenario and defender do not form a governed pair")
    _validate_sensing_sources(
        repository,
        repository / "configs/scenarios" / scenario_file,
        policy_path,
        repository / "configs/defenders" / defender_file,
        scenario,
        baseline,
    )
    metric_dir = repository / "configs" / "metrics"
    metric_file, metrics = _select_controlled_yaml(
        metric_dir,
        (DEFAULT_METRIC_FILE, *METRIC_EVENT_FORMATS),
        hashes.get("metric_definition"),
        "metric_definition",
    )
    _validate_metric_source(repository, metric_dir / metric_file, metrics)
    protocol_version, seeds = _validate_loaded_configuration_bundle(
        scenario,
        policy,
        seed_registry,
        baseline,
        metrics,
    )
    canonical_config: dict[str, object] = {
        "evidence_label": EVIDENCE_LABEL,
        "schema_version": SCHEMA_VERSION,
        "protocol_version": protocol_version,
        "scenario": scenario,
        "safety_policy": policy,
        "baseline_definition": baseline,
        "metric_definition": metrics,
    }
    return canonical_config, seed_registry, protocol_version, seeds


def _validate_document_shapes(
    root: Path,
    documents: Mapping[str, dict[str, object]],
    expected_config: dict[str, object],
    expected_seeds: dict[str, object],
    protocol_version: str,
    registered_seeds: tuple[int, ...],
    repository: Path,
    errors: list[str],
    *,
    failure_type: str | None = None,
    failure_prefix: Mapping[str, object] | None = None,
) -> None:
    canonical_config = documents["canonical_config.json"]
    seed_registry = documents["seed_registry.json"]
    status = documents["status.json"]
    manifest = documents["manifest.json"]
    scenario = cast(dict[str, object], expected_config["scenario"])
    sensing = "sensing_operator" in scenario
    _exact_keys(canonical_config, _CANONICAL_CONFIG_KEYS, "canonical_config.json", errors)
    allocated = "stream" in expected_seeds
    _exact_keys(
        seed_registry,
        _SEED_REGISTRY_KEYS | ({"stream"} if allocated else set()),
        "seed_registry.json",
        errors,
    )
    status_keys = _STATUS_KEYS | ({"error_type"} if failure_type else set())
    if failure_prefix is not None:
        status_keys = status_keys | {"raw_prefix"}
    _exact_keys(status, status_keys, "status.json", errors)
    manifest_keys = _MANIFEST_KEYS | {"producer_commit"} if sensing else _MANIFEST_KEYS
    if "unit_validation_link" in manifest:
        manifest_keys = manifest_keys | {"unit_validation_link"}
        try:
            EnrolledUnitValidation.model_validate(manifest["unit_validation_link"])
        except ValueError:
            errors.append("Malformed prospective unit validation link")
    if failure_type is not None:
        manifest_keys = manifest_keys | {"failure_type"}
    if allocated:
        manifest_keys = manifest_keys | {"seed_identity"}
        expected_identity = {
            **cast(dict[str, object], expected_seeds["stream"]),
            "selected_seed": manifest.get("seed"),
            "registry_sha256": canonical_sha256(expected_seeds),
        }
        if manifest.get("seed_identity") != expected_identity:
            errors.append("Manifest seed allocation differs from the controlled registry")
    if "limitations_profile" in scenario:
        manifest_keys = manifest_keys | {"limitations"}
    governed_metrics = cast(dict[str, object], expected_config["metric_definition"])
    if "scope_profile" in governed_metrics:
        manifest_keys = manifest_keys | {"fixture_scope"}
    if "comparison_profile" in governed_metrics:
        manifest_keys = manifest_keys | {"mode_binding"}
        try:
            binding = RunModeBinding.model_validate(manifest.get("mode_binding"))
        except ValueError:
            errors.append("Malformed native mode binding")
        else:
            if binding.contract != condition_contract(expected_config):
                errors.append("Manifest mode contract differs from the governed condition")
    if "registry_profile" in governed_metrics:
        manifest_keys = manifest_keys | {"registry_identity"}
        if (
            manifest.get("registry_identity")
            != ManifestRegistryIdentity.bind(scenario).model_dump()
        ):
            errors.append("Manifest registries do not match their controlled scenario definitions")
    if "metric_dictionary" in governed_metrics:
        manifest_keys = manifest_keys | {"metric_dictionary"}
        expected_definition = MetricDefinitionIdentity.from_config(governed_metrics)
        if manifest.get("metric_dictionary") != expected_definition.model_dump(mode="json"):
            errors.append("Metric dictionary or calculation rules differ from verified inputs")
    if governed_metrics.get("raw_event_format") == "episode_process_v1":
        manifest_keys = manifest_keys | {"preterminal_process_sha256"}
    if "resource_profile" in governed_metrics:
        manifest_keys = manifest_keys | {"worker_resources"}
    if "experimental_charter" in governed_metrics:
        manifest_keys = manifest_keys | {"experimental_charter"}
        if manifest.get("experimental_charter") != governed_metrics["experimental_charter"]:
            errors.append(
                "Manifest experimental charter differs from the controlled draft identity"
            )
    _exact_keys(manifest, manifest_keys, "manifest.json", errors)

    if canonical_config != expected_config:
        errors.append("Retained canonical configuration does not match the controlled repository")
    if seed_registry != expected_seeds:
        errors.append("Retained seed registry does not match the controlled repository")

    manifest_seed = manifest.get("seed")
    if not _is_integer(manifest_seed) or manifest_seed not in registered_seeds:
        errors.append("Manifest seed is not a controlled registered seed")
    terminal = "FAILED" if failure_type is not None else "COMPLETED"
    if status != {
        "evidence_label": EVIDENCE_LABEL,
        "schema_version": SCHEMA_VERSION,
        "completion_status": terminal,
        "reportable": False,
        "seed": manifest_seed,
        **({"error_type": failure_type} if failure_type is not None else {}),
        **({"raw_prefix": failure_prefix} if failure_prefix is not None else {}),
    }:
        errors.append(
            f"status.json does not match the exact {terminal.lower()} diagnostic contract"
        )

    configuration_hashes = manifest.get("configuration_hashes")
    if not isinstance(configuration_hashes, dict):
        errors.append("Manifest configuration_hashes is missing or invalid")
        configuration_hashes = {}
    else:
        _exact_keys(
            configuration_hashes,
            _CONFIGURATION_HASH_KEYS,
            "manifest.configuration_hashes",
            errors,
        )
    artifact_hashes = manifest.get("artifact_hashes")
    if not isinstance(artifact_hashes, dict):
        errors.append("Manifest artifact_hashes is missing or invalid")
    else:
        if frozenset(str(key) for key in artifact_hashes) != _MANIFEST_ARTIFACTS:
            errors.append("Manifest artifact_hashes keys are not the exact artifact allowlist")
        if any(not _is_sha256(value) for value in artifact_hashes.values()):
            errors.append("Manifest artifact_hashes contains an invalid digest")

    policy = cast(dict[str, object], expected_config["safety_policy"])
    baseline = cast(dict[str, object], expected_config["baseline_definition"])
    metrics = cast(dict[str, object], expected_config["metric_definition"])
    config_hash = canonical_sha256(expected_config)
    expected_hashes = {
        "aggregate": config_hash,
        "scenario": canonical_sha256(scenario),
        "safety_policy": canonical_sha256(policy),
        "baseline_definition": canonical_sha256(baseline),
        "metric_definition": canonical_sha256(metrics),
    }
    if configuration_hashes != expected_hashes:
        errors.append("Manifest configuration hashes do not match controlled repository inputs")
    expected_manifest_values: dict[str, object] = {
        "evidence_label": EVIDENCE_LABEL,
        "schema_version": SCHEMA_VERSION,
        "run_id": root.name,
        "completion_status": terminal,
        **({"failure_type": failure_type} if failure_type is not None else {}),
        "reportable": False,
        "protocol_version": protocol_version,
        "config_hash_start": config_hash,
        "config_hash_end": config_hash,
        "seed_registry_hash": canonical_sha256(expected_seeds),
        "baseline_definition_hash": expected_hashes["baseline_definition"],
        "metric_definition_hash": expected_hashes["metric_definition"],
        "python_version": platform.python_version(),
        "lockfile_hash": sha256_file(repository / "uv.lock"),
        "os_class": platform.system(),
        "cpu_worker_count": 1,
        "test_status": "NOT_RUN",
    }
    if "limitations_profile" in scenario:
        expected_manifest_values["limitations"] = RunLimitations.for_run(
            root.name, config_hash, guarded="guarded_review" in scenario
        ).model_dump()
    for key, expected in expected_manifest_values.items():
        if manifest.get(key) != expected:
            errors.append(f"Manifest provenance or identity mismatch: {key}")
    for digest_name in ("raw_semantic_hash", "summary_semantic_hash"):
        if not _is_sha256(manifest.get(digest_name)):
            errors.append(f"Manifest contains an invalid digest: {digest_name}")
    commit_value = manifest.get("code_commit")
    if sensing and manifest.get("producer_commit") != commit_value:
        errors.append("Manifest producer_commit does not match the sensing execution revision")
    if not isinstance(commit_value, str) or _COMMIT_RE.fullmatch(commit_value) is None:
        errors.append("Manifest code_commit is not a canonical Git commit")
    else:
        try:
            if commit_value != git_commit(repository):
                errors.append("Manifest code_commit does not match the controlled checkout")
        except (OSError, PermissionError, RuntimeError, ValueError) as error:
            errors.append(f"Could not establish controlled Git commit: {error}")
    dirty_value = manifest.get("dirty_state")
    if not isinstance(dirty_value, bool):
        errors.append("Manifest dirty_state must be a boolean")
    else:
        try:
            actual_dirty = git_is_dirty(repository)
            if dirty_value is not actual_dirty:
                errors.append("Manifest dirty_state does not match the controlled checkout")
            if dirty_value or actual_dirty:
                errors.append("Independent verification requires a clean controlled checkout")
        except (OSError, PermissionError, RuntimeError, ValueError) as error:
            errors.append(f"Could not establish controlled Git dirty state: {error}")
    timestamps: dict[str, datetime] = {}
    for timestamp_name in ("started_at", "ended_at"):
        timestamp = manifest.get(timestamp_name)
        if not isinstance(timestamp, str):
            errors.append(f"Manifest {timestamp_name} must be an ISO-8601 string")
            continue
        try:
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            errors.append(f"Manifest {timestamp_name} is not valid ISO-8601")
        else:
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                errors.append(f"Manifest {timestamp_name} must include a timezone")
            else:
                timestamps[timestamp_name] = parsed
    if set(timestamps) == {"started_at", "ended_at"}:
        elapsed = timestamps["ended_at"] - timestamps["started_at"]
        if elapsed.total_seconds() < 0 or elapsed.total_seconds() >= 300:
            errors.append("Manifest timestamps violate the bounded diagnostic runtime")
        run_id_match = _RUN_ID_RE.fullmatch(root.name)
        if run_id_match is None:
            errors.append("Run directory name does not match the canonical diagnostic run ID")
        else:
            run_timestamp_text, run_seed_text = run_id_match.groups()
            run_timestamp = datetime.strptime(run_timestamp_text, "%Y%m%dT%H%M%S.%fZ").replace(
                tzinfo=UTC
            )
            start_offset = (timestamps["started_at"] - run_timestamp).total_seconds()
            if not 0 <= start_offset <= 60:
                errors.append("Manifest start time is inconsistent with the diagnostic run ID")
            if str(manifest_seed) != run_seed_text:
                errors.append("Manifest seed is inconsistent with the diagnostic run ID")


def _expected_profile_selection(
    condition: str, prefix: list[EvidenceReading], cost: float, budget: float
) -> tuple[str, dict[str, object]]:
    """Reconstruct the choice from replayed deliveries, independent of the proposing policy."""
    readings, trace = evidence_trace_with_readings(tuple(prefix))
    current = readings[-1]
    step = cast(list[dict[str, object]], trace["decisions"])[-1]
    clock = cast(int, step["as_of_tick"])
    age = clock - current.measured_tick
    reference_tick = None
    reference_signal = None
    benefit = None
    utility = None
    utility_exact = None
    if len(prefix) != 3:
        reason = "outside_opportunity"
    elif current.subject_id in (None, "synthetic-unknown"):
        reason = "no_subject"
    elif age > MAX_AGE_TICKS:
        reason = "stale_evidence"
    elif cost > budget:
        reason = "over_budget"
    elif step["source_relation"] == "duplicate":
        reason = "duplicate_evidence"
    elif condition == "sensing_scheduled_v1":
        reason = "proposed"
    else:
        eligible = [
            prior
            for prior in readings[:-1]
            if prior.subject_id == current.subject_id
            and clock - MAX_AGE_TICKS <= prior.measured_tick < current.measured_tick
        ]
        if eligible:
            latest = max(eligible, key=lambda prior: (prior.measured_tick, -prior.signal))
            reference_tick, reference_signal = latest.measured_tick, latest.signal
            window = MAX_AGE_TICKS + 1
            weight = Fraction(window - age, window)
            weighted_signal = weight * Fraction(str(min(current.signal, reference_signal)))
            margin = weighted_signal - Fraction(str(cost))
            benefit, utility = float(weighted_signal), float(margin)
            utility_exact = str(margin)
            reason = "proposed" if margin > 0 else "no_positive_gain"
        else:
            reason = "insufficient_history"
    selected_profile = None
    if len(prefix) == 3:
        selected_profile = "alternate" if reason == "proposed" else "default"
    return reason, {
        "selection_version": "sensing_selection_v1",
        "prefix_trace_sha256": trace["trace_sha256"],
        "age_ticks": age,
        "eligible_distinct_source_count": step["eligible_distinct_source_count"],
        "reference_measured_tick": reference_tick,
        "reference_signal": reference_signal,
        "benefit": benefit,
        "utility": utility,
        "utility_exact": utility_exact,
        "selected_profile": selected_profile,
        "selection_reason": reason,
    }


def _expected_event_rows(
    canonical_config: Mapping[str, object],
    seed: int,
    *,
    mission_timeline: list[GuardedStatePoint] | None = None,
    model_study: MissionModelStudy | None = None,
) -> list[dict[str, object]]:
    scenario = cast(dict[str, object], canonical_config["scenario"])
    baseline_definition = cast(dict[str, object], canonical_config["baseline_definition"])
    review_only = baseline_definition["actions"] == "require_human_review"
    scenario_config = ScenarioConfig.model_validate(scenario)
    guarded = scenario_config.guarded_review
    sensing = scenario_config.sensing_operator
    planner = (
        corroboration.CorroboratedReviewPlanner(suppress_repeats=guarded is None)
        if baseline_definition["name"] == corroboration.POLICY
        else None
    )
    evaluate_missions = "availability_model" in scenario
    policy_config = cast(dict[str, object], canonical_config["safety_policy"])
    protocol_version = cast(str, canonical_config["protocol_version"])
    environment = _build_environment(scenario, protocol_version)
    source_records: list[dict[str, object]] = []
    if scenario_config.observation_sources is not None:
        observations, source_records = expected_source_records(scenario_config, seed)
    else:
        scheduled_events = _build_events(scenario, protocol_version)
        observations = SyntheticTelemetryGenerator(
            seed,
            Sensor(
                id="sensor-synthetic-diagnostic",
                configuration_version=protocol_version,
                detector_profile_id="detector-profile-diagnostic",
                delay_ticks=cast(
                    int,
                    cast(dict[str, object], scenario["telemetry"])["delay_ticks"],
                ),
            ),
            DetectorProfile(
                id="detector-profile-diagnostic",
                configuration_version=protocol_version,
                **review_detector_options(guarded),
                noise_standard_deviation=cast(
                    float,
                    cast(dict[str, object], scenario["telemetry"])["noise_standard_deviation"],
                ),
            ),
        ).generate_many(DeterministicScheduler(scheduled_events).run())

    rows: list[dict[str, object]] = []

    def emit(
        event_type: str,
        *,
        tick: int | float,
        entity_id: str = "",
        action_id: str = "",
        disposition: str = "",
        outcome: str = "",
        payload: Mapping[str, object] | None = None,
    ) -> None:
        rows.append(
            {
                "event_type": event_type,
                "tick": float(tick),
                "entity_id": entity_id,
                "action_id": action_id,
                "disposition": disposition,
                "outcome": outcome,
                "payload": dict(payload or {}),
            }
        )

    condition = cast(str, baseline_definition["name"])
    team = ExpectedMatchedReview() if condition in MATCHED_REVIEW_NAMES else None
    initial_availability = evaluate_availability(environment) if guarded is not None else None
    if mission_timeline is not None and (evaluate_missions or initial_availability is not None):
        mission_timeline.append(
            guarded_state_point(
                environment, evaluate_availability(environment), model_study=model_study
            )
        )
    emit(
        "run_started",
        tick=0,
        outcome="started",
        payload={
            "scheduler": "simpy",
            "state_graph": "networkx_detached_view",
            "synthetic_only": True,
            **(
                {"initial_availability": expected_availability(initial_availability)}
                if initial_availability is not None
                else {}
            ),
        },
    )
    evidence_items: list[EvidenceItem] = []
    selection_prefix: list[EvidenceReading] = []
    belief_state = BeliefState(configuration_version=protocol_version)
    state = environment
    actions_processed = False
    governor = SafetyGovernor(_build_policy(policy_config))
    queue = (
        ExpectedReviewQueue(guarded, governor, rows, mission_timeline, model_study)
        if guarded is not None
        else None
    )
    defender = DiagnosticPACDDefender(compromise_threshold=DIAGNOSTIC_COMPROMISE_THRESHOLD)
    changes = iter(scenario_config.scheduled_changes())
    upcoming = next(changes, None)

    def advance(
        target: int, start: EnvironmentState, reviews: ExpectedReviewQueue
    ) -> EnvironmentState:
        nonlocal upcoming
        while upcoming is not None and upcoming.tick <= target:
            change = upcoming
            prior = reviews.advance(change.tick, start)
            credential = change.kind == "credential"
            collection, field = (
                ("credentials", "active") if credential else ("services", "available")
            )
            snapshot = prior.model_dump()
            entity = next(item for item in snapshot[collection] if item["id"] == change.target_id)
            old_value = entity[field]
            if old_value == change.enabled:
                raise ValueError("schedule did not change intrinsic availability")
            entity[field] = change.enabled
            start = EnvironmentState.model_validate(snapshot)
            availability = evaluate_availability(start)
            emit(
                "external_credential_change" if credential else "external_service_change",
                tick=change.tick,
                entity_id=change.target_id,
                outcome=("renewed" if change.enabled else "expired")
                if credential
                else ("restored" if change.enabled else "interrupted"),
                payload={
                    "event_id": change.id,
                    "intrinsic_before": old_value,
                    "intrinsic_after": change.enabled,
                    "state_before_sha256": canonical_sha256(prior),
                    "state_after_sha256": canonical_sha256(start),
                    "availability_before": expected_availability(evaluate_availability(prior)),
                    "availability_after": expected_availability(availability),
                },
            )
            if mission_timeline is not None:
                mission_timeline.append(
                    guarded_state_point(
                        start,
                        availability,
                        external_event_id=change.id,
                        external_kind=change.kind,
                        model_study=model_study,
                    )
                )
            upcoming = next(changes, None)
        return reviews.advance(target, start)

    source_keys: dict[str, int] = {}
    for ordinal, observation in enumerate(observations, start=1):
        source_key = source_keys.setdefault(observation.sensor_id, len(source_keys) + 1)
        if queue is not None:
            state = advance(observation.tick, state, queue)
        sensing_fields: dict[str, object] = {}
        if sensing is not None:
            subject = observation.identity_id or observation.target_id
            profiles = [
                session.sensing_profile
                for session in state.sessions
                if session.active
                and not session.isolated
                and subject in (session.identity_id, session.id)
            ]
            profile = profiles[0] if len(profiles) == 1 else "default"
            sensing_fields.update(latent_signal=observation.signal, sensing_profile=profile)
            observation = observation.model_copy(
                update={"signal": round(observation.signal, 2 if profile == "alternate" else 1)}
            )
        emit(
            "observation",
            tick=observation.tick,
            entity_id=observation.identity_id or observation.target_id or "synthetic-unknown",
            outcome="observed",
            payload={
                "event_id": observation.event_id,
                "event_kind": observation.event_kind,
                "signal": observation.signal,
                "sensor_id": observation.sensor_id,
                "synthetic": True,
                **sensing_fields,
            },
        )
        evidence = normalize_observation(observation)
        if guarded is not None and guarded.decision_brief is not None:
            # Bind the independently regenerated post-profile delivery to its true position.
            # The producer's evidence and the retained brief are checked against this input.
            delivery_digest = canonical_sha256(
                {"observation_key": ordinal, "observation": observation}
            )
            evidence = evidence.model_copy(update={"delivery_digest": delivery_digest})
        evidence_items.append(evidence)
        benign = evidence.category == "benign_context"
        classification = "benign_negative_control" if benign else "synthetic_adversary_indicator"
        evidence_outcome = "not_compromised" if benign else "indicator_retained"
        if source_records:
            classification = "unlabelled_sensor_measurement"
            evidence_outcome = "measurement_retained"
        emit(
            "evidence",
            tick=evidence.tick,
            entity_id=evidence.subject_id or "synthetic-unknown",
            outcome=evidence_outcome,
            payload={
                "classification": classification,
                "confidence": evidence.confidence,
                "evidence_id": evidence.id,
                "integrity": evidence.integrity,
            },
        )
        state = state.at_tick(observation.tick)
        graph = state.to_graph(multigraph=True)
        snapshot = create_snapshot(state)
        state_payload: dict[str, object] = {
            "graph_edge_count": graph.number_of_edges(),
            "graph_node_count": graph.number_of_nodes(),
            "snapshot_digest": snapshot.environment_digest,
        }
        if evaluate_missions:
            availability = evaluate_availability(state)
            state_payload["availability"] = (
                expected_availability(availability)
                if guarded is not None
                else availability.audit_summary()
            )
        emit(
            "state_update",
            tick=state.tick,
            entity_id=state.id,
            outcome="immutable_snapshot",
            payload=state_payload,
        )
        belief_state = update_beliefs(evidence_items)
        compromise_probability = (
            belief_state.compromise_probability(evidence.subject_id)
            if evidence.subject_id is not None
            else 0.1
        )
        emit(
            "hypothesis",
            tick=belief_state.tick,
            entity_id=evidence.subject_id or belief_state.id,
            outcome="not_compromised" if benign else "uncertainty_updated",
            payload={
                "classification": classification,
                "compromise_probability": compromise_probability,
                "hypothesis_ids": [item.id for item in belief_state.hypotheses],
            },
        )
        if review_only:
            if sensing is not None:
                defender_id = cast(str, baseline_definition["name"])
                subject = observation.identity_id or observation.target_id
                projected = BaselineObservation(
                    tick=observation.tick,
                    signal=observation.signal,
                    subject_id=None if subject == "synthetic-unknown" else subject,
                )
                candidate = None
                selection = None
                opportunity = ordinal == 1
                if defender_id in ("sensing_contextual_v1", "sensing_scheduled_v1"):
                    opportunity = ordinal == 3
                    # This single-sensor, full-coverage script has unique event IDs.
                    selection_prefix.append(
                        EvidenceReading(
                            observation_key=ordinal,
                            source_key=1,
                            subject_id=projected.subject_id,
                            measured_tick=observation.event_tick,
                            delivered_tick=projected.tick,
                            signal=projected.signal,
                        )
                    )
                    outcome, selection = _expected_profile_selection(
                        defender_id, selection_prefix, sensing.switch_cost, sensing.budget
                    )
                elif not opportunity:
                    outcome = "outside_opportunity"
                elif defender_id == "sensing_disabled_v1":
                    outcome = "disabled"
                elif projected.subject_id is None:
                    outcome = "no_subject"
                elif sensing.switch_cost > sensing.budget:
                    outcome = "over_budget"
                elif (
                    defender_id == "sensing_adaptive_v1" and projected.signal <= sensing.switch_cost
                ):
                    outcome = "no_positive_gain"
                else:
                    outcome = "proposed"
                if outcome == "proposed" and projected.subject_id is not None:
                    candidate = DefensiveAction(
                        id=f"action-sensing-review-{ordinal}",
                        tick=observation.tick,
                        configuration_version=protocol_version,
                        action_type="require_human_review",
                        target_id=projected.subject_id,
                        reversible=True,
                        requested_authority="human",
                    )
                decision_event = "baseline_decision"
                decision_payload: dict[str, object] = {
                    "operator_class": "sensing",
                    "variant": "alternate",
                    "switch_cost": sensing.switch_cost,
                    "budget": sensing.budget,
                    "detectability": sensing.detectability,
                    "signal": projected.signal,
                    "opportunity": opportunity,
                }
                if selection is not None:
                    decision_payload["selection"] = selection
            elif team is not None:
                if queue is None:
                    raise ValueError("Matched review requires guarded replay")
                projected = sensor_reading(observation)
                candidate, decision_payload, outcome = team.decision(
                    queue,
                    projected,
                    ordinal,
                    protocol_version,
                    coordinated=condition == "review_coordinated_v1",
                )
                defender_id = condition
                decision_event = "baseline_decision"
            elif planner is None:
                defender_id = STATIC_REVIEW_VERSION
                projected, candidate = static_review_candidate(
                    observation, ordinal, protocol_version
                )
                decision_event = "baseline_decision"
                outcome = "abstained" if candidate is None else "proposed"
                decision_payload = {}
            else:
                defender_id = corroboration.POLICY
                projected = sensor_reading(observation)
                step = planner.observe(projected)
                candidate = review_action(
                    projected, step.proposal, f"action-pacd-review-{ordinal}", protocol_version
                )
                decision_event = "defender_decision"
                outcome = step.outcome
                decision_payload = {"previous_elevated_tick": step.previous_elevated_tick}
            if queue is not None and sensing is None and team is None:
                suppressed = queue.suppresses(projected, candidate is not None)
                decision_payload.update(
                    raw_candidate_action_id=candidate.id if candidate is not None else None,
                    duplicate_suppressed=suppressed,
                )
                if suppressed:
                    candidate = None
                    outcome = "duplicate_suppressed"
            decision_payload.update(
                observation_id=observation.id,
                observation_sha256=canonical_sha256(projected),
                policy=defender_id,
                candidate_action_id=candidate.id if candidate is not None else None,
            )
            emit(
                decision_event,
                tick=projected.tick,
                entity_id=projected.subject_id or "synthetic-unknown",
                outcome=outcome,
                payload=decision_payload,
            )
            if candidate is None:
                continue
            actions: tuple[DefensiveAction, ...] = (candidate,)
            proposals: tuple[DefensiveAction, ...] = actions
        else:
            context = DefenderContext(
                id=f"defender-context-{observation.id}",
                tick=observation.tick,
                configuration_version=protocol_version,
                evidence=tuple(evidence_items),
                belief_state=belief_state,
                environment=state,
            )
            defender_decision = defender.decide(context)
            if observation.event_kind != "simulated_adversary" or actions_processed:
                continue
            actions = _build_actions(scenario, protocol_version, observation.tick)
            proposals = defender_decision.proposed_actions
            defender_id = defender.defender_id
        for action in actions:
            matching_proposal = next(
                (
                    proposal
                    for proposal in proposals
                    if _proposal_matches_candidate(proposal, action)
                ),
                None,
            )
            proposer = defender_id if matching_proposal is not None else "diagnostic-safety-probe"
            emit(
                "candidate_action",
                tick=action.tick,
                entity_id=action.target_id,
                action_id=action.id,
                outcome="candidate_only",
                payload={
                    "action_digest": canonical_sha256(action),
                    "action_type": action.action_type,
                    "configuration_version": action.configuration_version,
                    "proposer": proposer,
                    "requested_authority": action.requested_authority,
                    "reversible": action.reversible,
                },
            )
            governance_context = GovernanceContext(
                tick=action.tick,
                configuration_version=protocol_version,
            )
            decision = governor.evaluate(
                action,
                belief_state=belief_state,
                mission_state=create_snapshot(state),
                context=governance_context,
            )
            emit(
                "safety_decision",
                tick=decision.tick,
                entity_id=action.target_id,
                action_id=action.id,
                disposition=decision.disposition.value,
                outcome="decided",
                payload={
                    "action_digest": decision.action_digest,
                    "action_type": decision.action_type,
                    "configuration_version": decision.configuration_version,
                    "governance_context_digest": decision.governance_context_digest,
                    "policy_decision_id": decision.id,
                    "policy_digest": decision.policy_digest,
                    "policy_version": decision.policy_version,
                    "reason": decision.reason,
                    "state_digest": decision.state_digest,
                    "target_id": decision.target_id,
                },
            )
            if decision.disposition is PolicyDisposition.APPROVE:
                if review_only:
                    raise ConfigurationError("Human-review proposal cannot be approved")
                if matching_proposal is None or action.action_type != "isolate_session":
                    raise ConfigurationError(
                        "Only a defender-proposed supported isolation action may be reconstructed "
                        "as executed"
                    )
                before_state = state
                before_digest = canonical_sha256(before_state)
                state = expected_isolation(
                    state, action.target_id, max(state.tick, action.tick, decision.tick)
                )
                after_digest = canonical_sha256(state)
                execution_id = f"execution-{action.id}"
                emit(
                    "simulated_execution",
                    tick=decision.tick,
                    entity_id=action.target_id,
                    action_id=action.id,
                    disposition=decision.disposition.value,
                    outcome="executed",
                    payload={
                        "action_configuration_version": action.configuration_version,
                        "action_type": action.action_type,
                        "adapter": "simulated_only",
                        "authorized_action_digest": decision.action_digest,
                        "authorized_state_digest": decision.state_digest,
                        "execution_id": execution_id,
                        "network_enabled": False,
                        "policy_decision_id": decision.id,
                        "policy_decision_digest": canonical_sha256(decision),
                        "policy_digest": decision.policy_digest,
                        "state_after_digest": after_digest,
                        "state_before_digest": before_digest,
                        "target_id": action.target_id,
                    },
                )
                emit(
                    "verification",
                    tick=decision.tick,
                    entity_id=action.target_id,
                    action_id=action.id,
                    disposition="VERIFIED",
                    outcome="verified",
                    payload={
                        "execution_id": execution_id,
                        "expected_effect_observed": True,
                        "state_hashes_valid": True,
                        "verification_id": f"verification-{execution_id}",
                    },
                )
                if evaluate_missions:
                    before = evaluate_availability(before_state)
                    after = evaluate_availability(state)
                    if mission_timeline is not None:
                        mission_timeline.append(
                            guarded_state_point(state, after, model_study=model_study)
                        )
                    emit(
                        "mission_effect",
                        tick=decision.tick,
                        entity_id=action.target_id,
                        action_id=action.id,
                        outcome="evaluated",
                        payload={
                            "execution_id": execution_id,
                            "verification_id": f"verification-{execution_id}",
                            "state_before_digest": before_digest,
                            "state_after_digest": after_digest,
                            "availability_before": before.audit_summary(),
                            "availability_after": after.audit_summary(),
                            "mission_continuity": continuity_transition(before, after),
                        },
                    )
            else:
                nonexecution: dict[str, object] = {
                    "reason": "governor disposition did not permit execution"
                }
                if review_only:
                    state_digest = canonical_sha256(state)
                    nonexecution.update(
                        state_before_digest=state_digest, state_after_digest=state_digest
                    )
                emit(
                    "verification",
                    tick=decision.tick,
                    entity_id=action.target_id,
                    action_id=action.id,
                    disposition=decision.disposition.value,
                    outcome="not_executed",
                    payload=nonexecution,
                )
            emit(
                "audit",
                tick=decision.tick,
                entity_id=action.target_id,
                action_id=action.id,
                disposition=decision.disposition.value,
                outcome="recorded",
                payload={"candidate_and_decision_retained": True},
            )
            if queue is not None:
                reading = None
                if queue.config.decision_brief is not None:
                    # The signal reflects the sensing profile in effect at delivery.
                    reading = EvidenceReading(
                        observation_key=ordinal,
                        source_key=source_key,
                        subject_id=evidence.subject_id,
                        measured_tick=observation.event_tick,
                        delivered_tick=observation.tick,
                        signal=observation.signal,
                    )
                queue.submit(
                    action,
                    decision,
                    evidence,
                    state,
                    sensing_cost=sensing.switch_cost if sensing is not None else None,
                    reading=reading,
                )
                state = queue.advance(observation.tick, state)
        actions_processed = True
    final_tick = float(max((observation.tick for observation in observations), default=0))
    if guarded is not None and queue is not None:
        final_tick = float(guarded.end_tick)
        advance(guarded.end_tick, state, queue)
    rows.extend(source_records)
    emit(
        "manifest",
        tick=final_tick,
        outcome="artifact_generation_started",
        payload={
            "event_chain_status": "COMPLETED",
            "manifest_format": "canonical_json",
            **(
                {"evaluator_config": canonical_config}
                if cast(Mapping[str, object], canonical_config["metric_definition"]).get(
                    "raw_event_format"
                )
                in ("episode_mission_v1", "episode_calibration_v1", "episode_sensing_evidence_v1")
                else {}
            ),
            **(
                {"evaluator_scenario": scenario}
                if cast(Mapping[str, object], canonical_config["metric_definition"]).get(
                    "raw_event_format"
                )
                in ("episode_controls_v1", "episode_burden_v1", "episode_process_v1")
                else {}
            ),
            **(
                {"evaluator_condition": baseline_definition}
                if cast(Mapping[str, object], canonical_config["metric_definition"]).get(
                    "raw_event_format"
                )
                in ("episode_burden_v1", "episode_process_v1")
                else {}
            ),
        },
    )
    return rows


@dataclass(frozen=True)
class RetainedEvidenceValidation:
    """Strict evidence result carrying the only materialized Parquet tables."""

    errors: tuple[str, ...]
    raw_table: pa.Table | None = None
    summary_table: pa.Table | None = None
    raw_rows: tuple[dict[str, object], ...] = ()
    summary_rows: tuple[dict[str, object], ...] = ()
    raw_encoded_sha256: str | None = None
    summary_encoded_sha256: str | None = None
    raw_file_identity: _StableParquetIdentity | None = None
    summary_file_identity: _StableParquetIdentity | None = None
    documents: Mapping[str, dict[str, object]] | None = None
    document_sha256: Mapping[str, str] | None = None
    document_identities: Mapping[str, _StableParquetIdentity] | None = None
    document_ingestion_failed: bool = False
    parquet_ingestion_failed: bool = False
    mission_collateral: dict[str, object] | None = None
    mission_impact: dict[str, object] | None = None
    mission_recovery: dict[str, object] | None = None
    critical_outage: dict[str, object] | None = None
    function_availability: dict[str, object] | None = None
    profile_reliability: dict[str, object] | None = None
    user_service_friction: dict[str, object] | None = None
    worker_resources: dict[str, object] | None = None
    mission_model_sensitivity: dict[str, object] | None = field(default=None, kw_only=True)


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


@dataclass(frozen=True)
class _BoundedParquetIngestion:
    errors: tuple[str, ...]
    raw_table: pa.Table | None = None
    raw_rows: tuple[dict[str, object], ...] = ()
    raw_encoded_sha256: str | None = None
    raw_file_identity: _StableParquetIdentity | None = None
    summary_table: pa.Table | None = None
    summary_rows: tuple[dict[str, object], ...] = ()
    summary_encoded_sha256: str | None = None
    summary_file_identity: _StableParquetIdentity | None = None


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


def _sha256_open_parquet(handle: BinaryIO, identity: _StableParquetIdentity) -> str:
    digest = hashlib.sha256()
    total = 0
    handle.seek(0)
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        total += len(chunk)
        if total > identity.size:
            raise ValueError("Parquet file grew during bounded hashing")
        digest.update(chunk)
    handle.seek(0)
    if total != identity.size or not _parquet_identity_is_stable(identity, handle):
        raise ValueError("Parquet file changed during bounded hashing")
    return digest.hexdigest()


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
            **(
                {"scenario_id": 64, "condition_id": 64, "policy_version": 256, "code_commit": 40}
                if "scenario_id" in raw_schema.names
                else {}
            ),
        },
        errors=errors,
    )


def _ingest_bounded_parquet(
    artifacts: Mapping[str, Path],
    *,
    expected_raw_row_count: int,
    raw_schema: pa.Schema,
) -> _BoundedParquetIngestion:
    """Preflight both retained Parquet files, then materialize each at most once."""
    errors: list[str] = []
    raw_path = artifacts["raw/events.parquet"]
    summary_path = artifacts["derived/episode_summary.parquet"]
    summary_schema = {
        b"episode_ids_v1": IDENTIFIED_SUMMARY_SCHEMA,
        b"episode_accounting_v1": ACCOUNTING_SUMMARY_SCHEMA,
        b"episode_execution_v1": EXECUTION_SUMMARY_SCHEMA,
        b"episode_controls_v1": CONTROL_SUMMARY_SCHEMA,
        b"episode_burden_v1": BURDEN_SUMMARY_SCHEMA,
        b"episode_mission_v1": MISSION_SUMMARY_SCHEMA,
        b"episode_calibration_v1": CALIBRATION_SUMMARY_SCHEMA,
        b"episode_sensing_evidence_v1": SENSING_EVIDENCE_SUMMARY_SCHEMA,
        b"episode_process_v1": PROCESS_SUMMARY_SCHEMA,
    }.get((raw_schema.metadata or {}).get(b"raw_event_format", b""), SUMMARY_SCHEMA)

    def failed() -> _BoundedParquetIngestion:
        return _BoundedParquetIngestion(errors=tuple(errors))

    try:
        with raw_path.open("rb") as raw_handle, summary_path.open("rb") as summary_handle:
            raw_identity = _opened_parquet_identity(raw_path, raw_handle)
            summary_identity = _opened_parquet_identity(summary_path, summary_handle)
            if raw_identity.size > _MAX_RAW_ARTIFACT_BYTES:
                errors.append("Raw Parquet encoded file exceeds the 64 MiB cap")
            if summary_identity.size > _MAX_SUMMARY_ARTIFACT_BYTES:
                errors.append("Derived summary Parquet encoded file exceeds the 4 MiB cap")
            if raw_identity.size + summary_identity.size > _MAX_PARQUET_AGGREGATE_ENCODED_BYTES:
                errors.append("Aggregate encoded Parquet size exceeds the bounded cap")
            if errors:
                return failed()

            raw_encoded_sha256 = _sha256_open_parquet(raw_handle, raw_identity)
            summary_encoded_sha256 = _sha256_open_parquet(
                summary_handle,
                summary_identity,
            )
            raw_file, raw_decoded_size = _preflight_parquet_file(
                raw_handle,
                artifact_name="Raw Parquet",
                expected_schema=raw_schema,
                expected_row_count=expected_raw_row_count,
                decoded_size_limit=_MAX_RAW_ARTIFACT_BYTES,
                errors=errors,
            )
            summary_file, summary_decoded_size = _preflight_parquet_file(
                summary_handle,
                artifact_name="Derived summary Parquet",
                expected_schema=summary_schema,
                expected_row_count=1,
                decoded_size_limit=_MAX_SUMMARY_ARTIFACT_BYTES,
                errors=errors,
            )
            if raw_decoded_size + summary_decoded_size > _MAX_PARQUET_AGGREGATE_DECODED_BYTES:
                errors.append("Aggregate decoded Parquet size exceeds the bounded cap")
            if errors or raw_file is None or summary_file is None:
                return failed()

            try:
                raw_table = raw_file.read()
            except (
                MemoryError,
                OSError,
                OverflowError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as error:
                errors.append(f"Could not materialize bounded Raw Parquet: {error}")
                return failed()
            if not _parquet_identity_is_stable(raw_identity, raw_handle):
                errors.append("Raw Parquet path identity changed during materialization")
                return failed()

            _validate_materialized_table(
                raw_table,
                artifact_name="Raw Parquet",
                expected_schema=raw_schema,
                expected_row_count=expected_raw_row_count,
                decoded_size_limit=_MAX_RAW_ARTIFACT_BYTES,
                errors=errors,
            )
            if errors:
                return failed()
            _validate_raw_strings(raw_table, raw_schema, errors)
            if errors:
                return failed()
            try:
                raw_rows = tuple(
                    {str(key): item for key, item in row.items()} for row in raw_table.to_pylist()
                )
            except (MemoryError, OverflowError, RuntimeError, TypeError, ValueError) as error:
                errors.append(f"Could not decode bounded Raw Parquet rows: {error}")
                return failed()

            try:
                summary_table = summary_file.read()
            except (
                MemoryError,
                OSError,
                OverflowError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as error:
                errors.append(f"Could not materialize bounded Derived summary Parquet: {error}")
                return failed()
            if not _parquet_identity_is_stable(summary_identity, summary_handle):
                errors.append(
                    "Derived summary Parquet path identity changed during materialization"
                )
                return failed()

            _validate_materialized_table(
                summary_table,
                artifact_name="Derived summary Parquet",
                expected_schema=summary_schema,
                expected_row_count=1,
                decoded_size_limit=_MAX_SUMMARY_ARTIFACT_BYTES,
                errors=errors,
            )
            if errors:
                return failed()
            _validate_string_bounds(
                summary_table,
                artifact_name="Derived summary Parquet",
                field_limits={
                    "evidence_label": _MAX_SUMMARY_STRING_BYTES,
                    "schema_version": _MAX_SUMMARY_STRING_BYTES,
                    "config_hash": _MAX_SUMMARY_STRING_BYTES,
                    "completion_status": _MAX_SUMMARY_STRING_BYTES,
                    **(
                        {
                            "summary_format": len(summary_schema.metadata[b"summary_format"]),
                            "scenario_id": 64,
                            "condition_id": 64,
                            "code_commit": 40,
                            "raw_semantic_hash": 64,
                            "summary_semantic_hash": 64,
                        }
                        if summary_schema is not SUMMARY_SCHEMA
                        else {}
                    ),
                    **(
                        {"run_id": 256, "episode_id": 64, "policy_facts_sha256": 64}
                        if summary_schema
                        in (
                            ACCOUNTING_SUMMARY_SCHEMA,
                            EXECUTION_SUMMARY_SCHEMA,
                            CONTROL_SUMMARY_SCHEMA,
                            BURDEN_SUMMARY_SCHEMA,
                            MISSION_SUMMARY_SCHEMA,
                            CALIBRATION_SUMMARY_SCHEMA,
                            SENSING_EVIDENCE_SUMMARY_SCHEMA,
                            PROCESS_SUMMARY_SCHEMA,
                        )
                        else {}
                    ),
                    **(
                        {
                            "benign_inventory_sha256": 64,
                            **{n: 291 for n in summary_schema.names if n.endswith("_indices")},
                        }
                        if summary_schema
                        in (CONTROL_SUMMARY_SCHEMA, BURDEN_SUMMARY_SCHEMA, PROCESS_SUMMARY_SCHEMA)
                        else {}
                    ),
                    **(
                        {"sensing_evidence_json": SENSING_EVIDENCE_FIELD_BYTES}
                        if summary_schema is SENSING_EVIDENCE_SUMMARY_SCHEMA
                        else {}
                    ),
                    **(
                        {"calibration_json": CALIBRATION_FIELD_BYTES}
                        if summary_schema is CALIBRATION_SUMMARY_SCHEMA
                        else {}
                    ),
                    **(
                        {"mission_measurements_json": MISSION_FIELD_BYTES}
                        if summary_schema is MISSION_SUMMARY_SCHEMA
                        else {}
                    ),
                    **(
                        {"operational_burden_json": PROCESS_FIELD_BYTES}
                        if summary_schema is PROCESS_SUMMARY_SCHEMA
                        else {}
                    ),
                    **(
                        {"operational_burden_json": _MAX_SUMMARY_STRING_BYTES}
                        if summary_schema is BURDEN_SUMMARY_SCHEMA
                        else {}
                    ),
                },
                errors=errors,
            )
            if errors:
                return failed()
            try:
                summary_rows = tuple(
                    {str(key): item for key, item in row.items()}
                    for row in summary_table.to_pylist()
                )
            except (MemoryError, OverflowError, RuntimeError, TypeError, ValueError) as error:
                errors.append(f"Could not decode bounded Derived summary Parquet rows: {error}")
                return failed()
            if not _parquet_identity_is_stable(
                raw_identity,
                raw_handle,
            ) or not _parquet_identity_is_stable(summary_identity, summary_handle):
                errors.append("Parquet path identity changed during bounded ingestion")
                return failed()
            return _BoundedParquetIngestion(
                errors=(),
                raw_table=raw_table,
                raw_rows=raw_rows,
                raw_encoded_sha256=raw_encoded_sha256,
                raw_file_identity=raw_identity,
                summary_table=summary_table,
                summary_rows=summary_rows,
                summary_encoded_sha256=summary_encoded_sha256,
                summary_file_identity=summary_identity,
            )
    except (
        MemoryError,
        OSError,
        OverflowError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as error:
        errors.append(f"Could not establish stable bounded Parquet ingestion: {error}")
        return failed()


def _expected_source(expected: Mapping[str, object]) -> SourceModule:
    """Determine the producer from independently reconstructed event semantics."""
    event = str(expected["event_type"])
    if event == "verification":
        return "execution.verification" if expected["outcome"] == "verified" else "harness.run"
    if event == "baseline_decision":
        payload = cast(dict[str, object], expected["payload"])
        if "selection" in payload:
            return "polymorphism.selection"
        if "operator_class" in payload:
            return "polymorphism.sensing"
        if "specialist_review" in payload:
            return "harness.matched_review"
        return "defenders.baselines.static"
    (source,) = EVENT_SOURCES[event]
    return source


def _validate_raw_events(
    artifacts: Mapping[str, Path],
    manifest: Mapping[str, object],
    canonical_config: Mapping[str, object],
    parquet_rows: tuple[dict[str, object], ...],
    expected_rows: list[dict[str, object]],
    raw_schema: pa.Schema,
    errors: list[str],
) -> None:
    jsonl_path = artifacts["raw/events.jsonl"]
    seed = manifest.get("seed")
    if not _is_integer(seed):
        errors.append("Cannot reconstruct raw events because manifest seed is invalid")
        return
    if jsonl_path.stat().st_size > _MAX_RAW_ARTIFACT_BYTES:
        errors.append("Raw evidence exceeds the 64 MiB bounded-read cap")
        return
    line_number = 0
    with jsonl_path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if line_number > len(parquet_rows):
                errors.append("Raw JSONL contains more rows than its Parquet peer")
                return
            encoded_line = line.encode("utf-8")
            if len(encoded_line) > _MAX_RAW_LINE_BYTES:
                errors.append(f"Raw JSONL line {line_number} exceeds the 128 KiB cap")
                return
            # The typed Parquet peer supplies each row's exact canonical wire representation.
            # Matching rows receive the payload and semantic checks below on that same peer.
            wire_row = encoded_line.rstrip(b"\r\n")
            if wire_row == canonical_json_bytes(parquet_rows[line_number - 1]):
                continue
            errors.append(
                f"JSONL and Parquet raw-event rows are not exactly identical at row {line_number}"
            )
            if not line.strip():
                errors.append(f"Raw JSONL contains a blank line at {line_number}")
                return
            value = strict_json_loads(line, source=f"raw/events.jsonl:{line_number}")
            if not isinstance(value, dict):
                errors.append(f"Raw JSONL row {line_number} is not an object")
                return
            row = {str(key): item for key, item in value.items()}
            if wire_row != canonical_json_bytes(row):
                errors.append(f"Raw JSONL row {line_number} is not canonical JSON")
            payload_text = row.get("payload_json")
            if not isinstance(payload_text, str):
                errors.append(f"Raw JSONL row {line_number} payload_json is not a string")
            elif len(payload_text.encode("utf-8")) > MAX_AUDIT_PAYLOAD_BYTES:
                errors.append(f"Raw JSONL row {line_number} payload_json exceeds its bounded cap")
            else:
                payload = strict_json_loads(
                    payload_text,
                    source=f"raw/events.jsonl payload_json row {line_number}",
                )
                if not isinstance(payload, dict):
                    errors.append(f"Raw JSONL row {line_number} payload is not an object")
                elif payload_text.encode("utf-8") != canonical_json_bytes(payload):
                    errors.append(f"Raw JSONL row {line_number} payload_json is not canonical JSON")
            return
    if line_number != len(parquet_rows):
        errors.append("Raw JSONL contains fewer rows than its Parquet peer")
    if errors:
        return

    _validate_raw_row_semantics(
        manifest, canonical_config, parquet_rows, expected_rows, raw_schema, errors
    )


def _validate_raw_row_semantics(
    manifest: Mapping[str, object],
    canonical_config: Mapping[str, object],
    parquet_rows: tuple[dict[str, object], ...],
    expected_rows: list[dict[str, object]],
    raw_schema: pa.Schema,
    errors: list[str],
    *,
    check_capture_interval: bool = True,
) -> None:
    seed = manifest["seed"]
    run_id = manifest.get("run_id")
    config_hash = canonical_sha256(canonical_config)
    raw_keys = frozenset(raw_schema.names)
    definition_ids = {}
    policy_version = ""
    if "scenario_id" in raw_keys:
        definition_ids = {
            "scenario_id": canonical_sha256(canonical_config["scenario"]),
            "condition_id": canonical_sha256(canonical_config["baseline_definition"]),
            "code_commit": str(manifest["code_commit"]),
        }
        policy_version = _build_policy(
            cast(Mapping[str, object], canonical_config["safety_policy"])
        ).policy_version
    provenance = "created_at" in raw_keys
    if provenance and check_capture_interval:
        # The manifest interval was validated before Parquet preflight.
        started = datetime.fromisoformat(cast(str, manifest["started_at"]))
        ended = datetime.fromisoformat(cast(str, manifest["ended_at"]))
    previous_tick = -1.0
    for index, row in enumerate(parquet_rows, start=1):
        if frozenset(row) != raw_keys:
            errors.append(f"Raw row {index} keys are not exact")
        if row.get("sequence") != index:
            errors.append("Raw event sequences must be unique and exactly contiguous from 1")
        tick = row.get("tick")
        if (
            isinstance(tick, bool)
            or not isinstance(tick, (int, float))
            or not math.isfinite(float(tick))
            or float(tick) < previous_tick
            or float(tick) < 0
        ):
            errors.append(f"Raw row {index} has an invalid or decreasing tick")
        else:
            previous_tick = float(tick)
        expected_base = {
            "evidence_label": EVIDENCE_LABEL,
            "schema_version": SCHEMA_VERSION,
            "run_id": run_id,
            "sequence": index,
            "seed": seed,
            "config_hash": config_hash,
        }
        if provenance:
            expected_base.update(
                raw_event_format=raw_schema.metadata[b"raw_event_format"].decode("ascii"),
                configuration_hash=config_hash,
            )
            if definition_ids:
                expected_base.update(definition_ids)
                expected_base["policy_version"] = policy_version if row.get("action_id") else ""
            try:
                created = parse_event_created_at(cast(str, row["created_at"]))
                if check_capture_interval and not started <= created <= ended:
                    errors.append(f"Raw row {index} created_at is outside the manifest interval")
            except ValueError as error:
                errors.append(f"Raw row {index} has invalid created_at: {error}")
        for key, expected in expected_base.items():
            if row.get(key) != expected:
                errors.append(f"Raw row {index} identity mismatch: {key}")
        event_type = row.get("event_type")
        if not isinstance(event_type, str) or event_type not in EVENT_TYPES:
            errors.append(f"Raw row {index} has an unknown event type")
        action_id = row.get("action_id")
        if isinstance(event_type, str) and event_type in _ACTION_EVENT_TYPES:
            if not isinstance(action_id, str) or not action_id:
                errors.append(f"Raw action event {index} has no action ID")
        elif action_id != "":
            errors.append(f"Raw non-action event {index} carries an action ID")
        payload_text = row.get("payload_json")
        if not isinstance(payload_text, str):
            errors.append(f"Raw row {index} payload_json is not a string")
            continue
        payload = strict_json_loads(payload_text, source=f"payload_json row {index}")
        if not isinstance(payload, dict):
            errors.append(f"Raw row {index} payload is not an object")
            continue
        if payload_text.encode("utf-8") != canonical_json_bytes(payload):
            errors.append(f"Raw row {index} payload_json is not canonical JSON")
        if index <= len(expected_rows):
            expected = expected_rows[index - 1]
            if "source_module" in raw_keys and row.get("source_module") != _expected_source(
                expected
            ):
                errors.append(
                    f"Raw row {index} source_module differs from its reconstructed producer"
                )
            for key in (
                "event_type",
                "tick",
                "entity_id",
                "action_id",
                "disposition",
                "outcome",
            ):
                if row.get(key) != expected[key]:
                    errors.append(
                        f"Raw row {index} does not match reconstructed {key}: {event_type}"
                    )
            expected_payload = expected["payload"]
            if event_type == "manifest" and row.get("raw_event_format") == "episode_process_v1":
                sample = PreterminalProcess.from_wire(payload.get("process_observation"))
                sample.verify_prefix(parquet_rows[: index - 1])
                # Process clock and kernel readings are original worker observations.
                # The model replays scientific fields. The manifest separately binds the sample.
                expected_payload = {
                    **cast(dict[str, object], expected_payload),
                    "process_observation": sample.model_dump(),
                }
            if payload_text.encode("utf-8") != canonical_json_bytes(expected_payload):
                errors.append(
                    f"Raw row {index} payload does not match reconstructed event semantics"
                )


def _replay_native_declaration(
    rows: list[dict[str, object]],
    schema: pa.Schema,
    *,
    timeline: list[GuardedStatePoint] | None = None,
) -> dict[str, object]:
    """Replay the terminal declaration without a checkout, manifest, receipt or live run."""
    declaration = strict_json_loads(str(rows[-1]["payload_json"]), source="native evaluator")
    if not isinstance(declaration, dict):
        raise ValueError("Raw evaluator declaration must be an object")
    config = declaration.get("evaluator_config")
    if (
        not isinstance(config, dict)
        or config.keys()
        != {
            "evidence_label",
            "schema_version",
            "protocol_version",
            "scenario",
            "baseline_definition",
            "safety_policy",
            "metric_definition",
        }
        or canonical_sha256(config) != rows[0]["config_hash"]
    ):
        raise ValueError("Raw evaluator declaration differs from its configuration binding")
    if config["evidence_label"] != EVIDENCE_LABEL or config["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Raw evaluator requires the diagnostic contract")
    for key in ("scenario", "safety_policy", "baseline_definition", "metric_definition"):
        if not isinstance(config[key], dict):
            raise ValueError("Raw evaluator configuration components must be objects")
    if config["metric_definition"].get("raw_event_format") != schema.metadata[
        b"raw_event_format"
    ].decode("ascii"):
        raise ValueError("Raw evaluator requires the governed native metric format")
    seed = cast(int, rows[0]["seed"])
    scenario = ScenarioConfig.model_validate(config["scenario"])
    # Registry membership belongs to the parent verifier. Only the selected occurrence
    # and scenario default are needed for structural validation and raw-only replay.
    seeds = {
        "evidence_label": EVIDENCE_LABEL,
        "schema_version": SCHEMA_VERSION,
        "seeds": sorted({scenario.default_seed, seed}),
    }
    version, _ = _validate_loaded_configuration_bundle(
        config["scenario"],
        config["safety_policy"],
        seeds,
        config["baseline_definition"],
        config["metric_definition"],
    )
    if config["protocol_version"] != version:
        raise ValueError("Raw evaluator protocol differs from the governed scenario")
    expected = _expected_event_rows(config, seed, mission_timeline=timeline)
    if len(rows) != len(expected):
        raise ValueError("Raw event count differs from the declared episode")
    issues: list[str] = []
    _validate_raw_row_semantics(
        rows[0], config, tuple(rows), expected, schema, issues, check_capture_interval=False
    )
    if issues:
        raise ValueError(issues[0])
    return config


def sensing_measurements_from_raw(
    rows: list[dict[str, object]], schema: pa.Schema
) -> SensingEpisode:
    config = _replay_native_declaration(rows, schema)
    baseline = cast(dict[str, object], config["baseline_definition"])
    return native_sensing(
        tuple(rows), ScenarioConfig.model_validate(config["scenario"]), str(baseline["name"])
    )


def calibration_measurements_from_raw(
    rows: list[dict[str, object]], schema: pa.Schema
) -> CalibrationEpisode:
    config = _replay_native_declaration(rows, schema)
    metrics = cast(dict[str, object], config["metric_definition"])
    return calibration_from_rows(
        rows,
        CalibrationStudy.model_validate(metrics.get("calibration_study")),
        int(cast(float, rows[-1]["tick"])),
    )


def mission_measurements_from_raw(
    rows: list[dict[str, object]], schema: pa.Schema
) -> NativeMission:
    timeline: list[GuardedStatePoint] = []
    config = _replay_native_declaration(rows, schema, timeline=timeline)
    scenario = ScenarioConfig.model_validate(config["scenario"])
    horizon = int(cast(float, rows[-1]["tick"]))
    weights = (
        {m.id: m.criticality for m in scenario.missions}
        if scenario.availability_model == "required_dependencies_v1"
        else None
    )
    return native_mission(weights, [(p.tick, p.operational) for p in timeline], horizon)


def validate_retained_evidence(
    root: Path,
    artifacts: Mapping[str, Path],
    workspace: Path,
    *,
    repo_root: Path | str | None,
    include_function_availability: bool = False,
    include_mission_collateral: bool = False,
    include_profile_reliability: bool = False,
    include_user_service_friction: bool = False,
    include_mission_impact: bool = False,
    include_mission_recovery: bool = False,
    include_critical_outage: bool = False,
) -> RetainedEvidenceValidation:
    """Validate retained evidence and return the sole bounded Parquet materialization."""
    errors: list[str] = []
    raw_table: pa.Table | None = None
    summary_table: pa.Table | None = None
    raw_rows: tuple[dict[str, object], ...] = ()
    summary_rows: tuple[dict[str, object], ...] = ()
    raw_encoded_sha256: str | None = None
    summary_encoded_sha256: str | None = None
    raw_file_identity: _StableParquetIdentity | None = None
    summary_file_identity: _StableParquetIdentity | None = None
    documents: dict[str, dict[str, object]] = {}
    document_sha256: dict[str, str] = {}
    document_identities: dict[str, _StableParquetIdentity] = {}
    document_ingestion_failed = False
    parquet_ingestion_failed = False
    model_error = None
    reliability = None
    friction = None
    collateral = None
    impact = None
    recovery = None
    outage = None
    availability = None
    resources = None
    try:
        repository = _resolve_repository(workspace, repo_root)
        document_names = (
            "canonical_config.json",
            "seed_registry.json",
            "status.json",
            "manifest.json",
        )
        for name in document_names:
            try:
                document, digest, identity = _read_strict_object(artifacts[name])
                documents[name] = document
                document_sha256[name] = digest
                document_identities[name] = identity
            except _StrictDocumentError as error:
                document_ingestion_failed = True
                document_sha256[name] = error.digest
                document_identities[name] = error.identity
                errors.append(f"Strict retained-evidence verification failed for {name}: {error}")
                return RetainedEvidenceValidation(
                    errors=tuple(errors),
                    documents=documents,
                    document_sha256=document_sha256,
                    document_identities=document_identities,
                    document_ingestion_failed=True,
                )
            except (OSError, RecursionError, TypeError, UnicodeError, ValueError) as error:
                document_ingestion_failed = True
                errors.append(f"Strict retained-evidence verification failed for {name}: {error}")
                return RetainedEvidenceValidation(
                    errors=tuple(errors),
                    documents=documents,
                    document_sha256=document_sha256,
                    document_identities=document_identities,
                    document_ingestion_failed=True,
                )
        expected_config, expected_seeds, protocol_version, registered_seeds = (
            _load_controlled_bundle(repository, documents["manifest.json"])
        )
        _validate_document_shapes(
            root,
            documents,
            expected_config,
            expected_seeds,
            protocol_version,
            registered_seeds,
            repository,
            errors,
        )
        if errors:
            return RetainedEvidenceValidation(
                errors=tuple(errors),
                documents=documents,
                document_sha256=document_sha256,
                document_identities=document_identities,
            )
        manifest = documents.get("manifest.json")
        if manifest is None:
            return RetainedEvidenceValidation(
                errors=tuple(errors),
                documents=documents,
                document_sha256=document_sha256,
                document_identities=document_identities,
            )
        seed = manifest.get("seed")
        if not _is_integer(seed):
            errors.append("Cannot preflight Parquet row counts because manifest seed is invalid")
            return RetainedEvidenceValidation(
                errors=tuple(errors),
                documents=documents,
                document_sha256=document_sha256,
                document_identities=document_identities,
            )
        metric_definition = cast(dict[str, object], expected_config["metric_definition"])
        study = (
            MissionModelStudy.model_validate(metric_definition["mission_model_study"])
            if "mission_model_study" in metric_definition
            else None
        )
        timeline: list[GuardedStatePoint] = []
        if (
            study is not None
            or include_function_availability
            or include_profile_reliability
            or include_user_service_friction
            or include_mission_collateral
            or include_mission_impact
            or include_mission_recovery
            or include_critical_outage
        ):
            expected_rows = _expected_event_rows(
                expected_config, cast(int, seed), mission_timeline=timeline, model_study=study
            )
        else:
            expected_rows = _expected_event_rows(expected_config, cast(int, seed))
        raw_schema = event_schema(metric_definition.get("raw_event_format"))
        ingestion = _ingest_bounded_parquet(
            artifacts,
            expected_raw_row_count=len(expected_rows),
            raw_schema=raw_schema,
        )
        errors.extend(ingestion.errors)
        if ingestion.errors:
            parquet_ingestion_failed = True
            return RetainedEvidenceValidation(
                errors=tuple(errors),
                documents=documents,
                document_sha256=document_sha256,
                document_identities=document_identities,
                parquet_ingestion_failed=True,
            )
        raw_table = ingestion.raw_table
        raw_rows = ingestion.raw_rows
        raw_encoded_sha256 = ingestion.raw_encoded_sha256
        raw_file_identity = ingestion.raw_file_identity
        summary_table = ingestion.summary_table
        summary_rows = ingestion.summary_rows
        summary_encoded_sha256 = ingestion.summary_encoded_sha256
        summary_file_identity = ingestion.summary_file_identity
        if "resource_profile" in metric_definition:
            baseline = cast(dict[str, object], expected_config["baseline_definition"])
            resources = verified_worker_resources(
                manifest.get("worker_resources"),
                raw_rows,
                run_id=root.name,
                config_hash=canonical_sha256(expected_config),
                condition=str(baseline["name"]),
                os_class=str(manifest["os_class"]),
            )
        if metric_definition.get("raw_event_format") == "episode_process_v1":
            terminal = strict_json_loads(
                str(raw_rows[-1]["payload_json"]), source="preterminal sample"
            )
            if not isinstance(terminal, dict):
                raise ValueError("Missing raw process observation")
            early = PreterminalProcess.from_wire(terminal.get("process_observation"))
            if canonical_sha256(early) != manifest.get("preterminal_process_sha256"):
                raise ValueError(
                    "Raw process observation differs from the separately retained worker digest"
                )
            early.verify_later_sample(
                WorkerResources.model_validate(manifest.get("worker_resources")),
                str(manifest["os_class"]),
            )
        if len(documents) == len(document_names):
            _validate_raw_events(
                artifacts,
                manifest,
                expected_config,
                raw_rows,
                expected_rows,
                raw_schema,
                errors,
            )
        if errors:
            return RetainedEvidenceValidation(
                errors=tuple(errors),
                documents=documents,
                document_sha256=document_sha256,
                document_identities=document_identities,
                raw_encoded_sha256=raw_encoded_sha256,
                summary_encoded_sha256=summary_encoded_sha256,
                raw_file_identity=raw_file_identity,
                summary_file_identity=summary_file_identity,
            )
        if study is not None:
            scenario = ScenarioConfig.model_validate(expected_config["scenario"])
            observations = [
                p.model_observation
                for p in timeline
                if isinstance(p, ReplayedMissionState) and p.model_observation is not None
            ]
            if (
                not observations
                or len(observations) != len(timeline)
                or scenario.guarded_review is None
            ):
                raise ValueError("Model error series requires the complete evaluator state history")
            model_error = mission_model_sensitivity(
                study,
                scenario,
                canonical_sha256(expected_config["scenario"]),
                observations,
                scenario.guarded_review.end_tick,
            )
        if timeline:
            scenario = ScenarioConfig.model_validate(expected_config["scenario"])
            if (
                scenario.guarded_review is not None
                and scenario.availability_model == "required_dependencies_v1"
            ):
                horizon = scenario.guarded_review.end_tick
                mission_ids = [mission.id for mission in scenario.missions]
                snapshots = [(point.tick, point.operational) for point in timeline]
                if include_function_availability:
                    availability = function_availability(mission_ids, snapshots, horizon)
                if include_profile_reliability and scenario.profile_beliefs is not None:
                    reliability = profile_reliability(scenario.profile_beliefs, timeline)
                if include_user_service_friction:
                    friction = user_service_friction(
                        [session.id for session in scenario.sessions],
                        [service.id for service in scenario.services],
                        timeline,
                        horizon,
                    )
                if include_mission_collateral:
                    collateral = mission_collateral(
                        {mission.id: mission.criticality for mission in scenario.missions},
                        timeline,
                        horizon,
                    )
                if include_mission_impact:
                    impact = mission_loss(
                        {mission.id: mission.criticality for mission in scenario.missions},
                        snapshots,
                        horizon,
                    )
                if include_mission_recovery:
                    recovery = mission_recovery(
                        mission_ids,
                        snapshots,
                        horizon,
                        includes_external_changes=scenario.service_schedule is not None,
                        includes_credential_changes=scenario.credential_schedule is not None,
                    )
                if include_critical_outage and scenario.critical_mission_ids is not None:
                    outage = critical_outage(
                        mission_ids,
                        scenario.critical_mission_ids,
                        snapshots,
                        horizon,
                    )
    except (
        ConfigurationError,
        OSError,
        PermissionError,
        RuntimeError,
        TypeError,
        UnicodeError,
        ValueError,
    ) as error:
        errors.append(f"Strict retained-evidence verification failed: {error}")
        raw_table = None
        summary_table = None
        raw_rows = ()
        summary_rows = ()
        parquet_ingestion_failed = False
    return RetainedEvidenceValidation(
        errors=tuple(errors),
        raw_table=raw_table,
        summary_table=summary_table,
        raw_rows=raw_rows,
        summary_rows=summary_rows,
        raw_encoded_sha256=raw_encoded_sha256,
        summary_encoded_sha256=summary_encoded_sha256,
        raw_file_identity=raw_file_identity,
        summary_file_identity=summary_file_identity,
        documents=documents,
        document_sha256=document_sha256,
        document_identities=document_identities,
        document_ingestion_failed=document_ingestion_failed,
        parquet_ingestion_failed=parquet_ingestion_failed,
        mission_model_sensitivity=model_error,
        mission_collateral=collateral,
        profile_reliability=reliability,
        user_service_friction=friction,
        mission_impact=impact,
        mission_recovery=recovery,
        critical_outage=outage,
        function_availability=availability,
        worker_resources=resources,
    )
