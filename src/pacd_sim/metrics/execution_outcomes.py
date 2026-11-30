"""Join simulated dispatches to independently replayed verification and rollback evidence."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TypedDict, cast

from pacd_sim.reproducibility.canonical import canonical_sha256


class ObservedOutcomes(TypedDict):
    format: str
    scope: str
    reason: None
    known_execution_count: int
    whole_episode_execution_count: int | None
    verification_counts: dict[str, int]
    rollback_counts: dict[str, int]
    executions: list[dict[str, object]]
    non_dispatch: list[dict[str, object]]
    evidence: dict[str, object]


def unresolved_execution_outcomes(reason: str) -> dict[str, object]:
    return {
        "format": "pacd-observed-execution-outcomes-v1",
        "scope": "unresolved",
        "reason": reason,
        "known_execution_count": None,
        "whole_episode_execution_count": None,
        "verification_counts": None,
        "rollback_counts": None,
        "executions": [],
        "non_dispatch": [],
        "evidence": None,
    }


@dataclass
class Dispatch:
    execution_id: str
    action_id: str
    referral_id: str
    entity_id: str
    request_sha256: str | None
    sequence: int
    tick: float
    row_sha256: str
    prestate_sha256: str
    verification: dict[str, object] | None = None
    rollback: dict[str, object] | None = None


def _reference(row: Mapping[str, object]) -> dict[str, object]:
    return {
        "sequence": row["sequence"],
        "tick": row["tick"],
        "raw_row_sha256": canonical_sha256(row),
    }


def execution_outcomes(
    rows: Sequence[Mapping[str, object]],
    evidence: Mapping[str, object],
    *,
    prefix: bool,
    rollback_enabled: bool | None,
) -> ObservedOutcomes:
    executions: dict[tuple[str | None, str], Dispatch] = {}
    non_dispatch: list[dict[str, object]] = []
    refused: dict[tuple[str | None, str], str] = {}
    requests: dict[str, str] = {}
    for row in rows:
        kind, outcome = row["event_type"], row["outcome"]
        if kind not in {"simulated_execution", "verification", "guarded_review"}:
            continue
        data = json.loads(str(row["payload_json"]))
        request = data.get("request_digest") if kind == "guarded_review" else None
        action = str(row["action_id"])
        if kind == "guarded_review" and outcome == "pending":
            if not isinstance(request, str) or request in requests:
                raise ValueError("Missing or duplicate admitted request in reconstructed evidence")
            requests[request] = data["binding"]["action"]["id"]
            continue
        if (
            kind == "verification"
            and outcome == "not_executed"
            or (
                kind == "guarded_review"
                and outcome in {"unauthorized", "execution_failed", "authorization_failed"}
            )
        ):
            if outcome == "execution_failed" and isinstance(data.get("execution_id"), str):
                refused[(request, data["execution_id"])] = action
            non_dispatch.append(
                _reference(row)
                | {
                    "audit_action_id": action,
                    "request_sha256": request,
                    "execution_id": data.get("execution_id"),
                    "outcome": outcome,
                }
            )
            continue
        if kind == "simulated_execution" or (kind == "guarded_review" and outcome == "executed"):
            execution_id = data["execution_id"]
            key = (request, execution_id)
            if key in executions:
                raise ValueError("Duplicate simulated dispatch in reconstructed evidence")
            governed = requests[request] if request is not None else action
            if request is not None and data["policy_decision"]["action_id"] != governed:
                raise ValueError("Simulated dispatch differs from its admitted action")
            executions[key] = Dispatch(
                execution_id,
                governed,
                action,
                str(row["entity_id"]),
                request,
                cast(int, row["sequence"]),
                cast(float, row["tick"]),
                canonical_sha256(row),
                data["state_before_digest"],
            )
            continue
        reviewing = kind == "guarded_review"
        is_rollback = reviewing and outcome in {"rolled_back", "rollback_failed"}
        is_verification = kind == "verification" or (
            reviewing and outcome in {"verified", "verification_failed"}
        )
        if not is_verification and not is_rollback:
            continue
        nested = "rollback" if is_rollback else "verification"
        record = data.get(nested, data)
        if not isinstance(record, dict):
            raise ValueError("Execution outcome has no structured result")
        execution_id = record.get("execution_id")
        if not isinstance(execution_id, str) or not execution_id:
            raise ValueError("Execution outcome lacks an execution identifier")
        item = executions.get((request, execution_id))
        if item is None:
            # A refused broker result can itself be checked. It supplies no successful dispatch.
            if reviewing and refused.get((request, execution_id)) == action:
                non_dispatch.append(
                    _reference(row)
                    | {
                        "audit_action_id": action,
                        "request_sha256": request,
                        "execution_id": execution_id,
                        "outcome": outcome,
                    }
                )
                continue
            raise ValueError("Execution outcome lacks an attributable dispatch")
        if (
            item.referral_id != action
            or str(row["entity_id"]) != item.entity_id
            or row["tick"] != item.tick
            or record.get("action_id", item.action_id) != item.action_id
            or (
                nested in data
                and (type(record.get("tick")) is not int or record["tick"] != item.tick)
            )
        ):
            raise ValueError("Execution outcome differs from its original action, subject or tick")
        ref = _reference(row) | {
            "record_id": record.get("id", record.get("verification_id")),
            "error_type": data.get("error_type"),
        }
        if nested in data or not reviewing:
            if ref["record_id"] != f"{nested}-{item.execution_id}" or (
                reviewing
                and (
                    record.get("source") != "synthetic" or record.get("action_id") != item.action_id
                )
            ):
                raise ValueError("Execution outcome does not identify its original result")
        elif outcome in {"verified", "rolled_back"} or not isinstance(ref["error_type"], str):
            raise ValueError("Execution outcome lacks its observed result or error")
        if is_rollback:
            if item.rollback is not None or item.verification is None:
                raise ValueError("Duplicate or out-of-order rollback result")
            restored = (
                data.get("exact_prestate_restored") is True
                and record.get("disposition") == "ROLLED_BACK"
                and record.get("restored_state_digest") == item.prestate_sha256
            )
            if type(data.get("exact_prestate_restored")) is not bool or (
                (outcome == "rolled_back") != restored
                or (outcome == "rollback_failed" and data["exact_prestate_restored"])
            ):
                raise ValueError("Rollback claim differs from the original execution state")
            item.rollback = ref | {"status": "restored" if restored else "failed"}
        else:
            if item.verification is not None or item.rollback is not None:
                raise ValueError("Duplicate execution verification")
            verified = (
                record.get("state_hashes_valid") is True
                and record.get("expected_effect_observed") is True
                and (
                    not reviewing
                    or (
                        record.get("disposition") == "VERIFIED"
                        and data.get("dispatch_prestate_matches") is True
                    )
                )
            )
            if (
                outcome not in {"verified", "verification_failed"}
                or (outcome == "verified") != verified
            ):
                raise ValueError("Verification outcome contradicts its observed checks")
            item.verification = ref | {"status": "verified" if verified else "failed"}
    facts: list[dict[str, object]] = []
    verification_counts: Counter[str] = Counter()
    rollback_counts: Counter[str] = Counter()
    for item in executions.values():
        missing = "not_observed_in_prefix" if prefix else "not_observed"
        rollback = item.rollback or {
            "status": missing
            if item.request_sha256 and (prefix or rollback_enabled is not False)
            else "not_requested"
        }
        verification = item.verification or {"status": missing}
        verification_counts[str(verification["status"])] += 1
        rollback_counts[str(rollback["status"])] += 1
        facts.append(
            {
                "execution_id": item.execution_id,
                "governed_action_id": item.action_id,
                "audit_action_id": item.referral_id,
                "request_sha256": item.request_sha256,
                "sequence": item.sequence,
                "tick": item.tick,
                "raw_row_sha256": item.row_sha256,
                "verification": verification,
                "rollback": rollback,
            }
        )
    return {
        "format": "pacd-observed-execution-outcomes-v1",
        "scope": "reconstructed_prefix" if prefix else "reconstructed_episode",
        "reason": None,
        "known_execution_count": len(facts),
        "whole_episode_execution_count": None if prefix else len(facts),
        "verification_counts": dict(sorted(verification_counts.items())),
        "rollback_counts": dict(sorted(rollback_counts.items())),
        "executions": facts,
        "non_dispatch": non_dispatch,
        "evidence": dict(evidence),
    }
