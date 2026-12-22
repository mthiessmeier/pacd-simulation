"""Retrospective age of the initiating reading at each replayed static review stage."""

import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any, cast

from pacd_sim.evidence.context import MAX_AGE_TICKS
from pacd_sim.metrics.fractions import fraction

type Row = Mapping[str, object]


def _population(ages: Counter[str]) -> dict[str, object]:
    return {
        "total": ages.total(),
        "fresh": ages["fresh"],
        "stale": ages["stale"],
        "stale_fraction": fraction(ages["stale"], ages.total(), "fraction_of_observed_stages"),
    }


def _stages(
    events: list[Row], measured: int, decision: Row, ages: dict[str, Counter[str]]
) -> list[dict[str, object]]:
    history = []
    for row in events:
        sequence = cast(int, row["sequence"])
        tick = int(cast(float, row["tick"]))
        if sequence <= cast(int, decision["sequence"]) or tick < cast(float, decision["tick"]):
            raise ValueError("Review action precedes its initiating decision")
        age = tick - measured
        freshness = "stale" if age > MAX_AGE_TICKS else "fresh"
        kind, outcome = row["event_type"], row["outcome"]
        if kind == "candidate_action":
            ages["candidates"][freshness] += 1
        elif kind == "guarded_review":
            if outcome in ("approved", "denied"):
                ages["review_responses"][freshness] += 1
            elif outcome == "executed":
                ages["executions"][freshness] += 1
        payload = json.loads(str(row["payload_json"]))
        policy = payload.get("policy_decision") or {}
        history.append(
            {
                "sequence": sequence,
                "event_type": kind,
                "tick": tick,
                "age_ticks": age,
                "freshness": freshness,
                "outcome": outcome,
                "disposition": row["disposition"],
                "request_digest": payload.get("request_digest"),
                "execution_id": payload.get("execution_id"),
                "reviewed_action_id": policy.get("action_id"),
                "policy_decision_id": policy.get("id", payload.get("policy_decision_id")),
                "prestate_matches": payload.get("prestate_matches"),
                "timely": payload.get("timely"),
                "broker_disposition": payload.get("disposition"),
                "state_before_digest": payload.get("state_before_digest"),
                "state_after_digest": payload.get("state_after_digest"),
            }
        )
    return history


def passive_attribution(
    rows: Sequence[Row], origins: Sequence[Mapping[str, Any]]
) -> dict[str, object]:
    """Follow authenticated identities, never the most recent signal for the same subject."""
    delivered = {o["observation_id"]: o for o in origins if o["status"] == "delivered"}
    actions: dict[str, list[Row]] = defaultdict(list)
    evidence: dict[str, tuple[Row, Row]] = {}
    decisions = []
    for i, row in enumerate(rows):
        if row["action_id"]:
            actions[str(row["action_id"])].append(row)
        if row["event_type"] == "evidence":
            # The verified processing chain is observation, evidence, state, belief, decision.
            key = json.loads(str(row["payload_json"]))["evidence_id"]
            if key in evidence or i + 2 >= len(rows) or rows[i + 2]["event_type"] != "hypothesis":
                raise ValueError("Unbound or duplicated evidence")
            evidence[key] = row, rows[i + 2]
        elif row["event_type"] == "baseline_decision":
            decisions.append(row)

    ages: dict[str, Counter[str]] = defaultdict(Counter)
    readings = []
    for decision in decisions:
        data = json.loads(str(decision["payload_json"]))
        oid = data["observation_id"]
        source = delivered.pop(oid, None)
        eid = "evidence-" + oid
        chain = evidence.pop(eid, None)
        if source is None or chain is None:
            raise ValueError("Missing delivered origin for review decision")
        item, belief = chain
        acquired, arrived = source["measured_tick"], source["delivered_tick"]
        if not (
            acquired <= arrived == item["tick"] == belief["tick"] == decision["tick"]
            and source["observation_sequence"] < item["sequence"]
            and cast(int, item["sequence"])
            < cast(int, belief["sequence"])
            < cast(int, decision["sequence"])
        ):
            raise ValueError("Review evidence is out of order")
        candidate = data["candidate_action_id"]
        events = actions.pop(candidate, [])
        if candidate and (not events or events[0]["event_type"] != "candidate_action"):
            raise ValueError("Missing candidate for submitted reading")
        details = json.loads(str(item["payload_json"]))
        readings.append(
            {
                "sensor_id": source["sensor_id"],
                "event_id": source["event_id"],
                "observation_id": oid,
                "observation_sequence": source["observation_sequence"],
                "observation_sha256": data["observation_sha256"],
                "measured_tick": acquired,
                "delivered_tick": arrived,
                "evidence_id": eid,
                "evidence_sequence": item["sequence"],
                "integrity": details["integrity"],
                "confidence": details["confidence"],
                "belief_sequence": belief["sequence"],
                "compromise_probability": json.loads(str(belief["payload_json"]))[
                    "compromise_probability"
                ],
                "decision_sequence": decision["sequence"],
                "decision_outcome": decision["outcome"],
                "candidate_action_id": candidate,
                "action_events": _stages(events, acquired, decision, ages),
            }
        )
    if actions or evidence or delivered:
        raise ValueError("Unmatched observation, evidence or action in review history")
    return {
        "readings": readings,
        "candidates": _population(ages["candidates"]),
        "review_responses": _population(ages["review_responses"]),
        "executions": _population(ages["executions"]),
    }
