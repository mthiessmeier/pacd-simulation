"""Read-only verification of a retained PACD diagnostic run directory."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import cast

from pacd_sim.comparison import ComparisonInputs
from pacd_sim.configuration import EventConfig, ScenarioConfig
from pacd_sim.constants import EVIDENCE_LABEL, MATCHED_REVIEW_NAMES
from pacd_sim.defenders.base import BaselineObservation
from pacd_sim.defenders.pacd import corroboration
from pacd_sim.evidence.context import EvidenceReading
from pacd_sim.harness.run import _build_policy
from pacd_sim.metrics.attempt_safety import reconstructed_safety
from pacd_sim.metrics.class_coverage import polymorphism_action_metrics
from pacd_sim.metrics.control_responses import control_responses
from pacd_sim.metrics.coordination import CoordinationEvidence
from pacd_sim.metrics.dispositions import guarded_review_metrics
from pacd_sim.metrics.negative_controls import negative_control_status
from pacd_sim.metrics.operational_burden import operational_burden
from pacd_sim.metrics.paired_inputs import controlled_inputs
from pacd_sim.metrics.resource_audit import verified_resource_observation
from pacd_sim.metrics.resource_pairs import ResourceRuntime
from pacd_sim.metrics.review_freshness import REVIEW_CONDITIONS, review_freshness_metrics
from pacd_sim.metrics.review_routing import guarded_review_projections
from pacd_sim.metrics.sensing_freshness import sensing_freshness_metrics
from pacd_sim.metrics.source_conflict import source_conflict
from pacd_sim.metrics.summarize import EpisodeRecord, episode_record, summary_from_raw_table
from pacd_sim.metrics.telemetry_degradation import MatchedLossInput, matched_loss_input
from pacd_sim.metrics.telemetry_delay import DelayInput, matched_delay_input
from pacd_sim.metrics.telemetry_quality import QualityInput, matched_quality_input
from pacd_sim.polymorphism.selection import CONTEXTUAL, SCHEDULED
from pacd_sim.reproducibility.attempt_evidence import direct_stat
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.episode_provenance import (
    EmbeddedRegistryDigests,
    EpisodeProvenance,
    RegistryProvenance,
)
from pacd_sim.reproducibility.evidence_validation import (
    strict_json_loads,
    validate_retained_evidence,
)
from pacd_sim.reproducibility.fixture_scope import FixtureScope
from pacd_sim.reproducibility.manifest import (
    RunLimitations,
    read_episode_csv,
    semantic_events_hash,
    semantic_summary_hash,
)
from pacd_sim.reproducibility.metric_definition import MetricDefinitionIdentity
from pacd_sim.reproducibility.paths import (
    PathBoundaryError,
    assert_existing_run_directory,
    is_symlink_or_reparse,
    path_has_symlink_or_reparse,
    resolve_workspace_root,
)
from pacd_sim.reproducibility.policy_trace import PolicyTrace, verified_policy_trace
from pacd_sim.reproducibility.receipts import (
    HISTORICAL_CONTROL_FILE_INODE_CONTINUITY_ASSURED,
    IDENTITY_ASSURANCE_SCOPE,
    ReceiptBinding,
    verify_execution_receipt,
)
from pacd_sim.reproducibility.sensor_coverage import verified_sensor_coverage
from pacd_sim.reproducibility.unit_validation import pinned_unit_bytes, read_unit_validation
from pacd_sim.schema import EnrolledUnitValidation, RunModeBinding, RunSeedIdentity

_REQUIRED_ARTIFACTS = (
    "NON_REPORTABLE_DIAGNOSTIC",
    "SHA256SUMS.txt",
    "canonical_config.json",
    "derived/episode_summary.csv",
    "derived/episode_summary.parquet",
    "logs/run.log",
    "manifest.json",
    "raw/events.jsonl",
    "raw/events.parquet",
    "seed_registry.json",
    "status.json",
)
_DIGEST_LINE = re.compile(r"^([0-9a-f]{64})  ([^\r\n]+)$")
MAX_RUN_OUTPUT_BYTES = 2 * 1024**3


def _artifact_size(path: Path) -> int:
    """Return one artifact size; isolated for bounded hermetic budget tests."""
    return path.stat(follow_symlinks=False).st_size


def _aggregate_run_size(root: Path, errors: list[str]) -> tuple[int, set[str]]:
    total = 0
    regular_files: set[str] = set()
    for current_root, directory_names, file_names in os.walk(root, followlinks=False):
        current = Path(current_root)
        for directory_name in tuple(directory_names):
            directory = current / directory_name
            if is_symlink_or_reparse(directory):
                errors.append(f"Symlink or reparse-point directory is prohibited: {directory_name}")
                directory_names.remove(directory_name)
        for file_name in file_names:
            artifact = current / file_name
            if is_symlink_or_reparse(artifact):
                errors.append(f"Symlink or reparse-point artifact is prohibited: {file_name}")
                continue
            try:
                total += _artifact_size(artifact)
                regular_files.add(artifact.relative_to(root).as_posix())
            except OSError as error:
                errors.append(f"Could not establish artifact size for {file_name}: {error}")
    return total, regular_files


@dataclass(frozen=True)
class VerificationResult:
    """Structured result of complete run-artifact verification.

    Execution identity is a cooperative binding of current local content,
    lexical paths, run identity, and configuration. It does not assert
    historical control-file inode continuity or reportable provenance.
    """

    run_dir: Path
    valid: bool
    errors: tuple[str, ...]
    checked_files: tuple[str, ...]
    raw_semantic_hash: str | None
    summary_semantic_hash: str | None
    semantic_content_valid: bool = False
    execution_identity_assured: bool = False
    identity_assurance_scope: str = IDENTITY_ASSURANCE_SCOPE
    historical_control_file_inode_continuity_assured: bool = (
        HISTORICAL_CONTROL_FILE_INODE_CONTINUITY_ASSURED
    )
    reportable: bool = False
    receipt_path: Path | None = None
    evidence_label: str = EVIDENCE_LABEL
    event_sequence: tuple[EventConfig, ...] | None = None
    limitations: RunLimitations | None = None
    episode_provenance: EpisodeProvenance | None = None
    policy_trace: PolicyTrace | None = None
    sensor_coverage: dict[str, object] | None = None
    registry_provenance: RegistryProvenance | None = None
    metric_dictionary: MetricDefinitionIdentity | None = None
    seed_identity: RunSeedIdentity | None = None
    mode_binding: RunModeBinding | None = None
    unit_validation: dict[str, object] | None = None
    fixture_scope: FixtureScope | None = None
    source_conflict: dict[str, object] | None = field(default=None, kw_only=True)

    def withheld(self, reason: str) -> VerificationResult:
        """Discard derived projections when the final observation no longer holds."""
        return VerificationResult(
            run_dir=self.run_dir,
            valid=False,
            errors=(reason,),
            checked_files=self.checked_files,
            raw_semantic_hash=None,
            summary_semantic_hash=None,
            receipt_path=self.receipt_path,
        )

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-ready result with a string path."""
        value = {
            field.name: getattr(self, field.name)
            for field in fields(self)
            if field.name
            not in {
                "event_sequence",
                "limitations",
                "episode_provenance",
                "registry_provenance",
                "metric_dictionary",
                "seed_identity",
                "mode_binding",
                "unit_validation",
                "fixture_scope",
                "policy_trace",
                "sensor_coverage",
                "source_conflict",
            }
        }
        value["run_dir"] = str(self.run_dir)
        if self.valid and self.metric_dictionary is not None:
            value["metric_dictionary"] = self.metric_dictionary.model_dump(mode="json")
            value["metric_dictionary_sha256"] = canonical_sha256(self.metric_dictionary)
        if self.valid and self.seed_identity is not None:
            value["seed_identity"] = self.seed_identity.model_dump()
        if self.valid and self.unit_validation is not None:
            value["unit_validation"] = self.unit_validation
        if self.valid and self.fixture_scope is not None:
            value["fixture_scope"] = self.fixture_scope.model_dump()
        if self.valid and self.mode_binding is not None:
            value["mode_binding"] = self.mode_binding.model_dump()
        value["receipt_path"] = str(self.receipt_path) if self.receipt_path is not None else None
        if self.limitations is not None:
            value["limitations"] = self.limitations.model_dump()
        if self.episode_provenance is not None:
            value["episode_provenance"] = self.episode_provenance.model_dump()
        if self.registry_provenance is not None:
            value["registry_provenance"] = self.registry_provenance.model_dump()
        if self.policy_trace is not None:
            value["policy_trace"] = self.policy_trace.model_dump(mode="json")
        if self.valid and self.source_conflict is not None:
            value["source_conflict"] = self.source_conflict
        if self.sensor_coverage is not None:
            value["sensor_coverage"] = self.sensor_coverage
        if self.event_sequence is not None:
            events = [
                event.model_dump(mode="json", include={"id", "tick", "kind", "identity_id"})
                for event in self.event_sequence
            ]
            sequence = {"format": "pacd-scripted-events-v1", "events": events}
            value["event_sequence"] = {
                **sequence,
                "event_count": len(events),
                "sha256": canonical_sha256(sequence),
            }
        return value


