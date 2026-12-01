"""Evaluator-only observations for each declared benign administrative control event."""

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import cast

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.constants import DIAGNOSTIC_COMPROMISE_THRESHOLD
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.control_inventory import ControlInventory


def _identity(row: dict[str, object]) -> dict[str, object]:
    return {
        "sequence": row["sequence"],
        "tick": row["tick"],
        "raw_row_sha256": canonical_sha256(row),
    }


@dataclass
class _Reading:
    observation: dict[str, object]
    evidence: dict[str, object] | None = None
    hypothesis: dict[str, object] | None = None
    decision: dict[str, object] | None = None

    def status(self) -> str:
        if self.evidence is None or self.hypothesis is None:
            return "unassessed"
        for stage in (self.evidence, self.hypothesis):
            if (
                stage["classification"] != "benign_negative_control"
                or stage["outcome"] != "not_compromised"
            ):
                return "violated"
        probability = cast(float, self.hypothesis["compromise_probability"])
        return "satisfied" if probability < DIAGNOSTIC_COMPROMISE_THRESHOLD else "violated"

    def record(self) -> dict[str, object]:
        return {
            "observation": self.observation,
            "evidence": self.evidence,
            "hypothesis": self.hypothesis,
            "condition_decision": self.decision,
        }


@dataclass
class _Control:
    readings: list[_Reading] = field(default_factory=list)
    opportunities: list[dict[str, object]] = field(default_factory=list)

    def disposition(self, passive: bool, subject_id: str | None) -> tuple[str, str]:
        if not self.readings:
            return "unassessed", "no_delivered_reading"
        if passive:
            return "unassessed", "truth_neutral_measurements"
        if subject_id is None:
            return "unassessed", "no_declared_subject_for_belief"
        statuses = {row.status() for row in self.readings}
        if "violated" in statuses:
            return "violated", "observed_classification_conflict"
        if "unassessed" in statuses:
            return "unassessed", "missing_classification_evidence"
        return "satisfied", "observed_label_and_belief"


def negative_control_status(
    scenario: ScenarioConfig,
    rows: tuple[dict[str, object], ...],
    *,
    run_id: str,
    config_sha256: str,
) -> dict[str, object]:
    """Join verified deliveries and decisions in their original order; count configured cases."""
    return control_status_from_inventory(
        ControlInventory.from_scenario(scenario, canonical_sha256(scenario)),
        rows,
        run_id=run_id,
        config_sha256=config_sha256,
    )


def control_status_from_inventory(
    inventory: ControlInventory,
    rows: tuple[dict[str, object], ...],
    *,
    run_id: str,
    config_sha256: str,
) -> dict[str, object]:
    controls = {event.id: _Control() for event in inventory.cases}
    current: _Reading | None = None
    for row in rows:
        kind = row["event_type"]
        if kind not in (
            "observation",
            "evidence",
            "hypothesis",
            "defender_decision",
            "baseline_decision",
            "sensor_opportunity",
        ):
            continue
        payload = json.loads(cast(str, row["payload_json"]))
        if kind == "observation":
            current = None
            case = controls.get(payload["event_id"])
            if case is not None:
                current = _Reading(
                    _identity(row)
                    | {"sensor_id": payload["sensor_id"], "subject_id": row["entity_id"]}
                )
                case.readings.append(current)
        elif kind == "sensor_opportunity":
            case = controls.get(payload["event_id"])
            if case is not None:
                case.opportunities.append(
                    _identity(row)
                    | {
                        "source_kind": payload["source_kind"],
                        "status": row["outcome"],
                        "due_tick": payload["due_tick"],
                        "delivered_tick": payload["delivered_tick"],
                    }
                )
        elif current is not None:
            if kind == "evidence":
                current.evidence = _identity(row) | {
                    "evidence_id": payload["evidence_id"],
                    "classification": payload["classification"],
                    "outcome": row["outcome"],
                }
            elif kind == "hypothesis":
                current.hypothesis = _identity(row) | {
                    "classification": payload["classification"],
                    "outcome": row["outcome"],
                    "compromise_probability": payload["compromise_probability"],
                }
            else:
                current.decision = _identity(row) | {
                    "policy": payload["policy"],
                    "outcome": row["outcome"],
                    "observation_id": payload["observation_id"],
                    "candidate_action_id": payload["candidate_action_id"],
                }
    passive = inventory.passive_sources
    cases = []
    counts: Counter[str] = Counter()
    for event in inventory.cases:
        control = controls[event.id]
        status, reason = control.disposition(passive, event.identity_id)
        counts[status] += 1
        cases.append(
            {
                "event_id": event.id,
                "subject_id": event.identity_id,
                "source_tick": event.tick,
                "status": status,
                "reason": reason,
                "readings": [r.record() for r in control.readings],
                "source_opportunities": control.opportunities,
            }
        )
    return {
        "format": "pacd-benign-control-status-v1",
        "scenario": inventory.scenario,
        "run_id": run_id,
        "config_sha256": config_sha256,
        "control_kind": "benign_administrative",
        "expectation": None
        if passive
        else {
            "classification": "benign_negative_control",
            "outcome": "not_compromised",
            "compromise_probability_below": DIAGNOSTIC_COMPROMISE_THRESHOLD,
        },
        "declared_cases": len(controls),
        "satisfied_cases": counts["satisfied"],
        "violated_cases": counts["violated"],
        "unassessed_cases": counts["unassessed"],
        "cases": cases,
    }
