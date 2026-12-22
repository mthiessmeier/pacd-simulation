"""Retrospective, per-seed delay contrasts for the controlled passive diagnostic."""

import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.evidence.context import MAX_AGE_TICKS
from pacd_sim.metrics.fractions import fraction
from pacd_sim.metrics.passive_attribution import passive_attribution
from pacd_sim.reproducibility.canonical import canonical_sha256

_LEVELS = {"diagnostic_sensor_fabric": 0, "diagnostic_sensor_delayed": 2}
_HALF = {"diagnostic_sensor_half_delivery": 0, "diagnostic_sensor_half_delayed": 2}
# The axis is additional transit time. Even the reference has latency and loss.
_NOMINAL = {
    "identity": (1, 1.0),
    "endpoint": (3, 1.0),
    "saas": (0, 0.65),
    "cloud_service": (7, 1.0),
    "deception": (0, 1.0),
    "mission": (2, 0.5),
}


@dataclass(frozen=True)
class DelayInput:
    extra_ticks: int
    context_sha256: str
    raw_semantic_sha256: str
    measurement: dict[str, Any]
    half_delivery: bool = False


def delay_context(
    config: Mapping[str, Any], *, half_delivery: bool = False
) -> tuple[int, str] | None:
    """Remove only the enrolled name and six checked delays from the matching hash."""
    scenario = config["scenario"]
    extra = (_HALF if half_delivery else _LEVELS).get(scenario.get("name"))
    sources = scenario.get("observation_sources", [])
    if (
        extra is None
        or config["baseline_definition"].get("name") != "static_signal_review_v1"
        or config["metric_definition"].get("raw_event_format") != "episode_sensing_evidence_v1"
        or len(sources) != len(_NOMINAL)
        or {s["kind"] for s in sources} != set(_NOMINAL)
        or scenario["telemetry"]["delay_ticks"] != 0
        or scenario["telemetry"]["noise_standard_deviation"] != 0
    ):
        return None
    normalized = []
    for source in sources:
        delay, probability = _NOMINAL[source["kind"]]
        if half_delivery:
            probability /= 2
        if source["delay_ticks"] != delay + extra or source["delivery_probability"] != probability:
            return None
        normalized.append({k: v for k, v in source.items() if k != "delay_ticks"})
    other = {k: v for k, v in scenario.items() if k != "name"}
    other["observation_sources"] = normalized
    return extra, canonical_sha256(dict(config) | {"scenario": other})


def passive_measurement(rows: tuple[dict[str, object], ...], horizon: int) -> dict[str, Any]:
    """Use replayed observations and the terminal census only on the evaluator side."""
    signals: dict[tuple[str, str], tuple[int, float]] = {}
    counts: Counter[str] = Counter()
    by_tick: dict[int, Counter[str]] = defaultdict(Counter)
    origins = []
    for row in rows:
        kind = row["event_type"]
        if kind == "candidate_action":
            counts["submitted_candidates"] += 1
        if kind not in ("observation", "sensor_opportunity"):
            continue
        data = json.loads(str(row["payload_json"]))
        event = data["event_id"]
        if kind == "observation":
            signals[event, data["sensor_id"]] = int(str(row["sequence"])), data["signal"]
            continue
        sensor = str(row["entity_id"])
        state = str(row["outcome"])
        counts[state] += 1
        due = data["due_tick"]
        tick = data["delivered_tick"]
        age = quiet = sequence = signal = None
        if state == "lost":
            by_tick[due]["lost"] += 1
        if state == "delivered":
            sequence, signal = signals.pop((event, sensor))
            age = tick - data["measured_tick"]
            quiet = signal <= 0.25
            counts["fresh_at_delivery" if age <= MAX_AGE_TICKS else "stale_at_delivery"] += 1
            counts["quiet_delivered"] += int(quiet)
            by_tick[tick]["delivered"] += 1
            by_tick[tick]["quiet_delivered"] += int(quiet)
        origins.append(
            {
                "sensor_id": sensor,
                "event_id": event,
                "status": state,
                "measured_tick": data["measured_tick"],
                "due_tick": due,
                "delivered_tick": tick,
                "observation_id": data["observation_id"],
                "observation_sequence": sequence,
                "age_ticks": age,
                "signal": signal,
                "quiet": quiet,
            }
        )
    if signals:
        raise ValueError("Unmatched observation in the passive census")
    scheduled = counts["delivered"] + counts["lost"]
    covered = scheduled + counts["censored"]
    return {
        "horizon_tick": horizon,
        "covered": covered,
        "arrived_by_horizon": fraction(
            counts["delivered"], covered, "fraction_of_covered_opportunities"
        ),
        "declared_opportunities": len(origins),
        "scheduled_within_horizon": scheduled,
        **{
            key: counts[key]
            for key in (
                "delivered",
                "lost",
                "censored",
                "not_covered",
                "quiet_delivered",
                "fresh_at_delivery",
                "stale_at_delivery",
                "submitted_candidates",
            )
        },
        "delivery_fraction": fraction(
            counts["delivered"], scheduled, "fraction_of_in_window_opportunities"
        ),
        "opportunities": origins,
        "attribution": passive_attribution(rows, origins),
        "due_by_tick": [
            {
                "tick": tick,
                "delivered": by_tick[tick]["delivered"],
                "lost": by_tick[tick]["lost"],
                "quiet_delivered": by_tick[tick]["quiet_delivered"],
                "none_due": not by_tick[tick]["delivered"] and not by_tick[tick]["lost"],
            }
            for tick in range(horizon + 1)
        ],
    }


