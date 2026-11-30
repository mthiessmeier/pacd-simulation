"""Event-level disagreement between distinct verified passive sensor measurements."""

import json
from collections import Counter, defaultdict
from itertools import combinations

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.metrics.fractions import fraction


def source_conflict(
    rows: tuple[dict[str, object], ...], scenario: ScenarioConfig
) -> dict[str, object]:
    """Read a fully replayed episode. Count a normalized reference once with its origin."""
    if scenario.observation_sources is None or scenario.guarded_review is None:
        raise ValueError("Source conflict requires a passive source census")
    observations: dict[tuple[str, str], tuple[int, float]] = {}
    references: dict[str, list[int]] = defaultdict(list)
    census: dict[str, list[tuple[str, str, str | None]]] = defaultdict(list)
    for row in rows:
        kind = row["event_type"]
        if kind not in ("observation", "evidence", "sensor_opportunity"):
            continue
        data = json.loads(str(row["payload_json"]))
        sequence = int(str(row["sequence"]))
        if kind == "observation":
            key = (data["event_id"], data["sensor_id"])
            if key in observations:
                raise ValueError(
                    "A verified sensor can originate only one reading per source event"
                )
            observations[key] = sequence, data["signal"]
        elif kind == "evidence":
            references[data["evidence_id"]].append(sequence)
        else:
            census[data["event_id"]].append(
                (str(row["entity_id"]), str(row["outcome"]), data["observation_id"])
            )

    events = []
    all_states: Counter[str] = Counter()
    all_comparisons = contrary_pairs = linked_references = 0
    comparable_events = conflicting_events = 0
    for event in sorted(scenario.events, key=lambda item: (item.tick, item.id)):
        states: Counter[str] = Counter()
        readings = []
        pairs = []
        signals = {}
        missing = []
        for sensor, status, origin in sorted(census[event.id]):
            states[status] += 1
            if status != "delivered":
                missing.append({"sensor_id": sensor, "status": status})
                continue
            sequence, signal = observations.pop((event.id, sensor))
            normalized = references.pop(f"evidence-{origin}", [])
            if not origin or not normalized or any(ref <= sequence for ref in normalized):
                raise ValueError("Normalized evidence must refer to a preceding delivered origin")
            linked_references += len(normalized)
            signals[sensor] = signal
            readings.append(
                {
                    "sensor_id": sensor,
                    "observation_id": origin,
                    "signal": signal,
                    "observation_sequence": sequence,
                    "normalized_reference_sequences": normalized,
                }
            )
        for left, right in combinations(signals, 2):
            low, high = sorted((signals[left], signals[right]))
            if low <= 0.25 and high >= 0.75:
                pairs.append([left, right])
        n = len(signals)
        possible = n * (n - 1) // 2
        all_comparisons += possible
        contrary_pairs += len(pairs)
        comparable_events += int(possible > 0)
        conflicting_events += int(bool(pairs))
        all_states.update(states)
        events.append(
            {
                "event_id": event.id,
                "measured_tick": event.tick,
                "distinct_origins": n,
                "eligible_pairs": possible,
                "contrary_pairs": pairs,
                "classification": (
                    "contrary" if pairs else "no_observed_conflict" if possible else "insufficient"
                ),
                "observations": readings,
                "unavailable_sources": missing,
            }
        )

    if observations or references:
        raise ValueError("Unmatched source observation or normalized evidence reference")
    return {
        "format": "pacd-passive-source-conflict-v1",
        "metric_id": "CAL-005",
        "sampling_unit": "source_event",
        "low_inclusive": 0.25,
        "high_inclusive": 0.75,
        "horizon_tick": scenario.guarded_review.end_tick,
        "source_event_count": len(events),
        "insufficient_events": len(events) - comparable_events,
        "distinct_delivered_origins": all_states["delivered"],
        "linked_normalized_references": linked_references,
        "opportunity_counts": {
            state: all_states[state] for state in ("delivered", "lost", "censored", "not_covered")
        },
        "contrary_event_fraction": fraction(
            conflicting_events, comparable_events, "fraction_of_comparable_source_events"
        ),
        "contrary_pair_fraction": fraction(
            contrary_pairs, all_comparisons, "fraction_of_distinct_observed_sensor_pairs"
        ),
        "events": events,
    }
