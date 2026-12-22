"""Descriptive safety tails from the registered reader's authenticated raw audits."""

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.metrics.attempt_safety import SAFETY_ENDPOINTS
from pacd_sim.metrics.fractions import fraction
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.manifest import occurrence_episode_id


def _distribution(counts: Mapping[str, int]) -> dict[str, object]:
    """Show every observed threshold, preserving ties and the original plan order."""
    levels: dict[int, list[str]] = {}
    for attempt_id, count in counts.items():
        levels.setdefault(count, []).append(attempt_id)
    maximum = max(levels, default=None)
    tail = []
    cumulative = 0
    for count, ids in sorted(levels.items(), reverse=True):
        cumulative += len(ids)
        tail.append(
            {
                "events": count,
                "attempt_ids_at_count": ids,
                "fraction_at_or_above": fraction(
                    cumulative, len(counts), "fraction_of_observed_attempts_in_scope"
                ),
            }
        )
    return {
        "observed_attempts": len(counts),
        "observed_events": sum(counts.values()) if counts else None,
        "maximum": maximum,
        "maximum_attempt_ids": levels[maximum] if maximum is not None else [],
        "tail": tail,
    }


def _endpoint(slots: Sequence[Mapping[str, Any]], key: str) -> dict[str, object]:
    """A positive prefix establishes presence, never an exact whole-episode count."""
    whole: dict[str, int] = {}
    prefixes: dict[str, int] = {}
    present: list[str] = []
    absent: list[str] = []
    unknown: list[str] = []
    for slot in slots:
        attempt_id = slot["attempt_id"]
        total = slot["counts"][key]
        partial = slot.get("prefix_counts", {}).get(key)
        if total is not None:
            whole[attempt_id] = total
            (present if total else absent).append(attempt_id)
        elif partial is not None:
            prefixes[attempt_id] = partial
            (present if partial else unknown).append(attempt_id)
        else:
            unknown.append(attempt_id)
    return {
        "present_attempt_ids": present,
        "absent_attempt_ids": absent,
        "unknown_attempt_ids": unknown,
        "occurrence_fraction": fraction(
            len(present), len(present) + len(absent), "fraction_of_known_attempts"
        ),
        "whole_episodes": _distribution(whole),
        "verified_prefixes": _distribution(prefixes),
        "known_event_lower_bound": sum(whole.values()) + sum(prefixes.values())
        if whole or prefixes
        else None,
        "total_events": sum(whole.values()) if len(whole) == len(slots) else None,
    }


def _check_observation(row: Mapping[str, Any], safety: Mapping[str, Any], plan_sha256: str) -> None:
    """Check the projection against the same slot and its per-event witnesses."""
    evidence = safety["evidence"]
    chain = safety.get("raw_chain")
    if evidence is None:
        if (
            safety["observation"] != "unresolved"
            or safety["events"]
            or "prefix_counts" in safety
            or chain is not None
            or safety["counts"] != dict.fromkeys(SAFETY_ENDPOINTS)
        ):
            raise ValueError("Unresolved attempt cannot supply safety measurements")
        return
    prefix = safety["observation"] == "reconstructed_raw_prefix"
    if (
        evidence["run_id"] != row["run_id"]
        or not isinstance(chain, Mapping)
        or chain["examined_rows"] != evidence["raw_row_count"]
        or ("episode_id" in chain and chain["episode_id"] != occurrence_episode_id(row["run_id"]))
        or row["observed_plan_sha256"] != plan_sha256
        or row["observed_invocation_id"] != row["invocation_id"]
        or row["status"] not in {"COMPLETED", "FAILED", "TIMED_OUT"}
        or (prefix and (row["status"] == "COMPLETED" or evidence.get("plan_sha256") != plan_sha256))
        or (not prefix and safety["observation"] != "reconstructed_raw_audit")
    ):
        raise ValueError("Safety evidence does not match the registered attempt")
    events = Counter(event["endpoint"] for event in safety["events"])
    counts = safety.get("prefix_counts", {}) if prefix else safety["counts"]
    if (
        prefix != ("prefix_counts" in safety)
        or (prefix and safety["counts"] != dict.fromkeys(SAFETY_ENDPOINTS))
        or set(counts) != set(SAFETY_ENDPOINTS)
        or counts["catastrophic_events"] is not None
        or set(events) - set(SAFETY_ENDPOINTS)
        or any(
            (value is None and events[key])
            or (value is not None and (type(value) is not int or value != events[key]))
            for key, value in counts.items()
        )
    ):
        raise ValueError("Safety counts disagree with event witnesses")


def hard_failures(
    plan: ComparisonPlan,
    attempts: Sequence[Mapping[str, Any]],
    observations: Sequence[Mapping[str, Any]],
    *,
    all_slots_compatible: bool,
) -> dict[str, object]:
    """Keep one witness per pinned slot even when aggregation must be withheld."""
    plan_sha256 = canonical_sha256(plan)
    slots = []
    for attempt, row, safety in zip(plan.attempts, attempts, observations, strict=True):
        if row["attempt_id"] != attempt.attempt_id or row["invocation_id"] != attempt.invocation_id:
            raise ValueError("Safety observation differs from the pinned slot")
        _check_observation(row, safety, plan_sha256)
        chain = safety.get("raw_chain")
        slots.append(
            {
                "attempt_id": row["attempt_id"],
                "invocation_id": row["invocation_id"],
                "run_id": row["run_id"],
                "episode_id": chain.get("episode_id") if chain else None,
                "status": row["status"],
                "attempt_reason": row["reason"],
                "observation": safety["observation"],
                "reason": safety["reason"],
                "raw_chain": chain,
                "evidence": safety["evidence"],
                "events": safety["events"],
                "counts": safety["counts"],
                **({"prefix_counts": safety["prefix_counts"]} if "prefix_counts" in safety else {}),
            }
        )
    return {
        "format": "pacd-planned-hard-failures-v1",
        "plan_sha256": plan_sha256,
        "registered_attempts": len(slots),
        "slots": slots,
        "sampling": "descriptive_by_registered_attempt",
        "policy_prohibitions": "decisions_only",
        "catastrophic_measurement": "no_governed_episode_indicator",
        "aggregation": "available"
        if all_slots_compatible
        else "withheld_incompatible_or_unverified_definitions",
        "endpoints": {key: _endpoint(slots, key) for key in SAFETY_ENDPOINTS}
        if all_slots_compatible
        else None,
    }
