"""Separate observations about retained event generation from permission to count an attempt.

This audit cannot upgrade a verification result. The fallback path reads a
bounded pair in its owned directory and reports only the observed boundary.
It performs no measurement, never releases a summary and never issues a receipt.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from pacd_sim.audit.writer import event_schema
from pacd_sim.comparison import RegisteredAttempt
from pacd_sim.constants import EVIDENCE_LABEL, SCHEMA_VERSION
from pacd_sim.metrics.terminal import raw_chain_boundary
from pacd_sim.reproducibility.attempt_evidence import (
    OwnedRun,
    direct_stat,
    directory_present,
    owned_run,
    retained_object,
    unreceipted_terminal,
)
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.failed_peers import (
    decode_failed_peers,
    read_failed_peers,
    retained_event_model,
)
from pacd_sim.reproducibility.manifest import RunManifest, semantic_events_hash
from pacd_sim.reproducibility.parquet_bounds import (
    _parquet_identity_is_stable,
    _StableParquetIdentity,
)
from pacd_sim.reproducibility.paths import (
    assert_existing_run_directory,
    path_has_symlink_or_reparse,
)
from pacd_sim.reproducibility.receipts import read_ownership_marker, receipt_path_for

if TYPE_CHECKING:
    from pacd_sim.reproducibility.verify import CompletionSnapshot

_UNAVAILABLE = (
    IndexError,
    KeyError,
    MemoryError,
    OSError,
    OverflowError,
    RuntimeError,
    TypeError,
    ValueError,
)
_DOCUMENT_LIMIT = 4 * 1024 * 1024


def _observed(run: OwnedRun, seed: int) -> dict[str, object]:
    """Require both physical peers and matching occurrence before describing a marker."""
    from pacd_sim.reproducibility.evidence_validation import _validate_raw_row_semantics

    path = run.final / "manifest.json"
    data = retained_object(path, _DOCUMENT_LIMIT)
    manifest = RunManifest.model_validate(data)
    ended = datetime.fromisoformat(manifest.ended_at)
    if (
        manifest.run_id != run.run_id
        or manifest.seed != seed
        or manifest.started_at != run.started_at
        or ended.tzinfo != UTC
        or ended.isoformat() != manifest.ended_at
    ):
        raise ValueError("Foreign manifest")
    hashes = manifest.artifact_hashes
    config_path = run.final / "canonical_config.json"
    config = retained_object(config_path, _DOCUMENT_LIMIT)
    definition = config.get("metric_definition")
    if (
        not isinstance(definition, dict)
        or hashes.configuration != manifest.config_hash_start
        or canonical_sha256(config) != hashes.configuration
    ):
        raise ValueError("Unbound event format")
    for name, digest in manifest.configuration_hashes.model_dump(exclude={"aggregate"}).items():
        if not isinstance(config.get(name), dict) or canonical_sha256(config[name]) != digest:
            raise ValueError("Unbound configuration component")
    schema = event_schema(definition.get("raw_event_format"))
    identities: list[_StableParquetIdentity] = []
    peers = read_failed_peers(
        run.final,
        {"raw/events.jsonl": hashes.events_jsonl, "raw/events.parquet": hashes.events_parquet},
        identities,
    )
    raw = peers["raw/events.jsonl"]
    count = raw.count(b"\n")
    expected = {
        "run_id": run.run_id,
        "seed": seed,
        "config_hash": manifest.config_hash_start,
        "evidence_label": EVIDENCE_LABEL,
        "schema_version": SCHEMA_VERSION,
    }
    if not count or count * len(canonical_json_bytes(expected)) > len(raw):
        raise ValueError("Unbounded row count")
    rows = decode_failed_peers(peers, schema, count)
    # A matching semantic digest omits capture times. Check the physical
    # occurrence and emitter contract even when no verified replay exists.
    model = retained_event_model(schema)
    for row in rows:
        if canonical_json_bytes(model.model_validate(row).model_dump()) != canonical_json_bytes(
            row
        ):
            raise ValueError("Raw row differs from its writer model")
    errors: list[str] = []
    _validate_raw_row_semantics(data, config, rows, [], schema, errors)
    if errors or semantic_events_hash(rows) != manifest.raw_semantic_hash:
        raise ValueError("Unbound raw occurrence")
    result = raw_chain_boundary(rows)
    if (
        canonical_sha256(retained_object(config_path, _DOCUMENT_LIMIT)) != hashes.configuration
        or canonical_sha256(retained_object(path, _DOCUMENT_LIMIT)) != canonical_sha256(data)
        or any(not _parquet_identity_is_stable(item) for item in identities)
    ):
        raise ValueError("Changed raw observation")
    return result


def _reported(root: Path, seed: int) -> str:
    """A bounded status file is a local claim, even when that claim is COMPLETED."""
    try:
        status = retained_object(root / "status.json", 65536)
    except _UNAVAILABLE:
        return "UNESTABLISHED"
    label = status.get("completion_status")
    if (
        type(status.get("seed")) is int
        and status["seed"] == seed
        and status.get("evidence_label") == EVIDENCE_LABEL
        and status.get("schema_version") == SCHEMA_VERSION
        and status.get("reportable") is False
        and isinstance(label, str)
        and label in ("FAILED", "COMPLETED")
    ):
        return label
    return "UNESTABLISHED"


def _unverified(workspace: Path, root: Path) -> tuple[str, str, str, dict[str, object] | None, str]:
    key = root.name.rsplit("-", 1)[-1]
    marker, digest = read_ownership_marker(workspace, key)
    seed = marker["seed"]
    if type(seed) is not int:
        raise ValueError("Invalid seed")
    identity = RegisteredAttempt(attempt_id="observed", invocation_id=key, seed=seed)
    run = owned_run(identity, workspace, marker)
    if (
        root != run.final
        or not directory_present(root, run.identity)
        or direct_stat(run.staging) is not None
    ):
        raise ValueError("Ambiguous occurrence")
    receipt_path = receipt_path_for(workspace, key)
    present = direct_stat(receipt_path) is not None
    recorded = _reported(root, seed)
    state, reason = "INVALID", "completion_verification_failed"
    plan = marker.get("plan_sha256")
    if not present:
        failure = unreceipted_terminal(
            run, identity, prefix_binding=(plan, digest) if isinstance(plan, str) else None
        )
        state, reason = failure.status, failure.reason
    try:
        chain = _observed(run, seed)
    except _UNAVAILABLE:
        chain = None
    if (
        _reported(root, seed) != recorded
        or read_ownership_marker(workspace, key)[1] != digest
        or not directory_present(root, run.identity)
        or (direct_stat(receipt_path) is not None) != present
        or direct_stat(run.staging) is not None
    ):
        raise ValueError("Changed occurrence")
    if (
        not present
        and unreceipted_terminal(
            run, identity, prefix_binding=(plan, digest) if isinstance(plan, str) else None
        )
        != failure
    ):
        raise ValueError("Changed terminal evidence")
    return state, reason, "PRESENT_UNVERIFIED" if present else "ABSENT", chain, recorded


def completion_audit(
    workspace: Path,
    root: Path | None,
    *,
    status: str | None = None,
    reason: str | None = None,
    snapshot: CompletionSnapshot | None = None,
    source: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Render the verifier's decision or a bounded refusal, never derive success from raw."""
    attribution = "unestablished"
    chain = None
    receipt = "UNESTABLISHED"
    recorded = "UNESTABLISHED"
    anchor = None
    complete = snapshot is not None and status == "COMPLETED" and reason == "verified_completion"
    if complete and snapshot is not None:
        observed_chain = source.get("raw_chain") if source is not None else None
        if (
            root != snapshot.root
            or workspace != snapshot.workspace
            or not isinstance(observed_chain, dict)
            or observed_chain.get("terminal_marker_observed") is not True
        ):
            raise ValueError("Verified completion requires an observed terminal chain")
        chain = observed_chain
        attribution = "verified_execution"
        receipt = "VERIFIED"
        recorded = "COMPLETED"
        anchor = snapshot.binding.receipt_sha256
    elif status == "COMPLETED":
        raise ValueError("Unverified completion cannot establish eligibility")
    elif root is not None:
        try:
            if path_has_symlink_or_reparse(root):
                raise ValueError("Indirect retained directory")
            local = assert_existing_run_directory(root, workspace)
            observed, explanation, receipt, chain, recorded = _unverified(workspace, local)
            if status is None:
                status, reason = observed, explanation
            if chain is not None:
                attribution = "paired_files_only"
        except _UNAVAILABLE:
            pass
        if (
            status in ("FAILED", "TIMED_OUT")
            and source
            and source.get("failure_bound_to_invocation") is True
        ):
            bound = source.get("raw_chain")
            if isinstance(bound, dict):
                chain = bound
                attribution = "verified_failure_audit"
    body = {
        "format": "pacd-completion-audit-v1",
        "raw_event_chain": {
            "status": (
                "EVENT_CHAIN_COMPLETED" if chain["terminal_marker_observed"] else "INCOMPLETE"
            )
            if chain
            else "UNESTABLISHED",
            "basis": attribution,
            "progress": chain,
        },
        "verified_attempt": {
            "status": status or "INVALID",
            "reason": reason or "completion_verification_failed",
            "recorded_status": recorded,
            "receipt_status": receipt,
            "verified_receipt_sha256": anchor,
            "completed_measurements_eligible": complete,
        },
    }
    return {**body, "audit_sha256": canonical_sha256(body)}
