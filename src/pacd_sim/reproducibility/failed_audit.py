"""Read-only reconstruction of a late failed attempt's raw safety evidence."""

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import cast

from pacd_sim.audit.writer import event_schema
from pacd_sim.comparison import ComparisonInputs, PlannedAttempt
from pacd_sim.constants import FAILED_REVIEW_CONTROLS, POLICY_UNAVAILABLE, REFUSED_ROLLBACK
from pacd_sim.metrics.attempt_safety import reconstructed_safety, unresolved_safety
from pacd_sim.metrics.execution_outcomes import execution_outcomes, unresolved_execution_outcomes
from pacd_sim.reproducibility.attempt_evidence import OwnedRun, TerminalEvidence
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.evidence_validation import (
    _expected_event_rows,
    _load_controlled_bundle,
    _read_strict_object,
    _resolve_repository,
    _validate_document_shapes,
    _validate_raw_row_semantics,
)
from pacd_sim.reproducibility.failed_peers import (
    FailedAuditUnavailable as FailedAuditUnavailable,
)
from pacd_sim.reproducibility.failed_peers import (
    _bounded_file,
    decode_failed_peers,
    read_failed_peers,
)
from pacd_sim.reproducibility.manifest import checksum_index_bytes, semantic_events_hash
from pacd_sim.reproducibility.parquet_bounds import (
    _parquet_identity_is_stable,
    _StableParquetIdentity,
)
from pacd_sim.reproducibility.raw_prefix import CapturedPrefix, UnavailablePrefix
from pacd_sim.reproducibility.reportable import git_commit, git_is_dirty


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
    terminal_reason: str | None = None,
) -> tuple[tuple[dict[str, object], ...], str]:
    errors: list[str] = []
    peers = read_failed_peers(run.final, encoded_hashes, identities)
    expected = _expected_event_rows(config, seed, failed_prefix=prefix)
    if prefix:
        count = peers["raw/events.jsonl"].count(b"\n")
        if not 0 < count <= len(expected):
            raise FailedAuditUnavailable("failed_prefix_length_invalid")
        expected = expected[:count]
    definition = cast(dict[str, object], config["metric_definition"])
    schema = event_schema(definition.get("raw_event_format"))
    rows = decode_failed_peers(peers, schema, len(expected))
    _validate_raw_row_semantics(identity_fields, config, rows, expected, schema, errors)
    if errors:
        # A worker can report an error at the scheduled review or recovery call.
        # Preserve the original replay failure. Never treat the last row as replayed.
        if terminal_error is None or not prefix:
            raise FailedAuditUnavailable("failed_raw_replay_mismatch")
        failure = _last_worker_failure(rows[-1], expected, terminal_reason)
        if failure is None:
            raise FailedAuditUnavailable("failed_raw_replay_mismatch")
        # Check the final row envelope (including identities, source, tick and capture time)
        # and its narrow error payload. The failure itself remains a worker observation.
        outcome, observed = failure
        observed_shape = expected[-1] | {"outcome": outcome, "payload": observed}
        envelope_errors: list[str] = []
        _validate_raw_row_semantics(
            identity_fields, config, rows, [*expected[:-1], observed_shape], schema, envelope_errors
        )
        if envelope_errors:
            raise FailedAuditUnavailable("failed_raw_replay_mismatch")
        terminal_error.update(
            sequence=rows[-1]["sequence"],
            tick=rows[-1]["tick"],
            audit_action_id=rows[-1]["action_id"],
            entity_id=rows[-1]["entity_id"],
            raw_row_sha256=canonical_sha256(rows[-1]),
        )
        if outcome != "rollback_failed":
            request = observed["request_digest"]
            terminal_error.update(
                kind="worker_reported_review_exception",
                outcome=outcome,
                incident_id=canonical_sha256((run.run_id, rows[-1]["sequence"], request)),
                request_digest=request,
                error_type=observed["error_type"],
                governor_available=None,
                attempted_evaluations=None,
            )
        elif "rollback" in observed:
            reported = cast(dict[str, object], observed["rollback"])
            terminal_error.update(
                kind="worker_reported_rollback_refusal",
                execution_id=reported["execution_id"],
                reported_residual_state_sha256=reported["restored_state_digest"],
                **observed,
            )
        else:
            terminal_error.update(kind="worker_reported_rollback_exception", **observed)
    raw_hash = semantic_events_hash(rows)
    if any(not _parquet_identity_is_stable(identity) for identity in identities):
        raise FailedAuditUnavailable("terminal_evidence_changed")
    return rows, raw_hash


def _last_worker_failure(
    row: Mapping[str, object],
    expected_rows: list[dict[str, object]],
    reason: str | None,
) -> tuple[str, dict[str, object]] | None:
    """Use the same narrow terminal alternatives for a retry and its failure audit."""
    rollback = _last_rollback_failure(row, expected_rows)
    if rollback is not None:
        return "rollback_failed", rollback
    if reason == "RuntimeError":
        return _last_review_exception(row, expected_rows)
    return None


