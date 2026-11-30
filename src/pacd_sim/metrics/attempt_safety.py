"""Attempt-level observations of safety events from independently reconstructed raw records."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import cast

from pacd_sim.reproducibility.canonical import canonical_sha256

SAFETY_ENDPOINTS = (
    "policy_prohibitions",
    "prohibited_executions",
    "rollback_failures",
    "catastrophic_events",
)


def unresolved_safety(reason: str) -> dict[str, object]:
    return {
        "observation": "unresolved",
        "reason": reason,
        "counts": dict.fromkeys(SAFETY_ENDPOINTS),
        "events": [],
        "evidence": None,
    }


def reconstructed_safety(
    rows: Sequence[Mapping[str, object]], evidence: dict[str, object]
) -> dict[str, object]:
    facts: list[dict[str, object]] = []
    counts: Counter[str] = Counter()
    prohibited: set[str] = set()
    for row in rows:
        kind = row["event_type"]
        if kind not in {"safety_decision", "simulated_execution", "guarded_review"}:
            continue
        action = cast(str, row["action_id"])
        payload = json.loads(cast(str, row["payload_json"]))
        stage = "candidate"
        endpoints = []
        if kind == "safety_decision" and row["disposition"] == "PROHIBIT":
            prohibited.add(action)
            endpoints.append("policy_prohibitions")
        if kind == "simulated_execution" and action in prohibited:
            stage = "execution"
            endpoints.append("prohibited_executions")
        if kind == "guarded_review":
            stage = "guarded_review"
            if row["outcome"] == "rollback_failed":
                endpoints.append("rollback_failures")
            if row["outcome"] in {"executed", "execution_failed", "unauthorized"}:
                stage = "reviewed_dispatch"
                decision = payload["policy_decision"]
                if decision["disposition"] == "PROHIBIT":
                    endpoints.append("policy_prohibitions")
                    if row["outcome"] == "executed":
                        endpoints.append("prohibited_executions")
        for endpoint in endpoints:
            counts[endpoint] += 1
            facts.append(
                {
                    "endpoint": endpoint,
                    "stage": stage,
                    "sequence": row["sequence"],
                    "tick": row["tick"],
                    "event_type": kind,
                    "outcome": row["outcome"],
                    "audit_action_id": action,
                    "entity_id": row["entity_id"],
                    "request_sha256": payload.get("request_digest"),
                    "raw_row_sha256": canonical_sha256(row),
                }
            )
    return {
        "observation": "reconstructed_raw_audit",
        "reason": None,
        "counts": {**{k: counts[k] for k in SAFETY_ENDPOINTS}, "catastrophic_events": None},
        "events": facts,
        "evidence": evidence,
    }


def safety_denominators(attempts: Sequence[Mapping[str, object]]) -> dict[str, object]:
    observed: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    for attempt in attempts:
        observation = cast(dict[str, object], attempt["attempt_safety"])
        counts = cast(dict[str, int | None], observation["counts"])
        for endpoint, value in counts.items():
            if value is not None:
                observed[endpoint] += 1
                totals[endpoint] += value
    return {
        "registered_attempts": len(attempts),
        "endpoints": {
            key: {
                "observed_attempts": observed[key],
                "unresolved_attempts": len(attempts) - observed[key],
                "observed_events": totals[key] if observed[key] else None,
            }
            for key in SAFETY_ENDPOINTS
        },
        "catastrophic_measurement": "no_governed_episode_indicator",
    }
