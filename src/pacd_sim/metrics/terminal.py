"""Report independent observations of raw completion and invocation terminal authority."""

import json
from collections.abc import Mapping, Sequence

from pacd_sim.reproducibility.canonical import canonical_json, canonical_sha256


def terminal_marker_observed(rows: Sequence[Mapping[str, object]]) -> bool:
    """Recognize the worker's final raw marker. A prefix can end without a marker."""
    positions = [i for i, row in enumerate(rows) if row["event_type"] == "manifest"]
    if not positions:
        return False
    if positions != [len(rows) - 1]:
        raise ValueError("Raw event chain contains an early or duplicate terminal marker")
    last = rows[-1]
    fields = {"event_chain_status", "manifest_format"}
    if last.get("raw_event_format") in ("episode_controls_v1", "episode_burden_v1"):
        fields.add("evaluator_scenario")
    if last.get("raw_event_format") == "episode_burden_v1":
        fields.add("evaluator_condition")
    text = last["payload_json"]
    if not isinstance(text, str):
        raise ValueError("Terminal raw event requires a JSON payload")
    payload = json.loads(text)
    if (
        not isinstance(payload, dict)
        or payload.keys() != fields
        or text != canonical_json(payload)
        or payload["event_chain_status"] != "COMPLETED"
        or payload["manifest_format"] != "canonical_json"
        or last["outcome"] != "artifact_generation_started"
        or last.get("source_module", "harness.run") != "harness.run"
        or any(last[k] != "" for k in ("entity_id", "action_id", "disposition"))
        or any(row["sequence"] != i for i, row in enumerate(rows, 1))
    ):
        raise ValueError("Malformed terminal marker or noncontiguous raw event chain")
    return True


def raw_chain_boundary(rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    last = rows[-1]
    return {
        "terminal_marker_observed": terminal_marker_observed(rows),
        "examined_rows": len(rows),
        "last_sequence": last["sequence"],
        "last_row_sha256": canonical_sha256(last),
    }


def terminal_evidence(
    status: str, reason: str, run_id: str | None, source: Mapping[str, object] | None
) -> dict[str, object]:
    attributable = source if status in {"COMPLETED", "FAILED", "TIMED_OUT"} else None
    authority = "unestablished"
    if attributable is not None:
        if status == "COMPLETED":
            authority = "verified_local_parent_receipt"
        elif attributable.get("failure_bound_to_invocation") is True:
            authority = "bound_failure_status"
        else:
            authority = "owned_path_status_only"
    report = {
        "format": "pacd-episode-terminal-evidence-v1",
        "run_id": run_id,
        "invocation_status": status,
        "reason": reason,
        "completion_authority": authority,
        "completed_measurements_eligible": status == "COMPLETED" and attributable is not None,
        "raw_chain": attributable.get("raw_chain") if attributable else None,
        "raw_semantic_sha256": attributable.get("raw_semantic_sha256") if attributable else None,
        "failure_status_sha256": attributable.get("failure_status_sha256")
        if attributable
        else None,
        "failure_manifest_sha256": attributable.get("failure_manifest_sha256")
        if attributable
        else None,
    }
    return {**report, "evidence_sha256": canonical_sha256(report)}
