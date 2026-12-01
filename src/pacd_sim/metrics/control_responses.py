"""Link declared benign cases to their submitted response and observed binary mission effects."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.metrics.negative_controls import control_status_from_inventory
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.control_inventory import ControlInventory
from pacd_sim.reproducibility.episode_observations import validate_episode_observations
from pacd_sim.reproducibility.policy_trace import policy_observations
from pacd_sim.reproducibility.reading_bindings import validate_reading_bindings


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


def _mission_counts(payload: dict[str, Any]) -> tuple[int, int]:
    before, after = payload["availability_before"], payload["availability_after"]
    continuity = payload["mission_continuity"]
    continued, interrupted, restored, down = (
        continuity[name]
        for name in (
            "continued_mission_count",
            "interrupted_mission_count",
            "restored_mission_count",
            "unavailable_throughout_mission_count",
        )
    )
    observed = (
        before["mission_count"],
        before["operational_mission_count"],
        after["mission_count"],
        after["operational_mission_count"],
        continued,
        interrupted,
        restored,
        down,
    )
    if (
        any(type(n) is not int or n < 0 for n in observed)
        or before["mission_count"] != after["mission_count"]
        or continued + interrupted + restored + down != before["mission_count"]
        or continued + interrupted != before["operational_mission_count"]
        or continued + restored != after["operational_mission_count"]
    ):
        raise ValueError("Mission continuity counts contradict the before and after observations")
    return interrupted, restored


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
    dispatched: dict[
        tuple[object, object, object], tuple[SubmittedResponse, dict[str, Any], object]
    ] = {}
    restorations: dict[tuple[object, object, object], tuple[object, object]] = {}
    measured = set()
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
            ] = dispatch_sequences[i], payload, row["tick"]
        elif kind == "guarded_review" and row["outcome"] == "rolled_back":
            payload = json.loads(str(row["payload_json"]))
            restorations[row["action_id"], row["entity_id"], payload["request_digest"]] = (
                row["tick"],
                payload["rollback"]["restored_state_digest"],
            )
        elif kind == "mission_effect" or (
            kind == "guarded_review" and row["outcome"] == "mission_effect"
        ):
            payload = json.loads(str(row["payload_json"]))
            ref = payload.get("request_digest", payload.get("execution_id"))
            key = (row["action_id"], row["entity_id"], ref)
            dispatch = dispatched.get(key)
            if dispatch is None:
                raise ValueError("Mission effect does not identify its preceding dispatch")
            origin_response, original, tick = dispatch
            stage = payload.get("stage", "execution")
            if stage == "execution":
                transition = original["state_before_digest"], original["state_after_digest"]
            elif stage == "rollback" and key in restorations:
                tick, restored_state = restorations[key]
                transition = original["state_after_digest"], restored_state
            else:
                raise ValueError("Mission effect lacks its original observed execution or rollback")
            if (
                (key, stage) in measured
                or row["tick"] != tick
                or transition != (payload["state_before_digest"], payload["state_after_digest"])
            ):
                raise ValueError("Mission effect does not reconcile to the original transition")
            measured.add((key, stage))
            interrupted, restored = _mission_counts(payload)
            origin_response.effects.append(
                {
                    "sequence": i,
                    "tick": row["tick"],
                    "stage": stage,
                    "interrupted_missions": interrupted,
                    "restored_missions": restored,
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


# Each dimension partitions the same ordered declarations. Ordinals keep every
# encoded scalar bounded even when all 100 configured cases share one outcome.
CONTROL_GROUPS = {
    "classification_status": {
        "satisfied": "benign_classification_satisfied_indices",
        "violated": "benign_classification_violated_indices",
        "unassessed": "benign_classification_unassessed_indices",
    },
    "response_status": {
        "observed_adverse_response": "benign_response_interrupted_indices",
        "no_observed_adverse_response": "benign_response_no_observed_adverse_indices",
        "unassessed": "benign_response_unassessed_indices",
    },
}


def native_control_fields(rows: list[dict[str, object]]) -> dict[str, object]:
    if rows[-1]["event_type"] != "manifest" or any(
        r["event_type"] == "manifest" for r in rows[:-1]
    ):
        raise ValueError("Benign control inventory requires one final raw manifest event")
    terminal = json.loads(str(rows[-1]["payload_json"]))
    expected_keys = {"event_chain_status", "manifest_format", "evaluator_scenario"}
    if rows[-1]["raw_event_format"] == "episode_process_v1":
        expected_keys.add("process_observation")
    if rows[-1]["raw_event_format"] in ("episode_burden_v1", "episode_process_v1"):
        expected_keys.add("evaluator_condition")
    if (
        rows[-1]["outcome"] != "artifact_generation_started"
        or terminal.keys() != expected_keys
        or terminal["event_chain_status"] != "COMPLETED"
        or terminal["manifest_format"] != "canonical_json"
    ):
        raise ValueError("Invalid terminal evaluator event or declaration fields")
    declaration = terminal["evaluator_scenario"]
    digest = canonical_sha256(declaration)
    if digest != rows[0]["scenario_id"]:
        raise ValueError("Evaluator scenario does not match the original scenario identity")
    scenario = ScenarioConfig.model_validate(declaration)
    validate_reading_bindings(scenario, rows)
    validate_episode_observations(scenario, rows)
    inventory = ControlInventory.from_scenario(scenario, digest)
    status = control_status_from_inventory(
        inventory,
        tuple(rows),
        run_id=str(rows[0]["run_id"]),
        config_sha256=str(rows[0]["config_hash"]),
    )
    cases = cast(list[dict[str, object]], control_responses(status, rows)["cases"])
    fields: dict[str, object] = {
        "benign_case_count": len(cases),
        "benign_inventory_sha256": canonical_sha256(inventory),
    }
    for dimension, statuses in CONTROL_GROUPS.items():
        for value, name in statuses.items():
            fields[name] = json.dumps(
                [i for i, case in enumerate(cases) if case[dimension] == value],
                separators=(",", ":"),
            )
    return fields


def validate_control_partitions(row: Mapping[str, object], count: int) -> None:
    if count > 100:
        raise ValueError("Benign case count exceeds the governed declaration bound")
    for group in CONTROL_GROUPS.values():
        members: list[int] = []
        for name in group.values():
            encoded = row[name]
            if not isinstance(encoded, str) or len(encoded) > 291:
                raise ValueError("Benign case ordinal list exceeds its bound")
            indices = json.loads(encoded)
            if (
                not isinstance(indices, list)
                or any(type(i) is not int or not 0 <= i < count for i in indices)
                or indices != sorted(set(indices))
                or json.dumps(indices, separators=(",", ":")) != encoded
            ):
                raise ValueError("Invalid benign case ordinals")
            members.extend(indices)
        if sorted(members) != list(range(count)):
            raise ValueError("Benign case statuses must partition the original declarations")