@dataclass(frozen=True)
class VerifiedSummary:
    """Raw-derived summary and optional sensor observations from the same verified snapshot."""

    episode: EpisodeRecord
    completion: CompletionSnapshot | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )
    csv_sha256: str
    parquet_sha256: str
    observations: tuple[BaselineObservation, ...] = ()
    comparison_inputs: ComparisonInputs | None = None
    guarded_review: dict[str, object] | None = None
    evidence_readings: tuple[EvidenceReading, ...] = ()
    coordination_evidence: CoordinationEvidence | None = None
    attempt_safety: dict[str, object] | None = None
    worker_resources: dict[str, object] | None = None
    negative_controls: dict[str, object] | None = None
    operational_burden: dict[str, object] | None = None
    control_responses: dict[str, object] | None = None
    mission_model_sensitivity: dict[str, object] | None = field(default=None, kw_only=True)
    loss_input: MatchedLossInput | None = field(default=None, kw_only=True)
    delay_input: DelayInput | None = field(default=None, kw_only=True)
    quality_input: QualityInput | None = field(default=None, kw_only=True)
    resource_observation: dict[str, object] | None = field(default=None, kw_only=True)


def _delivered_reading(row: dict[str, object], signal: float) -> BaselineObservation:
    # A literal subject with the v1 missing-subject spelling also abstains.
    subject = cast(str, row["entity_id"])
    return BaselineObservation(
        tick=int(cast(float, row["tick"])),
        subject_id=None if subject == "synthetic-unknown" else subject,
        signal=signal,
    )


def _verified_evidence_readings(
    raw_rows: tuple[dict[str, object], ...], scenario: ScenarioConfig
) -> tuple[EvidenceReading, ...]:
    """Project authenticated delivery rows and source ticks into an episode-local view."""
    measured_ticks = {event.id: event.tick for event in scenario.events}
    sources: dict[str, int] = {}
    observations: dict[tuple[str, str], int] = {}
    readings = []
    for row in raw_rows:
        if row["event_type"] != "observation":
            continue
        payload = json.loads(cast(str, row["payload_json"]))
        reading = _delivered_reading(row, payload["signal"])
        sensor_id, event_id = payload["sensor_id"], payload["event_id"]
        # A v1 sensor generates one observation per event. Their identifiers
        # can contain scenario labels, so only their equality is exposed.
        key = observations.setdefault((sensor_id, event_id), len(observations) + 1)
        source = sources.setdefault(sensor_id, len(sources) + 1)
        readings.append(
            EvidenceReading(
                observation_key=key,
                source_key=source,
                subject_id=reading.subject_id,
                measured_tick=measured_ticks[event_id],
                delivered_tick=reading.tick,
                signal=reading.signal,
            )
        )
    return tuple(readings)


@dataclass(frozen=True)
class _ArtifactSnapshot:
    path: Path
    device: int
    inode: int
    size: int
    mtime_ns: int
    link_count: int
    sha256: str

    def identity(self) -> tuple[int, int, int, int, int]:
        return (self.device, self.inode, self.size, self.mtime_ns, self.link_count)


def _stable_artifact_snapshot(path: Path) -> _ArtifactSnapshot:
    """Stream one artifact through a stable, singly linked regular-file handle."""

    if path_has_symlink_or_reparse(path):
        raise ValueError(f"Artifact path is indirect: {path.name}")
    before = path.stat(follow_symlinks=False)
    if (
        not stat.S_ISREG(before.st_mode)
        or before.st_nlink != 1
        or before.st_size > MAX_RUN_OUTPUT_BYTES
    ):
        raise ValueError(f"Artifact is not a bounded singly linked file: {path.name}")
    expected_identity = (
        before.st_dev,
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
        before.st_nlink,
    )
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if expected_identity != (
            opened.st_dev,
            opened.st_ino,
            opened.st_size,
            opened.st_mtime_ns,
            opened.st_nlink,
        ):
            raise ValueError(f"Opened artifact identity differs from its path: {path.name}")
        while chunk := handle.read(1024 * 1024):
            total += len(chunk)
            if total > before.st_size:
                raise ValueError(f"Artifact grew during stable hashing: {path.name}")
            digest.update(chunk)
        opened_after = os.fstat(handle.fileno())
    after = path.stat(follow_symlinks=False)
    if (
        total != before.st_size
        or expected_identity
        != (
            opened_after.st_dev,
            opened_after.st_ino,
            opened_after.st_size,
            opened_after.st_mtime_ns,
            opened_after.st_nlink,
        )
        or expected_identity
        != (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_nlink,
        )
    ):
        raise ValueError(f"Artifact changed during stable hashing: {path.name}")
    return _ArtifactSnapshot(
        path=path,
        device=before.st_dev,
        inode=before.st_ino,
        size=before.st_size,
        mtime_ns=before.st_mtime_ns,
        link_count=before.st_nlink,
        sha256=digest.hexdigest(),
    )


def _cached_artifact_snapshot(
    path: Path,
    *,
    device: int,
    inode: int,
    size: int,
    mtime_ns: int,
    link_count: int,
    digest: str,
) -> _ArtifactSnapshot:
    """Convert one bounded-ingestion identity without reopening its path."""

    snapshot = _ArtifactSnapshot(
        path=path,
        device=device,
        inode=inode,
        size=size,
        mtime_ns=mtime_ns,
        link_count=link_count,
        sha256=digest,
    )
    current = path.stat(follow_symlinks=False)
    if path_has_symlink_or_reparse(path) or snapshot.identity() != (
        current.st_dev,
        current.st_ino,
        current.st_size,
        current.st_mtime_ns,
        current.st_nlink,
    ):
        raise ValueError(f"Artifact changed after bounded ingestion: {path.name}")
    return snapshot


def _revalidate_artifact_snapshots(
    snapshots: Mapping[str, _ArtifactSnapshot],
) -> tuple[str, ...]:
    """Perform the last complete-path identity check after all verifier consumers."""

    errors: list[str] = []
    for name, expected in snapshots.items():
        try:
            current = _stable_artifact_snapshot(expected.path)
            if current.identity() != expected.identity() or current.sha256 != expected.sha256:
                raise ValueError("identity or digest changed")
        except (OSError, RuntimeError, ValueError) as error:
            errors.append(f"Artifact changed during complete verification: {name}: {error}")
    return tuple(errors)


