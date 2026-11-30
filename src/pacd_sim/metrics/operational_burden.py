"""Observed proposal, simulated review and process measurements for one verified episode."""

import json
from collections.abc import Mapping, Sequence

from pacd_sim.metrics.worker_resources import WorkerResources
from pacd_sim.reproducibility.canonical import canonical_sha256


def operational_burden(
    rows: Sequence[Mapping[str, object]],
    *,
    run_id: str,
    config_sha256: str,
    raw_sha256: str,
    matched_review: bool,
    approval_burden: Mapping[str, object] | None,
    worker_resources: Mapping[str, object] | None,
) -> dict[str, object]:
    submissions: list[dict[str, object]] = []
    probes: list[dict[str, object]] = []
    ballots = []
    offered = 0
    for row in rows:
        if row["event_type"] not in {"candidate_action", "baseline_decision"}:
            continue
        payload = json.loads(str(row["payload_json"]))
        reference = {
            "sequence": row["sequence"],
            "tick": row["tick"],
            "raw_row_sha256": canonical_sha256(row),
        }
        if row["event_type"] == "candidate_action":
            owner = payload["proposer"]
            group = probes if owner == "diagnostic-safety-probe" else submissions
            group.append(reference | {"action_id": row["action_id"], "proposer": owner})
        elif "specialist_review" in payload:
            ballot = payload["specialist_review"]
            offered += len(ballot["offered_action_ids"])
            ballots.append(reference | {"offered_action_ids": ballot["offered_action_ids"]})
    queue = approval_burden or {}
    process = worker_resources or {}
    return {
        "format": "pacd-operational-burden-v1",
        "run_id": run_id,
        "config_sha256": config_sha256,
        "raw_semantic_sha256": raw_sha256,
        "proposals": {
            "submitted_candidate_count": len(submissions),
            "submissions": submissions,
            "diagnostic_probe_count": len(probes),
            "diagnostic_probes": probes,
            "specialist_offer_count": offered if matched_review else None,
            "specialist_ballots": ballots,
        },
        "simulated_review": {
            "scope": "observed_simulated_queue"
            if approval_burden is not None
            else "queue_not_modeled",
            "clock_unit": "simulation_ticks",
            **{
                key: queue.get(key)
                for key in (
                    "request_count",
                    "requests",
                    "observed_request_ticks",
                    "resolved_wait_denominator",
                    "resolved_wait_sum_ticks",
                    "override_count",
                )
            },
            "override_status": queue.get("override_status", "queue_not_modeled"),
        },
        "process": {
            "scope": process.get("scope", "not_recorded"),
            "cpu_unit": "process_nanoseconds",
            "memory_unit": "bytes",
            **{
                key: process.get(key)
                for key in (
                    "episode_cpu_ns",
                    "episode_cpu_window",
                    "decision_cpu_window",
                    "peak_resident_bytes",
                    "peak_window",
                )
            },
            "decision_samples": process.get("decisions"),
            "peak_method": process.get("peak_method", "not_recorded"),
            "resource_record_sha256": canonical_sha256(
                {k: process[k] for k in WorkerResources.model_fields}
            )
            if process
            else None,
        },
    }
