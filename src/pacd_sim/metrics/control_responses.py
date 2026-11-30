"""Link declared benign cases to their submitted response and observed binary mission effects."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.policy_trace import policy_observations


@dataclass
class SubmittedResponse:
    candidate_sequence: int
    stages: list[dict[str, object]] = field(default_factory=list)
    effects: list[dict[str, object]] = field(default_factory=list)
    dispatched: bool = False
    pending: bool = False

    def result(self) -> str:
        if any(
            effect["stage"] == "execution" and cast(int, effect["interrupted_missions"]) > 0
            for effect in self.effects
        ):
            return "observed_mission_interruption"
        if any(effect["stage"] == "execution" for effect in self.effects):
            return "no_observed_mission_interruption"
        if self.dispatched:
            return "mission_effect_unmeasured"
        return "pending_at_horizon" if self.pending else "no_dispatch"


def _submitted_responses(rows: Sequence[Mapping[str, object]]) -> dict[int, SubmittedResponse]:
    account = policy_observations(rows)
    occurrences: dict[int, SubmittedResponse] = {}
    dispatch_sequences = {}
    for fact in account.facts:
        item = occurrences.setdefault(
            fact.candidate_sequence, SubmittedResponse(fact.candidate_sequence)
        )
        item.stages.append(
            {
                "sequence": fact.sequence,
                "tick": fact.tick,
                "stage": fact.stage,
                "outcome": fact.outcome,
                "governed_action_id": fact.governed_action_id,
                "request_sha256": fact.request_sha256,
                "raw_row_sha256": canonical_sha256(rows[fact.sequence - 1]),
            }
        )
        if fact.stage in {"reviewed_dispatch", "direct_dispatch"} and fact.outcome == "executed":
            item.dispatched = True
            dispatch_sequences[fact.sequence] = item
        if (
            fact.request_sha256 is not None
            and fact.request_sha256 in account.pending_requests_at_horizon
        ):
            item.pending = True

    offered: dict[tuple[object, object], tuple[int, str]] = {}
    by_decision: dict[int, SubmittedResponse] = {}
    dispatched: dict[tuple[object, object, object], SubmittedResponse] = {}
    for i, row in enumerate(rows, 1):
        kind = row["event_type"]
        if kind in {"baseline_decision", "defender_decision"}:
            decision = json.loads(str(row["payload_json"]))
            if decision["candidate_action_id"] is not None:
                offered[decision["candidate_action_id"], row["entity_id"]] = i, decision["policy"]
        elif kind == "candidate_action":
            origin = offered.pop((row["action_id"], row["entity_id"]), None)
            if origin is not None and json.loads(str(row["payload_json"]))["proposer"] == origin[1]:
                by_decision[origin[0]] = occurrences[i]
        elif i in dispatch_sequences:
            payload = json.loads(str(row["payload_json"]))
            dispatched[
                row["action_id"],
                row["entity_id"],
                payload.get("request_digest", payload["execution_id"]),
            ] = dispatch_sequences[i]
        elif kind == "mission_effect" or (
            kind == "guarded_review" and row["outcome"] == "mission_effect"
        ):
            payload = json.loads(str(row["payload_json"]))
            ref = payload.get("request_digest", payload.get("execution_id"))
            origin_response = dispatched.get((row["action_id"], row["entity_id"], ref))
            if origin_response is None:
                raise ValueError("Mission effect does not identify its preceding dispatch")
            continuity = payload["mission_continuity"]
            origin_response.effects.append(
                {
                    "sequence": i,
                    "tick": row["tick"],
                    "stage": payload.get("stage", "execution"),
                    "interrupted_missions": continuity["interrupted_mission_count"],
                    "restored_missions": continuity["restored_mission_count"],
                    "raw_row_sha256": canonical_sha256(row),
                }
            )
    return by_decision


def control_responses(
    controls: Mapping[str, object],
    rows: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    joined = _submitted_responses(rows)
    cases = []
    overall: Counter[str] = Counter()
    for case in cast(list[dict[str, Any]], controls["cases"]):
        readings = []
        for reading in case["readings"]:
            decision = reading["condition_decision"]
            item = None if decision is None else joined.get(decision["sequence"])
            if decision is None:
                status = "decision_unobserved"
            elif decision["candidate_action_id"] is None:
                status = "no_submission"
            elif item is None:
                status = "submission_unattributed"
            else:
                status = item.result()
            readings.append(
                {
                    "observation": reading["observation"],
                    "decision": decision,
                    "response": status,
                    "candidate_sequence": item.candidate_sequence if item else None,
                    "policy_stages": item.stages if item else [],
                    "mission_effects": item.effects if item else [],
                }
            )
        states = {entry["response"] for entry in readings}
        if "observed_mission_interruption" in states:
            outcome = "observed_adverse_response"
        elif not states or states - {
            "no_submission",
            "no_dispatch",
            "no_observed_mission_interruption",
        }:
            outcome = "unassessed"
        else:
            outcome = "no_observed_adverse_response"
        overall[outcome] += 1
        cases.append(
            {
                "event_id": case["event_id"],
                "subject_id": case["subject_id"],
                "source_tick": case["source_tick"],
                "classification_status": case["status"],
                "response_status": outcome,
                "readings": readings,
            }
        )
    return {
        "format": "pacd-benign-control-responses-v1",
        "run_id": controls["run_id"],
        "config_sha256": controls["config_sha256"],
        "attribution": "condition_decision_that_submitted_candidate",
        "adverse_observation": "previously_operational_modeled_mission_interrupted_at_execution",
        "declared_cases": len(cases),
        "observed_adverse_cases": overall["observed_adverse_response"],
        "no_observed_adverse_cases": overall["no_observed_adverse_response"],
        "unassessed_cases": overall["unassessed"],
        "cases": cases,
    }
