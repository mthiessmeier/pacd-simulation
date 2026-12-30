"""Report independent observations of raw completion and invocation terminal authority."""

import json
import math
from collections.abc import Mapping, Sequence

from pacd_sim.reproducibility.canonical import canonical_json, canonical_sha256
from pacd_sim.reproducibility.manifest import raw_episode_id


def terminal_marker_observed(rows: Sequence[Mapping[str, object]]) -> bool:
    """Recognize the worker's final raw marker. A prefix can end without a marker."""
    positions = [i for i, row in enumerate(rows) if row["event_type"] == "manifest"]
    if not positions:
        return False
    if positions != [len(rows) - 1]:
        raise ValueError("Raw event chain contains an early or duplicate terminal marker")
    last = rows[-1]
    first = rows[0]
    opening = json.loads(str(first["payload_json"]))
    if (
        first["event_type"] != "run_started"
        or any(row["event_type"] == "run_started" for row in rows[1:])
        or first["tick"] != 0
        or first["outcome"] != "started"
        or first.get("source_module", "harness.run") != "harness.run"
        or any(first[k] != "" for k in ("entity_id", "action_id", "disposition"))
        or not isinstance(opening, dict)
        or set(opening) - {"scheduler", "state_graph", "synthetic_only", "initial_availability"}
        or opening.get("scheduler") != "simpy"
        or opening.get("state_graph") != "networkx_detached_view"
        or opening.get("synthetic_only") is not True
        or (
            "initial_availability" in opening
            and not isinstance(opening["initial_availability"], dict)
        )
        or first["payload_json"] != canonical_json(opening)
    ):
        raise ValueError("Raw terminal marker requires the producer's opening event")
    horizon = last["tick"]
    if not isinstance(horizon, (int, float)) or not math.isfinite(horizon):
        raise ValueError("Raw terminal marker requires a finite horizon")
    previous = 0.0
    for row in rows:
        tick = row["tick"]
        if not isinstance(tick, (int, float)) or not previous <= tick <= horizon:
            raise ValueError("Raw event tick is outside the terminal observation interval")
        previous = tick
    fields = {"event_chain_status", "manifest_format"}
    if last.get("raw_event_format") in (
        "episode_controls_v1",
        "episode_burden_v1",
        "episode_process_v1",
    ):
        fields.add("evaluator_scenario")
    if last.get("raw_event_format") in (
        "episode_mission_v1",
        "episode_calibration_v1",
        "episode_sensing_evidence_v1",
    ):
        fields.add("evaluator_config")
    if last.get("raw_event_format") == "episode_process_v1":
        fields.add("process_observation")
    if last.get("raw_event_format") in ("episode_burden_v1", "episode_process_v1"):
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
    episode_id = raw_episode_id(rows)
    return {
        **({"episode_id": episode_id} if episode_id is not None else {}),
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