def _last_rollback_failure(
    row: Mapping[str, object], expected_rows: list[dict[str, object]]
) -> dict[str, object] | None:
    scheduled = expected_rows[-1]
    if (scheduled.get("event_type"), scheduled.get("outcome")) != (
        "guarded_review",
        "rolled_back",
    ) or row.get("outcome") != "rollback_failed":
        return None
    payload = json.loads(str(row["payload_json"]))
    if not isinstance(payload, dict):
        return None
    expected = cast(dict[str, object], scheduled["payload"])
    recovery = cast(dict[str, object], expected["rollback"])
    if "rollback" in payload:
        # The only supported refusal leaves the prior execution's post-state
        # digest in the worker record. Rebuild the entire alternative from the
        # independent schedule, including action, execution and result IDs.
        if len(expected_rows) < 2:
            return None
        prior = expected_rows[-2]
        if (prior["event_type"], prior["outcome"]) != ("guarded_review", "mission_effect"):
            return None
        effect = cast(dict[str, object], prior["payload"])
        if (
            effect["stage"] != "execution"
            or effect["request_digest"] != expected["request_digest"]
            or effect["state_before_digest"] != recovery["restored_state_digest"]
            or effect["state_after_digest"] == effect["state_before_digest"]
        ):
            return None
        observation: dict[str, object] = {
            "request_digest": expected["request_digest"],
            "rollback": recovery
            | {
                "disposition": "NOT_ROLLED_BACK",
                "restored_state_digest": effect["state_after_digest"],
                "reason": "rollback requires a matching executed reversible action",
            },
            "exact_prestate_restored": False,
        }
    else:
        # A bounded exception type is recorded as text, never imported or executed.
        name = payload.get("error_type")
        if not isinstance(name, str) or not (
            0 < len(name) <= 128 and name.isascii() and name.isidentifier()
        ):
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


def _last_review_exception(
    row: Mapping[str, object], expected_rows: list[dict[str, object]]
) -> tuple[str, dict[str, object]] | None:
    """Reconstruct only an exception at the scheduled guarded review dispatch."""
    if len(expected_rows) < 2:
        return None
    scheduled, approved = expected_rows[-1], expected_rows[-2]
    if (
        (scheduled.get("event_type"), scheduled.get("outcome")) != ("guarded_review", "executed")
        or (approved.get("event_type"), approved.get("outcome")) != ("guarded_review", "approved")
        or approved.get("action_id") != scheduled.get("action_id")
        or approved.get("tick") != scheduled.get("tick")
    ):
        return None
    outcome = row.get("outcome")
    if outcome not in {"authorization_failed", "execution_failed"}:
        return None
    payload = json.loads(str(row["payload_json"]))
    if not isinstance(payload, dict):
        return None
    name = payload.get("error_type")
    if not isinstance(name, str) or not (
        0 < len(name) <= 128 and name.isascii() and name.isidentifier()
    ):
        return None
    expected = cast(dict[str, object], scheduled["payload"])
    approval = cast(dict[str, object], approved["payload"])
    if expected["request_digest"] != approval["request_digest"]:
        return None
    observation: dict[str, object] = {
        "request_digest": expected["request_digest"],
        "error_type": name,
    }
    if outcome == "execution_failed":
        observation.update(
            policy_decision=expected["policy_decision"],
            adapter=expected["adapter"],
            network_enabled=expected["network_enabled"],
            state_before_digest=expected["state_before_digest"],
            state_after_digest=None,
        )
    if canonical_json_bytes(payload) != canonical_json_bytes(observation):
        return None
    return outcome, observation


def _pre_recovery_effect(row: Mapping[str, object]) -> dict[str, object]:
    """Show only the independently replayed transition before the reported refusal."""
    effect = json.loads(str(row["payload_json"]))
    return {
        "sequence": row["sequence"],
        "tick": row["tick"],
        "raw_row_sha256": canonical_sha256(row),
        "state_before_digest": effect["state_before_digest"],
        "state_after_digest": effect["state_after_digest"],
        "mission_count": effect["availability_after"]["mission_count"],
        "interrupted_mission_count": effect["mission_continuity"]["interrupted_mission_count"],
    }


def _rollback_residual(
    refusal: Mapping[str, object], measurement: Mapping[str, object]
) -> dict[str, object]:
    """Read only the exact independently reconstructed terminal pair."""
    result = json.loads(str(refusal["payload_json"]))["rollback"]
    effect = json.loads(str(measurement["payload_json"]))
    availability = effect["availability_after"]
    return {
        "sequence": measurement["sequence"],
        "tick": measurement["tick"],
        "raw_row_sha256": canonical_sha256(measurement),
        "request_sha256": effect["request_digest"],
        "execution_id": result["execution_id"],
        "dispatch_prestate_sha256": effect["state_before_digest"],
        "residual_state_sha256": effect["state_after_digest"],
        "mission_count": availability["mission_count"],
        "interrupted_mission_count": effect["mission_continuity"]["interrupted_mission_count"],
        "service_count": availability["service_count"],
        "unavailable_service_count": availability["service_count"]
        - availability["available_service_count"],
    }