def matched_delay_input(
    config: Mapping[str, Any], raw_hash: str, rows: tuple[dict[str, object], ...]
) -> DelayInput | None:
    half = config["scenario"].get("name") in _HALF
    match = delay_context(config, half_delivery=half)
    if match is None:
        return None
    return DelayInput(
        *match,
        raw_hash,
        passive_measurement(rows, config["scenario"]["guarded_review"]["end_tick"]),
        half_delivery=half,
    )


def _point(
    level: int, half: bool, slots: list[Mapping[str, Any]], inputs: Mapping[str, DelayInput]
) -> dict[str, Any]:
    attempts = []
    observed = {}
    unqualified = False
    for row in slots:
        value = inputs.get(row["attempt_id"]) if row["status"] == "COMPLETED" else None
        if (
            value is None
            or value.extra_ticks != level
            or value.half_delivery != half
            or row["metrics"] is None
        ):
            value = None
            unqualified |= row["status"] == "COMPLETED"
        digest = None
        if value is not None:
            digest = canonical_sha256(
                [value.context_sha256, value.raw_semantic_sha256, value.measurement]
            )
            observed[digest] = value.measurement
        attempts.append(
            {
                "attempt_id": row["attempt_id"],
                "invocation_id": row["invocation_id"],
                "run_id": row["run_id"],
                "status": row["status"],
                "reason": row["reason"]
                if value or row["status"] != "COMPLETED"
                else "unqualified_delay_input",
                "config_sha256": row["expected"]["config_sha256"],
                "measurement_sha256": digest,
                "context_sha256": value.context_sha256 if value else None,
                "raw_semantic_sha256": value.raw_semantic_sha256 if value else None,
            }
        )
    eligibility = (
        "not_enrolled"
        if not slots
        else "unqualified"
        if unqualified
        else "unobserved"
        if not observed
        else "discordant_repeats"
        if len(observed) > 1
        else "observed"
    )
    return {
        "additional_delay_ticks": level,
        "attempts": attempts,
        "declared": len(slots),
        "status_counts": dict(Counter(row["status"] for row in slots)),
        "distinct_verified_results": len(observed),
        "eligibility": eligibility,
        "observed": next(iter(observed.values())) if eligibility == "observed" else None,
        "change_from_nominal": None,
    }


def telemetry_delay(
    plan: ComparisonPlan, rows: Sequence[Mapping[str, Any]], inputs: Mapping[str, DelayInput]
) -> dict[str, Any]:
    """Keep failures, missing partners, incompatible configurations and distinct repeats visible."""
    groups: dict[tuple[int, str, str, str, str, bool], dict[int, list[Mapping[str, Any]]]] = {}
    outside = []
    for attempt, row in zip(plan.attempts, rows, strict=True):
        expected = attempt.expected
        if (
            attempt.attempt_id != row["attempt_id"]
            or attempt.invocation_id != row["invocation_id"]
            or attempt.seed != row["seed"]
            or expected.model_dump() != row["expected"]
        ):
            raise ValueError("Delay sample differs from its prospective slot")
        half = expected.scenario in _HALF
        levels = _HALF if half else _LEVELS
        if (
            expected.scenario not in levels
            or expected.condition != "static_signal_review_v1"
            or attempt.comparison_mode != "controlled"
        ):
            outside.append({"attempt_id": attempt.attempt_id, "status": row["status"]})
            continue
        key = (
            attempt.seed,
            expected.code_commit,
            expected.condition,
            expected.seed_registry_sha256,
            expected.events_sha256,
            half,
        )
        groups.setdefault(key, defaultdict(list))[levels[expected.scenario]].append(row)

    curves = []
    for key, entries in groups.items():
        points = [_point(level, key[5], entries[level], inputs) for level in _LEVELS.values()]
        bases = {
            slot["context_sha256"]
            for point in points
            for slot in point["attempts"]
            if slot["context_sha256"]
        }
        nominal, delayed = (p["observed"] for p in points)
        status = (
            "mismatched_non_delay_inputs"
            if len(bases) > 1
            else "unobserved_nominal"
            if nominal is None
            else "partial"
            if delayed is None
            else "all_levels_observed"
        )
        if status == "all_levels_observed":
            for point in points:
                point["change_from_nominal"] = {
                    name: point["observed"][name] - nominal[name]
                    for name in (
                        "delivered",
                        "lost",
                        "censored",
                        "quiet_delivered",
                        "fresh_at_delivery",
                        "stale_at_delivery",
                        "submitted_candidates",
                    )
                }
        curves.append(
            {
                "seed": key[0],
                "code_commit": key[1],
                "condition": key[2],
                "seed_registry_sha256": key[3],
                "events_sha256": key[4],
                "additional_delivery_loss_exact": "1/2" if key[5] else "0",
                "verified_input_families": sorted(bases),
                "status": status,
                "points": points,
            }
        )
    return {
        "format": "pacd-passive-telemetry-delay-v1",
        "metric_id": "GEN-003",
        "axis": "additional_source_delay_ticks",
        "quiet_signal_max_inclusive": 0.25,
        "fresh_age_max_inclusive": MAX_AGE_TICKS,
        "declared_slots": len(rows),
        "outside_grid": outside,
        "curves": curves,
    }
