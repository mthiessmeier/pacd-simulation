"""Attribute verified review referrals to the original delivered measurements."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from pacd_sim.evidence.context import MAX_AGE_TICKS, EvidenceReading, evidence_trace
from pacd_sim.metrics.execution_outcomes import execution_outcomes
from pacd_sim.metrics.sensing_freshness import _ages, _Support

type Row = Mapping[str, object]


def _stage(actions: list[dict[str, object]]) -> dict[str, object]:
    """Show disposition counts while retaining every original observation."""
    counts = Counter(row["classification"] for row in actions)
    return {
        "actions": actions,
        "total_count": len(actions),
        "fresh_count": counts["fresh"],
        "stale_count": counts["stale"],
        "unknown_count": counts["unknown"],
    }


# Pin the evaluated v1 contracts independently of the policy under test.
CORROBORATED_V1 = "pacd_corroborated_review_v1"
REVIEW_CONDITIONS = ("static_signal_review_v1", CORROBORATED_V1)
CORROBORATION_GAP_V1 = 3
ELEVATED_SIGNAL_V1 = 0.75


@dataclass(frozen=True)
class _Source:
    reading: EvidenceReading
    sequence: int
    decision_sequence: int
    observation_sha256: str

    def describe(self) -> dict[str, object]:
        # No scenario labels, raw observation identifiers or truth-derived confidence.
        return {
            "observation_sequence": self.sequence,
            "decision_sequence": self.decision_sequence,
            "observation_sha256": self.observation_sha256,
            **self.reading.model_dump(mode="json"),
        }


@dataclass(frozen=True)
class _Reliance:
    current: _Source
    prior: _Source | None
    prefix_sha256: str


def _reliance(
    rows: Sequence[Row], readings: tuple[EvidenceReading, ...], condition: str
) -> dict[str, _Reliance]:
    """The corroboration clock records the last elevated delivery, including ties."""
    elevated: dict[str, _Source] = {}
    proposed: dict[str, _Reliance] = {}
    delivered = 0
    sequence: int | None = None
    contextual = condition == CORROBORATED_V1
    for row in rows:
        kind = row["event_type"]
        if kind == "observation":
            if sequence is not None or delivered >= len(readings):
                raise ValueError("Review delivery does not have a unique decision")
            sequence = cast(int, row["sequence"])
            delivered += 1
        elif kind in {"baseline_decision", "defender_decision"}:
            if sequence is None:
                raise ValueError("Review decision has no delivered observation")
            data = json.loads(str(row["payload_json"]))
            current = readings[delivered - 1]
            subject = current.subject_id
            if (
                data["policy"] != condition
                or (subject or "synthetic-unknown") != row["entity_id"]
                or current.delivered_tick != row["tick"]
                or sequence >= cast(int, row["sequence"])
            ):
                raise ValueError("Review decision does not describe the delivered measurement")
            source = _Source(
                current, sequence, cast(int, row["sequence"]), data["observation_sha256"]
            )
            sequence = None
            prior = None
            if contextual and subject is not None and subject != "synthetic-unknown":
                previous = elevated.get(subject)
                if (
                    previous is not None
                    and previous.reading.delivered_tick == data.get("previous_elevated_tick")
                    and current.delivered_tick - previous.reading.delivered_tick
                    <= CORROBORATION_GAP_V1
                ):
                    prior = previous
                if current.signal >= ELEVATED_SIGNAL_V1:
                    elevated[subject] = source
                else:
                    elevated.pop(subject, None)
            referral = data["candidate_action_id"]
            if referral is not None:
                if row["outcome"] != "proposed" or referral in proposed:
                    raise ValueError("Review referral is ambiguous")
                trace = evidence_trace(readings[:delivered])
                proposed[referral] = _Reliance(source, prior, str(trace["trace_sha256"]))
    if sequence is not None or delivered != len(readings):
        raise ValueError("Unmatched review observation")
    return proposed


def _at_stage(reliance: _Reliance | None, tick: int, contextual: bool) -> dict[str, object]:
    prior = None if reliance is None else reliance.prior
    support = None
    if reliance is not None:
        current = reliance.current.reading
        support = _Support(
            current.delivered_tick,
            current.measured_tick,
            None if prior is None else prior.reading.measured_tick,
            reliance.prefix_sha256,
        )
    return {
        **_ages(support, tick, contextual),
        "current": None if reliance is None else reliance.current.describe(),
        "reference": None if prior is None else prior.describe(),
    }


def review_freshness_metrics(
    rows: Sequence[Row],
    readings: tuple[EvidenceReading, ...],
    condition: str,
    *,
    rollback_enabled: bool,
) -> dict[str, object]:
    """Read a complete independent replay. Never score a missing or failed episode."""
    if condition not in REVIEW_CONDITIONS:
        raise ValueError("Review freshness requires a static or corroborated review")
    contextual = condition == CORROBORATED_V1
    proposed = _reliance(rows, readings, condition)
    referrals: dict[str, _Reliance | None] = {}
    candidates: list[dict[str, object]] = []
    for row in rows:
        if row["event_type"] != "candidate_action":
            continue
        referral = str(row["action_id"])
        if referral in referrals:
            raise ValueError("Duplicate review candidate")
        source = proposed.get(referral)
        if source is not None and source.current.decision_sequence >= cast(int, row["sequence"]):
            raise ValueError("Review candidate predates its decision")
        referrals[referral] = source
        candidates.append(
            {
                "referral_id": referral,
                "action_id": referral,
                "sequence": row["sequence"],
                **_at_stage(source, int(cast(float, row["tick"])), contextual),
            }
        )

    dispatches = execution_outcomes(rows, {}, prefix=False, rollback_enabled=rollback_enabled)
    executions: list[dict[str, object]] = []
    for dispatch in dispatches["executions"]:
        referral = str(dispatch["audit_action_id"])
        verification = cast(Row, dispatch["verification"])
        rollback = cast(Row, dispatch["rollback"])
        if (
            referral not in referrals
            or dispatch["request_sha256"] is None
            or verification["status"] != "verified"
            or rollback["status"] != ("restored" if rollback_enabled else "not_requested")
        ):
            raise ValueError("Review execution lacks a complete verified disposition")
        executions.append(
            {
                "referral_id": referral,
                "action_id": dispatch["governed_action_id"],
                "sequence": dispatch["sequence"],
                "request_digest": dispatch["request_sha256"],
                "execution_id": dispatch["execution_id"],
                "verification_id": verification["record_id"],
                "verification_sequence": verification["sequence"],
                "rollback_status": rollback["status"],
                "rollback_id": rollback.get("record_id"),
                "rollback_sequence": rollback.get("sequence"),
                **_at_stage(referrals[referral], int(cast(float, dispatch["tick"])), contextual),
            }
        )
    return {
        "format": "pacd-review-freshness-v1",
        "condition": condition,
        "freshness_policy": "evidence_context_v1",
        "max_age_ticks": MAX_AGE_TICKS,
        "requires_reference": contextual,
        "candidate": _stage(candidates),
        "execution": _stage(executions),
    }