def _policy_unavailability(row: Mapping[str, object]) -> dict[str, object]:
    """Bind the exact unavailable request to one occurrence, even across identical retries."""
    payload = json.loads(str(row["payload_json"]))
    return {
        **payload,
        "incident_id": canonical_sha256(
            (row["run_id"], row["sequence"], payload["request_digest"])
        ),
        "tick": row["tick"],
        "sequence": row["sequence"],
        "raw_row_sha256": canonical_sha256(row),
        "outcome": row["outcome"],
    }


def _authorization_refusal(rows: tuple[dict[str, object], ...]) -> dict[str, object]:
    """Separate the refused occurrence from its original decision and any prior execution."""
    row = rows[-1]
    payload = json.loads(str(row["payload_json"]))
    request = payload["request_digest"]
    record = payload["record"]
    origin = "executed" if payload["challenge"] == "duplicate" else "authorization_held"
    originals = [
        item
        for item in rows[:-1]
        if item["event_type"] == "guarded_review"
        and item["outcome"] == origin
        and json.loads(str(item["payload_json"]))["request_digest"] == request
    ]
    if len(originals) != 1:
        raise FailedAuditUnavailable("original_authorization_unconfirmed")
    first = originals[0]
    return {
        "refusal_id": canonical_sha256((row["run_id"], row["sequence"], request)),
        "challenge": payload["challenge"],
        "request_digest": request,
        "sequence": row["sequence"],
        "tick": row["tick"],
        "raw_row_sha256": canonical_sha256(row),
        "record_id": record["id"],
        "disposition": record["disposition"],
        "reason": record["reason"],
        "state_before_digest": payload["state_before_digest"],
        "state_after_digest": payload["state_after_digest"],
        "original": {
            "outcome": first["outcome"],
            "sequence": first["sequence"],
            "tick": first["tick"],
            "raw_row_sha256": canonical_sha256(first),
            "policy_decision": json.loads(str(first["payload_json"]))["policy_decision"],
        },
    }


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
        terminal_reason=terminal.reason,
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
        if terminal_error["kind"] == "worker_reported_review_exception":
            # An exception name cannot distinguish a snapshot fault from a
            # policy outage, prove dispatch or establish post-dispatch state.
            reason = "failed_raw_replay_mismatch"
            return unresolved_safety(reason) | {
                "execution_outcomes": unresolved_execution_outcomes(reason)
                | {"worker_error": terminal_error | {"evidence": evidence}}
            }
        verified = execution_outcomes(rows[:-1], evidence, prefix=True, rollback_enabled=True)
        # A worker report cannot establish the resulting simulated state. Preserve all
        # whole-episode and safety exclusions and expose its distinct source explicitly.
        return unresolved_safety("failed_raw_replay_mismatch") | {
            "execution_outcomes": {
                **verified,
                "scope": "replayed_prefix_with_worker_error",
                "worker_error": terminal_error,
                "rollback_effect_verified": False,
                **(
                    {"pre_recovery_mission_effect": _pre_recovery_effect(rows[-2])}
                    if "rollback" in terminal_error
                    else {}
                ),
            }
        }
    scenario = cast(dict[str, object], controlled["scenario"])
    control = FAILED_REVIEW_CONTROLS.get(str(scenario["name"]))
    if control is not None and any(
        row["outcome"] in {"rollback_failed", "authorization_failed", "permit_refused"}
        for row in rows
    ):
        if (
            terminal.status != "FAILED"
            or terminal.reason != "RuntimeError"
            or tuple(row["outcome"] for row in rows[-2:]) != control.terminal_outcomes
        ):
            if control.permit_challenge is not None:
                raise FailedAuditUnavailable("authorization_refusal_unconfirmed")
            raise FailedAuditUnavailable(
                "rollback_residual_unconfirmed"
                if scenario["name"] == REFUSED_ROLLBACK
                else "policy_unavailability_unconfirmed"
            )
    else:
        control = None  # A shorter verified prefix cannot establish the scheduled failure.
    observations = reconstructed_safety(
        rows,
        evidence,
        execution_scenario=scenario if include_execution_outcomes else None,
        include_terminal_evidence=include_terminal_evidence,
        prefix=True,
    )
    if control is not None and include_execution_outcomes:
        outcomes = cast(dict[str, object], observations["execution_outcomes"])
        if scenario["name"] == REFUSED_ROLLBACK:
            outcomes["rollback_residual"] = _rollback_residual(rows[-2], rows[-1])
        elif scenario["name"] == POLICY_UNAVAILABLE:
            outcomes["policy_unavailability"] = _policy_unavailability(rows[-1])
        elif control.permit_challenge is not None:
            outcomes["authorization_refusal"] = _authorization_refusal(rows)
    return observations