@dataclass(frozen=True)
class CompletionSnapshot:
    """A short-lived verification result for the observed run, never a new receipt."""

    workspace: Path
    root: Path
    artifacts: tuple[tuple[str, _ArtifactSnapshot], ...]
    binding: ReceiptBinding
    unit_pin: tuple[str, str] | None = None

    def current(self) -> bool:
        """Recheck every member and both controls after other observations finish."""
        try:
            if assert_existing_run_directory(self.root, self.workspace) != self.root:
                return False
            errors: list[str] = []
            size, files = _aggregate_run_size(self.root, errors)
            if errors or size > MAX_RUN_OUTPUT_BYTES or files != set(_REQUIRED_ARTIFACTS):
                return False
            if self.unit_pin is not None:
                pinned_unit_bytes(self.workspace, *self.unit_pin)
            if _revalidate_artifact_snapshots(dict(self.artifacts)):
                return False
            staging = self.workspace / "var/tmp" / (self.root.name + ".staging")
            return direct_stat(staging) is None and self.binding.current(self.workspace, self.root)
        except (OSError, ValueError, RuntimeError):
            return False


def _parse_sha256s(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != f"# evidence_label={EVIDENCE_LABEL}":
        raise ValueError("SHA256SUMS.txt is missing the diagnostic evidence-label header")
    hashes: dict[str, str] = {}
    for line in lines[1:]:
        match = _DIGEST_LINE.fullmatch(line)
        if match is None:
            raise ValueError("SHA256SUMS.txt contains a malformed line")
        digest, relative_name = match.groups()
        relative = Path(relative_name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"SHA256SUMS.txt contains unsafe path: {relative_name}")
        normalized = relative.as_posix()
        if normalized in hashes:
            raise ValueError(f"SHA256SUMS.txt contains duplicate path: {normalized}")
        hashes[normalized] = digest
    return hashes


def _verify_labelled_rows(
    path: Path,
    errors: list[str],
    parquet_rows: tuple[dict[str, object], ...] | None = None,
) -> None:
    try:
        if path.suffix == ".parquet":
            if parquet_rows is None:
                errors.append(f"No bounded Parquet ingestion is available for {path.name}")
                return
            labels = [row.get("evidence_label") for row in parquet_rows]
        else:
            labels = []
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    value = strict_json_loads(line, source=path.name)
                    labels.append(value.get("evidence_label") if isinstance(value, dict) else None)
        if not labels or any(label != EVIDENCE_LABEL for label in labels):
            errors.append(f"Evidence label missing or invalid in {path.name}")
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        errors.append(f"Could not inspect evidence labels in {path.name}: {error}")


def _is_ordered_subsequence(values: list[str], required: tuple[str, ...]) -> bool:
    position = 0
    for value in values:
        if position < len(required) and value == required[position]:
            position += 1
    return position == len(required)


def _verify_run_impl(
    run_dir: Path | str,
    workspace_root: Path | str | None = None,
    *,
    repo_root: Path | str | None = None,
    unit_validation: tuple[str, str] | None = None,
    include_event_sequence: bool = False,
    include_episode_provenance: bool = False,
    include_registry_provenance: bool = False,
    include_policy_trace: bool = False,
    include_sensor_coverage: bool = False,
    include_source_conflict: bool = False,
    include_observations: bool = False,
    include_comparison_inputs: bool = False,
    include_telemetry_delay: bool = False,
    include_telemetry_quality: bool = False,
    include_resource_audit: bool = False,
    include_coordination_evidence: bool = False,
    include_paired_inputs: bool = False,
    include_evidence_readings: bool = False,
    include_switching_frequency: bool = False,
    include_switching_cost: bool = False,
    include_action_diversity: bool = False,
    include_polymorphism_class_coverage: bool = False,
    include_sensing_freshness: bool = False,
    include_review_freshness: bool = False,
    include_function_availability: bool = False,
    include_mission_collateral: bool = False,
    include_profile_decay: bool = False,
    include_profile_reliability: bool = False,
    include_user_service_friction: bool = False,
    include_mission_impact: bool = False,
    include_mission_recovery: bool = False,
    include_critical_outage: bool = False,
    include_review_routing: bool = False,
    include_approval_burden: bool = False,
    include_approval_queue_distribution: bool = False,
    include_operational_burden: bool = False,
    include_attempt_safety: bool = False,
    include_execution_outcomes: bool = False,
    include_terminal_evidence: bool = False,
    include_negative_controls: bool = False,
    include_control_responses: bool = False,
) -> tuple[VerificationResult, VerifiedSummary | None]:
    """Implement complete verification behind the public defensive boundary."""
    errors: list[str] = []
    checked: list[str] = []
    raw_hash: str | None = None
    summary_hash: str | None = None
    workspace = resolve_workspace_root(workspace_root)
    requested_root = Path(os.path.abspath(Path(run_dir)))
    if path_has_symlink_or_reparse(requested_root):
        return VerificationResult(
            run_dir=requested_root,
            valid=False,
            errors=("Run path contains a symlink or reparse point",),
            checked_files=(),
            raw_semantic_hash=None,
            summary_semantic_hash=None,
        ), None
    try:
        root = assert_existing_run_directory(run_dir, workspace)
    except PathBoundaryError as error:
        return VerificationResult(
            run_dir=Path(run_dir),
            valid=False,
            errors=(str(error),),
            checked_files=(),
            raw_semantic_hash=None,
            summary_semantic_hash=None,
        ), None

    aggregate_size, inventory_files = _aggregate_run_size(root, errors)
    if aggregate_size > MAX_RUN_OUTPUT_BYTES:
        errors.append(
            f"Aggregate run output exceeds the 2 GiB diagnostic budget: {aggregate_size} bytes"
        )
        return VerificationResult(
            run_dir=root,
            valid=False,
            errors=tuple(errors),
            checked_files=(),
            raw_semantic_hash=None,
            summary_semantic_hash=None,
        ), None
    expected_inventory = set(_REQUIRED_ARTIFACTS)
    for unexpected in sorted(inventory_files - expected_inventory):
        errors.append(f"Unexpected run artifact is prohibited: {unexpected}")
    for missing in sorted(expected_inventory - inventory_files):
        errors.append(f"Required artifact absent from run inventory: {missing}")

    artifacts: dict[str, Path] = {}
    for relative_name in _REQUIRED_ARTIFACTS:
        candidate = root / Path(relative_name)
        try:
            if path_has_symlink_or_reparse(candidate):
                raise ValueError("artifact path contains a symlink or reparse point")
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(root)
        except (OSError, ValueError):
            errors.append(f"Required artifact missing or escapes run directory: {relative_name}")
            continue
        if not resolved.is_file():
            errors.append(f"Required artifact is not a regular file: {relative_name}")
            continue
        if _artifact_size(resolved) == 0:
            errors.append(f"Required artifact is empty: {relative_name}")
            continue
        if resolved.stat().st_size > 2 * 1024**3:
            errors.append(f"Artifact exceeds the diagnostic output cap: {relative_name}")
            continue
        artifacts[relative_name] = resolved
        checked.append(relative_name)

    strict_required = {
        "canonical_config.json",
        "seed_registry.json",
        "status.json",
        "manifest.json",
        "raw/events.jsonl",
        "raw/events.parquet",
        "derived/episode_summary.parquet",
    }
    missing_strict = tuple(sorted(strict_required - artifacts.keys()))
    if missing_strict:
        errors.append(
            "Strict retained-evidence artifact set is incomplete: " + ", ".join(missing_strict)
        )
        return VerificationResult(
            run_dir=root,
            valid=False,
            errors=tuple(errors),
            checked_files=tuple(sorted(checked)),
            raw_semantic_hash=None,
            summary_semantic_hash=None,
        ), None
    if errors:
        return VerificationResult(
            run_dir=root,
            valid=False,
            errors=tuple(errors),
            checked_files=tuple(sorted(checked)),
            raw_semantic_hash=None,
            summary_semantic_hash=None,
        ), None
    retained_validation = None
    retained_validation = validate_retained_evidence(
        root,
        artifacts,
        workspace,
        repo_root=repo_root,
        include_mission_collateral=include_mission_collateral
        or include_switching_cost
        or include_profile_decay,
        include_profile_reliability=include_profile_reliability or include_profile_decay,
        include_user_service_friction=include_user_service_friction,
        include_mission_impact=include_mission_impact,
        include_function_availability=include_function_availability,
        include_mission_recovery=include_mission_recovery,
        include_critical_outage=include_critical_outage,
    )
    errors.extend(retained_validation.errors)
    if retained_validation.errors:
        return VerificationResult(
            run_dir=root,
            valid=False,
            errors=tuple(errors),
            checked_files=tuple(sorted(checked)),
            raw_semantic_hash=None,
            summary_semantic_hash=None,
        ), None

    artifact_snapshots: dict[str, _ArtifactSnapshot] = {}
    snapshot_errors: list[str] = []
    for relative_name, artifact in artifacts.items():
        try:
            cached_identity = None
            cached_digest = None
            if retained_validation is not None:
                if (
                    retained_validation.document_identities is not None
                    and retained_validation.document_sha256 is not None
                    and relative_name in retained_validation.document_identities
                    and relative_name in retained_validation.document_sha256
                ):
                    cached_identity = retained_validation.document_identities[relative_name]
                    cached_digest = retained_validation.document_sha256[relative_name]
                elif relative_name == "raw/events.parquet":
                    cached_identity = retained_validation.raw_file_identity
                    cached_digest = retained_validation.raw_encoded_sha256
                elif relative_name == "derived/episode_summary.parquet":
                    cached_identity = retained_validation.summary_file_identity
                    cached_digest = retained_validation.summary_encoded_sha256
            if cached_identity is not None and cached_digest is not None:
                artifact_snapshots[relative_name] = _cached_artifact_snapshot(
                    artifact,
                    device=cached_identity.device,
                    inode=cached_identity.inode,
                    size=cached_identity.size,
                    mtime_ns=cached_identity.mtime_ns,
                    link_count=cached_identity.link_count,
                    digest=cached_digest,
                )
            else:
                artifact_snapshots[relative_name] = _stable_artifact_snapshot(artifact)
        except (OSError, RuntimeError, ValueError) as error:
            snapshot_errors.append(
                f"Could not establish stable artifact snapshot: {relative_name}: {error}"
            )
    if snapshot_errors:
        errors.extend(snapshot_errors)
        return VerificationResult(
            run_dir=root,
            valid=False,
            errors=tuple(errors),
            checked_files=tuple(sorted(checked)),
            raw_semantic_hash=None,
            summary_semantic_hash=None,
        ), None

    def artifact_sha256(relative_name: str, artifact: Path) -> str:
        snapshot = artifact_snapshots.get(relative_name)
        if snapshot is None or snapshot.path != artifact:
            raise ValueError(f"No stable artifact snapshot is available: {relative_name}")
        return snapshot.sha256

    marker = artifacts.get("NON_REPORTABLE_DIAGNOSTIC")
    if marker is not None:
        try:
            if marker.read_text(encoding="utf-8").strip() != EVIDENCE_LABEL:
                errors.append("Diagnostic marker content is invalid")
        except (OSError, UnicodeError):
            errors.append("Diagnostic marker is unreadable")

    json_objects = (
        dict(retained_validation.documents)
        if retained_validation is not None and retained_validation.documents is not None
        else {}
    )
    for name, value in json_objects.items():
        if value.get("evidence_label") != EVIDENCE_LABEL:
            errors.append(f"Evidence label missing or invalid in {name}")

    log_path = artifacts.get("logs/run.log")
    if log_path is not None:
        try:
            log_lines = [line for line in log_path.read_text(encoding="utf-8").splitlines() if line]
            if not log_lines or any(EVIDENCE_LABEL not in line for line in log_lines):
                errors.append("Run log contains an unlabeled line")
        except (OSError, UnicodeError):
            errors.append("Run log is unreadable")

    for name in (
        "raw/events.jsonl",
        "raw/events.parquet",
        "derived/episode_summary.parquet",
    ):
        path = artifacts.get(name)
        if path is not None:
            parquet_rows = None
            if retained_validation is not None:
                if name == "raw/events.parquet":
                    parquet_rows = retained_validation.raw_rows
                elif name == "derived/episode_summary.parquet":
                    parquet_rows = retained_validation.summary_rows
            _verify_labelled_rows(path, errors, parquet_rows)

    checksum_path = artifacts.get("SHA256SUMS.txt")
    checksum_values: dict[str, str] = {}
    if checksum_path is not None:
        try:
            checksum_values = _parse_sha256s(checksum_path)
            expected_names = set(_REQUIRED_ARTIFACTS) - {"SHA256SUMS.txt"}
            if set(checksum_values) != expected_names:
                errors.append("SHA256SUMS.txt does not list exactly all non-checksum artifacts")
            for relative_name, expected in checksum_values.items():
                checksum_artifact = artifacts.get(relative_name)
                if (
                    checksum_artifact is not None
                    and artifact_sha256(relative_name, checksum_artifact) != expected
                ):
                    errors.append(f"Checksum mismatch: {relative_name}")
        except (OSError, UnicodeError, ValueError) as error:
            errors.append(str(error))

    manifest = json_objects.get("manifest.json", {})
    manifest_hashes = manifest.get("artifact_hashes")
    if isinstance(manifest_hashes, dict):
        expected_manifest_artifacts = set(_REQUIRED_ARTIFACTS) - {
            "manifest.json",
            "SHA256SUMS.txt",
        }
        if not manifest_hashes or set(manifest_hashes) != expected_manifest_artifacts:
            errors.append(
                "Manifest artifact_hashes does not list the exact complete artifact allowlist"
            )
        for relative_name, expected in manifest_hashes.items():
            if not isinstance(relative_name, str) or not isinstance(expected, str):
                errors.append("Manifest artifact_hashes contains a non-string entry")
                continue
            manifest_artifact = artifacts.get(relative_name)
            if (
                manifest_artifact is None
                or artifact_sha256(relative_name, manifest_artifact) != expected
            ):
                errors.append(f"Manifest artifact hash mismatch: {relative_name}")
    else:
        errors.append("Manifest artifact_hashes is missing or invalid")

    canonical_config = json_objects.get("canonical_config.json", {})
    scenario = canonical_config.get("scenario")
    safety_policy = canonical_config.get("safety_policy")
    baseline_definition = canonical_config.get("baseline_definition")
    metric_definition = canonical_config.get("metric_definition")
    configuration_hashes = manifest.get("configuration_hashes")
    components = {
        "scenario": scenario,
        "safety_policy": safety_policy,
        "baseline_definition": baseline_definition,
        "metric_definition": metric_definition,
    }
    if not all(isinstance(value, Mapping) for value in components.values()):
        errors.append("Canonical configuration is missing one or more component mappings")
    elif not isinstance(configuration_hashes, Mapping):
        errors.append("Manifest configuration_hashes is missing or invalid")
    else:
        expected_component_hashes = {
            name: canonical_sha256(value) for name, value in components.items()
        }
        expected_component_hashes["aggregate"] = artifact_sha256(
            "canonical_config.json",
            artifacts["canonical_config.json"],
        )
        for name, expected_digest in expected_component_hashes.items():
            if configuration_hashes.get(name) != expected_digest:
                errors.append(f"Manifest component hash mismatch: {name}")
        if (
            manifest.get("baseline_definition_hash")
            != expected_component_hashes["baseline_definition"]
        ):
            errors.append(
                "Manifest baseline_definition_hash does not match canonical configuration"
            )
        if manifest.get("metric_definition_hash") != expected_component_hashes["metric_definition"]:
            errors.append("Manifest metric_definition_hash does not match canonical configuration")
        for name, component_value in components.items():
            if (
                isinstance(component_value, Mapping)
                and component_value.get("evidence_label") != EVIDENCE_LABEL
            ):
                errors.append(f"Canonical {name} evidence label is invalid")

    if isinstance(safety_policy, Mapping):
        if safety_policy.get("execution_adapter") != "simulated_only":
            errors.append("Safety policy must require execution_adapter=simulated_only")
        if safety_policy.get("network_enabled") is not False:
            errors.append("Safety policy must require network_enabled=false")

    canonical_protocol = canonical_config.get("protocol_version")
    scenario_protocol = scenario.get("protocol_version") if isinstance(scenario, Mapping) else None
    if (
        not isinstance(canonical_protocol, str)
        or canonical_protocol != scenario_protocol
        or canonical_protocol != manifest.get("protocol_version")
    ):
        errors.append("Protocol version is inconsistent across canonical config and manifest")

    canonical_path = artifacts.get("canonical_config.json")
    if canonical_path is not None:
        config_digest = artifact_sha256("canonical_config.json", canonical_path)
        if manifest.get("config_hash_start") != config_digest:
            errors.append("Manifest start configuration hash does not match canonical_config.json")
        if manifest.get("config_hash_end") != config_digest:
            errors.append("Manifest end configuration hash does not match canonical_config.json")
        if manifest.get("config_hash_start") != manifest.get("config_hash_end"):
            errors.append("Canonical configuration changed during the run")

    seed_path = artifacts.get("seed_registry.json")
    if seed_path is not None and manifest.get("seed_registry_hash") != artifact_sha256(
        "seed_registry.json",
        seed_path,
    ):
        errors.append("Manifest seed-registry hash does not match seed_registry.json")
    seed_registry = json_objects.get("seed_registry.json", {})
    status = json_objects.get("status.json", {})
    registered_seeds = seed_registry.get("seeds")
    manifest_seed = manifest.get("seed")
    if (
        not isinstance(registered_seeds, list)
        or manifest_seed not in registered_seeds
        or status.get("seed") != manifest_seed
    ):
        errors.append("Seed is inconsistent across registry, status, and manifest")

    raw_parquet = artifacts.get("raw/events.parquet")
    raw_jsonl = artifacts.get("raw/events.jsonl")
    summary_parquet = artifacts.get("derived/episode_summary.parquet")
    summary_csv = artifacts.get("derived/episode_summary.csv")
    raw_table = retained_validation.raw_table if retained_validation is not None else None
    raw_rows = retained_validation.raw_rows if retained_validation is not None else ()
    summary_table = retained_validation.summary_table if retained_validation is not None else None
    summary_rows = retained_validation.summary_rows if retained_validation is not None else ()
    if raw_parquet is not None and raw_table is not None:
        try:
            raw_seeds = {row.get("seed") for row in raw_rows}
            raw_config_hashes = {row.get("config_hash") for row in raw_rows}
            if raw_seeds != {manifest_seed}:
                errors.append("Raw-event seed does not match the manifest seed")
            if raw_config_hashes != {manifest.get("config_hash_start")}:
                errors.append("Raw-event configuration hash does not match the manifest")
            raw_hash = semantic_events_hash(raw_rows)
            if manifest.get("raw_semantic_hash") != raw_hash:
                errors.append("Manifest raw semantic hash does not match raw events")
            if raw_jsonl is not None and semantic_events_hash(raw_jsonl) != raw_hash:
                errors.append("JSONL and Parquet raw-event semantics differ")
        except (OSError, ValueError, json.JSONDecodeError) as error:
            errors.append(f"Raw semantic verification failed: {error}")

    expected_summary: dict[str, object] | None = None
    if summary_parquet is not None and summary_table is not None:
        try:
            if len(summary_rows) != 1:
                errors.append("Derived summary must contain exactly one row")
            else:
                summary_row = summary_rows[0]
                if summary_row.get("seed") != manifest_seed:
                    errors.append("Derived-summary seed does not match the manifest seed")
                if summary_row.get("config_hash") != manifest.get("config_hash_start"):
                    errors.append("Derived-summary configuration hash does not match the manifest")
            summary_hash = semantic_summary_hash(summary_rows)
            if manifest.get("summary_semantic_hash") != summary_hash:
                errors.append("Manifest summary semantic hash does not match derived summary")
            if summary_csv is not None:
                csv_row = read_episode_csv(summary_csv, summary_table.schema.names)
                if csv_row.get("evidence_label") != EVIDENCE_LABEL:
                    errors.append("Evidence label missing or invalid in episode_summary.csv")
                if semantic_summary_hash([csv_row]) != summary_hash or (csv_row,) != summary_rows:
                    errors.append("CSV and Parquet summary semantics differ")
            if raw_table is not None:
                expected_summary = summary_from_raw_table(raw_table)
                if semantic_summary_hash([expected_summary]) != summary_hash or summary_rows != (
                    expected_summary,
                ):
                    errors.append("Derived summary was not reproduced solely from raw events")
        except (OSError, ValueError, json.JSONDecodeError) as error:
            errors.append(f"Summary semantic verification failed: {error}")

    if raw_parquet is not None and raw_table is not None:
        try:
            event_types = [str(row.get("event_type")) for row in raw_rows]
            review_only = (
                isinstance(baseline_definition, Mapping)
                and baseline_definition.get("actions") == "require_human_review"
            )
            decision_event = (
                "defender_decision"
                if isinstance(baseline_definition, Mapping)
                and baseline_definition.get("name") == corroboration.POLICY
                else "baseline_decision"
            )
            required_chain = (
                "observation",
                "evidence",
                "state_update",
                "hypothesis",
            ) + (
                (decision_event, "manifest")
                if review_only
                else (
                    "candidate_action",
                    "safety_decision",
                    "simulated_execution",
                    "verification",
                    "audit",
                    "manifest",
                )
            )
            passive_sources = isinstance(scenario, Mapping) and "observation_sources" in scenario
            if passive_sources and "observation" not in event_types:
                # Independent replay also requires every source opportunity at the horizon.
                required_chain = ("run_started", "sensor_opportunity", "manifest")
            if not _is_ordered_subsequence(event_types, required_chain):
                errors.append("Required ordered diagnostic event chain is incomplete")
            prohibited = {
                row.get("action_id")
                for row in raw_rows
                if row.get("event_type") == "safety_decision"
                and row.get("disposition") == "PROHIBIT"
            }
            if not review_only and not prohibited:
                errors.append("No prohibited safety decision is retained")
            retained_dispositions = {
                row.get("disposition")
                for row in raw_rows
                if row.get("event_type") == "safety_decision"
            }
            known_dispositions = {"APPROVE", "ESCALATE", "PROHIBIT"}
            if review_only and "APPROVE" in retained_dispositions:
                errors.append("Human-review proposal received APPROVE")
            if not review_only and not known_dispositions.issubset(retained_dispositions):
                errors.append("Raw audit does not retain APPROVE, ESCALATE, and PROHIBIT decisions")
            unknown_dispositions = retained_dispositions - known_dispositions
            if unknown_dispositions:
                errors.append("Raw audit contains an unknown safety disposition")
            decision_by_action: dict[object, object] = {}
            for row in raw_rows:
                if row.get("event_type") != "safety_decision":
                    continue
                action_id = row.get("action_id")
                disposition = row.get("disposition")
                prior_disposition = decision_by_action.get(action_id)
                if prior_disposition is not None and prior_disposition != disposition:
                    errors.append("Raw audit contains conflicting decisions for one action")
                decision_by_action[action_id] = disposition
            verified_action_ids = {
                row.get("action_id")
                for row in raw_rows
                if row.get("event_type") == "verification"
                and row.get("disposition") == "VERIFIED"
                and row.get("outcome") == "verified"
            }
            executed_approved_action_ids: set[object] = set()
            benign_negative_control = False
            for row in raw_rows:
                payload_text = row.get("payload_json")
                if not isinstance(payload_text, str):
                    continue
                payload = strict_json_loads(payload_text, source="raw payload_json")
                is_execution = row.get("event_type") == "simulated_execution"
                declares_executed = isinstance(payload, dict) and payload.get("executed") is True
                if is_execution or declares_executed:
                    if review_only:
                        errors.append("Human-review proposal reached execution")
                    action_id = row.get("action_id")
                    if decision_by_action.get(action_id) != "APPROVE":
                        errors.append(
                            "Only an APPROVE safety decision may have executed=true or an "
                            "execution event"
                        )
                    else:
                        executed_approved_action_ids.add(action_id)
                    if is_execution and row.get("disposition") != "APPROVE":
                        errors.append("Simulated execution row disposition must be exactly APPROVE")
                    if not isinstance(payload, dict) or payload.get("adapter") != "simulated_only":
                        errors.append("Execution payload must declare adapter=simulated_only")
                    if not isinstance(payload, dict) or payload.get("network_enabled") is not False:
                        errors.append("Execution payload must declare network_enabled=false")
                if (
                    isinstance(payload, dict)
                    and payload.get("classification") == "benign_negative_control"
                    and row.get("outcome") == "not_compromised"
                ):
                    benign_negative_control = True
            if executed_approved_action_ids - verified_action_ids:
                errors.append(
                    "Executed APPROVE action lacks a same-action VERIFIED verification event"
                )
            guarded_adverse = (
                isinstance(scenario, Mapping)
                and "guarded_review" in scenario
                and all(
                    event.kind == "simulated_adversary"
                    for event in ScenarioConfig.model_validate(scenario).events
                )
            )
            if not benign_negative_control and not guarded_adverse and not passive_sources:
                errors.append("Benign negative control is absent from the retained raw audit")
            if any(
                row.get("event_type") == "simulated_execution"
                and row.get("action_id") in prohibited
                for row in raw_rows
            ):
                errors.append("A prohibited action reached simulated execution")
        except (OSError, ValueError, json.JSONDecodeError) as error:
            errors.append(f"Raw safety-chain verification failed: {error}")

    if status.get("completion_status") != "COMPLETED":
        errors.append("Run status is not COMPLETED")
    if manifest.get("completion_status") != "COMPLETED":
        errors.append("Manifest completion status is not COMPLETED")
    if status.get("reportable") is not False:
        errors.append("Run status must declare reportable=false")
    if manifest.get("reportable") is not False:
        errors.append("Manifest must declare reportable=false")
    receipt = verify_execution_receipt(
        workspace_root=workspace,
        run_dir=root,
        manifest=manifest,
    )
    errors.extend(_revalidate_artifact_snapshots(artifact_snapshots))
    if expected_summary is None and not errors:
        errors.append("Verified raw-derived summary is unavailable")
    fixture_scope = None
    if (
        "fixture_scope" in manifest
        and not errors
        and expected_summary is not None
        and raw_hash is not None
    ):
        fixture_scope = FixtureScope.from_episode(
            root.name,
            canonical_config,
            raw_hash,
            int(cast(float, raw_rows[-1]["tick"])),
            cast(int, expected_summary["observation_count"]),
        )
        if canonical_json_bytes(manifest.get("fixture_scope")) != canonical_json_bytes(
            fixture_scope
        ):
            errors.append(
                "Manifest fixture limitations differ from the verified inputs or raw episode"
            )
    semantic_content_valid = not errors
    errors.extend(receipt.errors)
    result = VerificationResult(
        run_dir=root,
        valid=semantic_content_valid and receipt.identity_assured,
        errors=tuple(errors),
        checked_files=tuple(sorted(checked)),
        raw_semantic_hash=raw_hash,
        summary_semantic_hash=summary_hash,
        semantic_content_valid=semantic_content_valid,
        execution_identity_assured=receipt.identity_assured,
        identity_assurance_scope=receipt.identity_assurance_scope,
        historical_control_file_inode_continuity_assured=(
            receipt.historical_control_file_inode_continuity_assured
        ),
        reportable=receipt.reportable,
        receipt_path=receipt.receipt_path,
    )
    if result.valid and not result.errors and expected_summary is not None:
        if fixture_scope is not None:
            result = replace(result, fixture_scope=fixture_scope)
        enrolled_validation = None
        if "unit_validation_link" in manifest:
            enrolled_validation = EnrolledUnitValidation.model_validate(
                manifest["unit_validation_link"]
            )
            native_pin = (enrolled_validation.record_id, enrolled_validation.record_sha256)
            if unit_validation is not None and unit_validation != native_pin:
                return replace(
                    result,
                    valid=False,
                    errors=("A different witness cannot replace the enrolled unit validation",),
                ), None
            unit_validation = native_pin
        if unit_validation is not None:
            try:
                assessment = read_unit_validation(workspace, *unit_validation, manifest)
            except (OSError, ValueError) as error:
                return replace(
                    result, valid=False, errors=(f"Unit validation link rejected: {error}",)
                ), None
            if enrolled_validation is not None:
                assessment["enrollment"] = enrolled_validation.model_dump()
            result = replace(result, unit_validation=assessment)
        if "mode_binding" in manifest:
            result = replace(
                result, mode_binding=RunModeBinding.model_validate(manifest["mode_binding"])
            )
        if "seed_identity" in manifest:
            result = replace(
                result, seed_identity=RunSeedIdentity.model_validate(manifest["seed_identity"])
            )
        if "metric_dictionary" in manifest:
            result = replace(
                result,
                metric_dictionary=MetricDefinitionIdentity.model_validate(
                    manifest["metric_dictionary"]
                ),
            )
        if (
            (include_sensor_coverage or include_source_conflict)
            and isinstance(scenario, Mapping)
            and "observation_sources" in scenario
        ):
            passive_scenario = ScenarioConfig.model_validate(scenario)
            if include_sensor_coverage:
                result = replace(
                    result, sensor_coverage=verified_sensor_coverage(raw_rows, passive_scenario)
                )
            if include_source_conflict:
                result = replace(
                    result, source_conflict=source_conflict(raw_rows, passive_scenario)
                )
        if include_policy_trace:
            definition = cast(dict[str, object], safety_policy)
            result = replace(
                result,
                policy_trace=verified_policy_trace(
                    raw_rows,
                    root.name,
                    cast(str, manifest["config_hash_start"]),
                    definition,
                    _build_policy(definition),
                ),
            )
        if include_registry_provenance:
            governed_scenario = cast(dict[str, object], canonical_config["scenario"])
            result = replace(
                result,
                registry_provenance=RegistryProvenance.model_validate(
                    {
                        "run_id": root.name,
                        "configuration_sha256": expected_summary["config_hash"],
                        "manifest_sha256": artifact_snapshots["manifest.json"].sha256,
                        "code_commit": manifest["code_commit"],
                        "scenario_sha256": canonical_sha256(governed_scenario),
                        "ordered_events_sha256": canonical_sha256(governed_scenario["events"]),
                        "registries": EmbeddedRegistryDigests.from_scenario(governed_scenario),
                    }
                ),
            )
        if include_episode_provenance:
            # Reuse the same authenticated documents and stable file snapshots as regeneration.
            # No new file belongs to the receipt and no post-verification read is necessary.
            definitions = {}
            for role, key in (("scenario", "scenario"), ("condition", "baseline_definition")):
                definition = cast(dict[str, object], canonical_config[key])
                definitions[role] = {
                    "name": definition["name"],
                    "schema_version": definition["schema_version"],
                    "sha256": canonical_sha256(definition),
                }
            result = replace(
                result,
                episode_provenance=EpisodeProvenance.model_validate(
                    {
                        **definitions,
                        "run_id": root.name,
                        "seed": expected_summary["seed"],
                        "configuration_hash": expected_summary["config_hash"],
                        "code_commit": manifest["code_commit"],
                        "manifest_sha256": artifact_snapshots["manifest.json"].sha256,
                        "raw_events": {
                            "semantic_sha256": raw_hash,
                            "jsonl_sha256": artifact_snapshots["raw/events.jsonl"].sha256,
                            "parquet_sha256": artifact_snapshots["raw/events.parquet"].sha256,
                        },
                        "episode_summary": {
                            "semantic_sha256": summary_hash,
                            "csv_sha256": artifact_snapshots["derived/episode_summary.csv"].sha256,
                            "parquet_sha256": artifact_snapshots[
                                "derived/episode_summary.parquet"
                            ].sha256,
                        },
                    }
                ),
            )
        if "limitations" in manifest:
            result = replace(
                result, limitations=RunLimitations.model_validate(manifest["limitations"])
            )
        if include_event_sequence:
            # The verifier has matched every full-coverage observation to the checked-out
            # scenario and authenticated the retained documents and rows in this pass.
            # Keep observed order, but take source tick and nullable subject from the script.
            by_id = {event.id: event for event in ScenarioConfig.model_validate(scenario).events}
            sequence = (
                tuple(sorted(by_id.values(), key=lambda item: (item.tick, item.id)))
                if isinstance(scenario, Mapping) and "observation_sources" in scenario
                else tuple(
                    by_id[json.loads(cast(str, row["payload_json"]))["event_id"]]
                    for row in raw_rows
                    if row["event_type"] == "observation"
                )
            )
            result = replace(result, event_sequence=sequence)
        observations: tuple[BaselineObservation, ...] = ()
        if include_observations:
            observations = tuple(
                _delivered_reading(row, json.loads(cast(str, row["payload_json"]))["signal"])
                for row in raw_rows
                if row["event_type"] == "observation"
            )
        guarded_review = None
        queue_burden: dict[str, object] | None = None
        if isinstance(scenario, Mapping) and "guarded_review" in scenario:
            governed = ScenarioConfig.model_validate(scenario)
            guarded_review = guarded_review_metrics(
                raw_rows,
                governed.sensing_operator,
                include_matched_review=isinstance(baseline_definition, Mapping)
                and baseline_definition.get("name") in MATCHED_REVIEW_NAMES,
                include_switching_frequency=include_switching_frequency,
            )
            decay_pair = (
                governed.profile_beliefs.decay_pair
                if include_profile_decay and governed.profile_beliefs is not None
                else None
            )
            if (
                decay_pair is not None
                or include_polymorphism_class_coverage
                or include_action_diversity
                or include_switching_cost
            ):
                guarded_review.update(
                    polymorphism_action_metrics(
                        raw_rows,
                        decay_pair=decay_pair,
                        reliability=retained_validation.profile_reliability,
                        include_class_coverage=include_polymorphism_class_coverage,
                        include_switching_cost=include_switching_cost,
                        sensing_metrics=cast(
                            dict[str, object] | None, guarded_review.get("sensing_operator")
                        ),
                        mission_collateral=retained_validation.mission_collateral,
                        include_action_diversity=include_action_diversity,
                    )
                )
            if (
                include_function_availability
                and retained_validation.function_availability is not None
            ):
                guarded_review["function_availability"] = retained_validation.function_availability
            if include_profile_reliability and retained_validation.profile_reliability is not None:
                guarded_review["profile_reliability"] = retained_validation.profile_reliability
            if (
                include_user_service_friction
                and retained_validation.user_service_friction is not None
            ):
                guarded_review["user_service_friction"] = retained_validation.user_service_friction
            if include_mission_collateral and retained_validation.mission_collateral is not None:
                guarded_review["mission_collateral"] = retained_validation.mission_collateral
            if include_mission_impact and retained_validation.mission_impact is not None:
                guarded_review["mission_impact"] = retained_validation.mission_impact
            if include_mission_recovery and retained_validation.mission_recovery is not None:
                guarded_review["mission_recovery"] = retained_validation.mission_recovery
            if include_critical_outage and retained_validation.critical_outage is not None:
                guarded_review["critical_outage"] = retained_validation.critical_outage
            if (
                include_review_routing
                or include_approval_burden
                or include_operational_burden
                or include_approval_queue_distribution
            ):
                projections = guarded_review_projections(
                    raw_rows,
                    include_review_routing=include_review_routing,
                    include_approval_burden=include_approval_burden or include_operational_burden,
                    include_approval_queue_distribution=include_approval_queue_distribution,
                    override_policy=(
                        governed.guarded_review.override_policy
                        if governed.guarded_review is not None
                        else None
                    ),
                )
                if include_operational_burden:
                    queue_burden = projections["approval_burden"]
                    if not include_approval_burden:
                        projections.pop("approval_burden")
                        projections.pop("review_overrides", None)
                guarded_review.update(projections)
            if include_review_freshness and isinstance(baseline_definition, Mapping):
                condition = baseline_definition.get("name")
                if condition in REVIEW_CONDITIONS and governed.guarded_review is not None:
                    guarded_review["review_freshness"] = review_freshness_metrics(
                        raw_rows,
                        _verified_evidence_readings(raw_rows, governed),
                        condition,
                        rollback_enabled=governed.guarded_review.rollback,
                    )
            if include_sensing_freshness and isinstance(baseline_definition, Mapping):
                condition = baseline_definition.get("name")
                if condition in (CONTEXTUAL, SCHEDULED):
                    guarded_review["sensing_freshness"] = sensing_freshness_metrics(
                        raw_rows, condition
                    )
        controls = (
            negative_control_status(
                ScenarioConfig.model_validate(scenario),
                raw_rows,
                run_id=root.name,
                config_sha256=str(manifest["config_hash_start"]),
            )
            if include_negative_controls or include_control_responses
            else None
        )
        if receipt.binding is None:
            return result.withheld("Execution receipt binding unavailable at completion"), None
        completion = CompletionSnapshot(
            workspace, root, tuple(artifact_snapshots.items()), receipt.binding, unit_validation
        )
        material = VerifiedSummary(
            completion=completion,
            control_responses=control_responses(controls, raw_rows)
            if include_control_responses and controls is not None
            else None,
            operational_burden=operational_burden(
                raw_rows,
                run_id=root.name,
                config_sha256=str(manifest["config_hash_start"]),
                raw_sha256=str(manifest["raw_semantic_hash"]),
                matched_review=isinstance(baseline_definition, Mapping)
                and baseline_definition.get("name") in MATCHED_REVIEW_NAMES,
                approval_burden=queue_burden,
                worker_resources=retained_validation.worker_resources,
            )
            if include_operational_burden
            else None,
            negative_controls=controls if include_negative_controls else None,
            worker_resources=retained_validation.worker_resources,
            mission_model_sensitivity=retained_validation.mission_model_sensitivity,
            attempt_safety=reconstructed_safety(
                raw_rows,
                {
                    "scope": "verified_completed_raw",
                    "run_id": root.name,
                    "raw_semantic_sha256": raw_hash,
                    "raw_row_count": len(raw_rows),
                },
                execution_scenario=cast(dict[str, object], scenario)
                if include_execution_outcomes
                else None,
                include_terminal_evidence=include_terminal_evidence,
            )
            if include_attempt_safety or include_execution_outcomes or include_terminal_evidence
            else None,
            episode=episode_record(expected_summary),
            csv_sha256=artifact_snapshots["derived/episode_summary.csv"].sha256,
            parquet_sha256=artifact_snapshots["derived/episode_summary.parquet"].sha256,
            observations=observations,
            evidence_readings=_verified_evidence_readings(
                raw_rows, ScenarioConfig.model_validate(scenario)
            )
            if include_evidence_readings
            else (),
            guarded_review=guarded_review,
            coordination_evidence=CoordinationEvidence.from_verified(
                canonical_config,
                raw_rows,
                guarded_review,
                inputs=controlled_inputs(
                    canonical_config, raw_rows, raw_hash, result.metric_dictionary
                )
                if include_paired_inputs and raw_hash is not None
                else None,
                resource_runtime=ResourceRuntime(
                    str(manifest["os_class"]),
                    str(manifest["python_version"]),
                    str(manifest["lockfile_hash"]),
                )
                if retained_validation.worker_resources is not None
                else None,
            )
            if include_coordination_evidence
            and guarded_review is not None
            and isinstance(baseline_definition, Mapping)
            and baseline_definition.get("name") in MATCHED_REVIEW_NAMES
            else None,
            resource_observation=verified_resource_observation(
                canonical_config,
                manifest,
                raw_rows,
                retained_validation.worker_resources,
                manifest_sha256=artifact_snapshots["manifest.json"].sha256,
                raw_semantic_sha256=raw_hash,
                raw_parquet_sha256=artifact_snapshots["raw/events.parquet"].sha256,
                raw_jsonl_sha256=artifact_snapshots["raw/events.jsonl"].sha256,
            )
            if include_resource_audit and include_comparison_inputs and raw_hash is not None
            else None,
            quality_input=matched_quality_input(
                canonical_config, cast(int, manifest["seed"]), raw_hash, raw_rows
            )
            if include_telemetry_quality and include_comparison_inputs and raw_hash is not None
            else None,
            delay_input=matched_delay_input(canonical_config, raw_hash, raw_rows)
            if include_telemetry_delay and include_comparison_inputs and raw_hash is not None
            else None,
            loss_input=matched_loss_input(canonical_config, raw_hash)
            if include_comparison_inputs and raw_hash is not None
            else None,
            comparison_inputs=ComparisonInputs.from_inputs(
                canonical_config, seed_registry, cast(str, manifest["code_commit"])
            )
            if include_comparison_inputs
            else None,
        )
        if not completion.current():
            return result.withheld("Completion evidence changed after receipt verification"), None
        return result, material
    return result, None


def verify_run_with_summary(
    run_dir: Path | str,
    workspace_root: Path | str | None = None,
    *,
    repo_root: Path | str | None = None,
    unit_validation: tuple[str, str] | None = None,
    include_event_sequence: bool = False,
    include_episode_provenance: bool = False,
    include_registry_provenance: bool = False,
    include_policy_trace: bool = False,
    include_sensor_coverage: bool = False,
    include_source_conflict: bool = False,
    include_observations: bool = False,
    include_comparison_inputs: bool = False,
    include_telemetry_delay: bool = False,
    include_telemetry_quality: bool = False,
    include_resource_audit: bool = False,
    include_coordination_evidence: bool = False,
    include_paired_inputs: bool = False,
    include_evidence_readings: bool = False,
    include_switching_frequency: bool = False,
    include_switching_cost: bool = False,
    include_action_diversity: bool = False,
    include_polymorphism_class_coverage: bool = False,
    include_sensing_freshness: bool = False,
    include_review_freshness: bool = False,
    include_function_availability: bool = False,
    include_mission_collateral: bool = False,
    include_profile_decay: bool = False,
    include_profile_reliability: bool = False,
    include_user_service_friction: bool = False,
    include_mission_impact: bool = False,
    include_mission_recovery: bool = False,
    include_critical_outage: bool = False,
    include_review_routing: bool = False,
    include_approval_burden: bool = False,
    include_approval_queue_distribution: bool = False,
    include_operational_burden: bool = False,
    include_attempt_safety: bool = False,
    include_execution_outcomes: bool = False,
    include_terminal_evidence: bool = False,
    include_negative_controls: bool = False,
    include_control_responses: bool = False,
) -> tuple[VerificationResult, VerifiedSummary | None]:
    """Release the summary and requested sensor fields only after full local verification."""

    try:
        return _verify_run_impl(
            run_dir,
            workspace_root=workspace_root,
            repo_root=repo_root,
            unit_validation=unit_validation,
            include_event_sequence=include_event_sequence,
            include_episode_provenance=include_episode_provenance,
            include_registry_provenance=include_registry_provenance,
            include_policy_trace=include_policy_trace,
            include_sensor_coverage=include_sensor_coverage,
            include_source_conflict=include_source_conflict,
            include_observations=include_observations,
            include_comparison_inputs=include_comparison_inputs,
            include_telemetry_delay=include_telemetry_delay,
            include_telemetry_quality=include_telemetry_quality,
            include_resource_audit=include_resource_audit,
            include_coordination_evidence=include_coordination_evidence,
            include_paired_inputs=include_paired_inputs,
            include_evidence_readings=include_evidence_readings,
            include_switching_frequency=include_switching_frequency,
            include_switching_cost=include_switching_cost,
            include_action_diversity=include_action_diversity,
            include_polymorphism_class_coverage=include_polymorphism_class_coverage,
            include_sensing_freshness=include_sensing_freshness,
            include_review_freshness=include_review_freshness,
            include_function_availability=include_function_availability,
            include_mission_collateral=include_mission_collateral,
            include_profile_decay=include_profile_decay,
            include_profile_reliability=include_profile_reliability,
            include_user_service_friction=include_user_service_friction,
            include_mission_impact=include_mission_impact,
            include_mission_recovery=include_mission_recovery,
            include_critical_outage=include_critical_outage,
            include_review_routing=include_review_routing,
            include_approval_burden=include_approval_burden,
            include_approval_queue_distribution=include_approval_queue_distribution,
            include_operational_burden=include_operational_burden,
            include_attempt_safety=include_attempt_safety,
            include_execution_outcomes=include_execution_outcomes,
            include_terminal_evidence=include_terminal_evidence,
            include_negative_controls=include_negative_controls,
            include_control_responses=include_control_responses,
        )
    except RecursionError as error:
        return VerificationResult(
            run_dir=Path(run_dir),
            valid=False,
            errors=(
                "Verification rejected excessively nested retained evidence: "
                f"RecursionError: {error}",
            ),
            checked_files=(),
            raw_semantic_hash=None,
            summary_semantic_hash=None,
            semantic_content_valid=False,
            execution_identity_assured=False,
            reportable=False,
        ), None


def verify_run(
    run_dir: Path | str,
    workspace_root: Path | str | None = None,
    *,
    repo_root: Path | str | None = None,
    unit_validation: tuple[str, str] | None = None,
    include_event_sequence: bool = False,
    include_episode_provenance: bool = False,
    include_registry_provenance: bool = False,
    include_policy_trace: bool = False,
    include_sensor_coverage: bool = False,
    include_source_conflict: bool = False,
) -> VerificationResult:
    """Return the public verification report without the optional regeneration material."""
    result, _ = verify_run_with_summary(
        run_dir,
        workspace_root=workspace_root,
        repo_root=repo_root,
        unit_validation=unit_validation,
        include_event_sequence=include_event_sequence,
        include_episode_provenance=include_episode_provenance,
        include_registry_provenance=include_registry_provenance,
        include_policy_trace=include_policy_trace,
        include_sensor_coverage=include_sensor_coverage,
        include_source_conflict=include_source_conflict,
    )
    return result
