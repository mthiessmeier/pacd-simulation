"""Subject-level support visible at each delivery, without inferring sensor independence."""

from itertools import combinations
from math import comb
from typing import Final

from pacd_sim.evidence.context import MAX_AGE_TICKS, EvidenceReading, evidence_trace_with_readings
from pacd_sim.reproducibility.canonical import canonical_sha256

# Reuse the developmental signal bands. This view compares a fresh subject prefix,
# whereas the evaluator's CAL-005 compares all delivered origins of one scripted event.
_LOW: Final = 0.25
_HIGH: Final = 0.75

# Each source holds all observations tied for its newest eligible measurement tick.
type _Sources = dict[int, list[EvidenceReading]]


def _admit(
    reading: EvidenceReading, sources: _Sources, clock: int, duplicate: bool
) -> tuple[str, list[int]]:
    if duplicate:
        return "duplicate", []
    if reading.subject_id in (None, "synthetic-unknown"):
        return "no_subject", []
    if clock - reading.measured_tick > MAX_AGE_TICKS:
        return "stale", []
    key = reading.source_key
    previous = sources.get(key)
    if previous is None:
        sources[key] = [reading]
        return "new_source", []
    if reading.measured_tick < previous[0].measured_tick:
        return "older_measurement", []
    if reading.measured_tick == previous[0].measured_tick:
        previous.append(reading)
        return "tied_measurement", []
    sources[key] = [reading]
    return "newer_measurement", [item.observation_key for item in previous]


def _band(tied: list[EvidenceReading]) -> str:
    signal = tied[0].signal
    if any(item.signal != signal for item in tied):
        return "unresolved"
    if signal <= _LOW:
        return "low"
    if signal >= _HIGH:
        return "high"
    return "intermediate"


def _snapshot(sources: _Sources, clock: int) -> dict[str, object]:
    groups = []
    resolved = {}
    signals: list[float] = []
    for source, tied in sorted(sources.items()):
        band = _band(tied)
        if band != "unresolved":
            resolved[source] = band
        signals.extend(item.signal for item in tied)
        groups.append(
            {
                "source_key": source,
                "measured_tick": tied[0].measured_tick,
                "age_ticks": clock - tied[0].measured_tick,
                "observation_keys": [item.observation_key for item in tied],
                "band": band,
            }
        )
    contrary = [
        [a, b]
        for a, b in combinations(resolved, 2)
        if {resolved[a], resolved[b]} == {"low", "high"}
    ]
    if contrary:
        comparison = "contrary"
    elif len(resolved) < len(sources):
        comparison = "unresolved"
    elif len(resolved) < 2:
        comparison = "insufficient"
    else:
        comparison = "no_observed_conflict"
    return {
        "sources": groups,
        "signal_range": [min(signals), max(signals)] if signals else None,
        "eligible_pairs": comb(len(resolved), 2),
        "contrary_source_pairs": contrary,
        "comparison": comparison,
    }


def evidence_trace_with_support(
    readings: tuple[EvidenceReading, ...],
) -> tuple[dict[str, object], dict[str, object]]:
    """Build both views from the same bounded, validated deliveries in encounter order."""
    validated, trace = evidence_trace_with_readings(readings)
    history: dict[str, _Sources] = {}
    seen: set[int] = set()
    clock = 0
    steps = []
    for reading in validated:
        # A duplicate can arrive after its original source has expired.
        clock = max(clock, reading.delivered_tick)
        subject = reading.subject_id
        sources = history.setdefault(subject, {}) if subject is not None else {}
        expired: list[int] = []
        for key, group in sorted(sources.items()):
            if clock - group[0].measured_tick > MAX_AGE_TICKS:
                expired.extend(item.observation_key for item in sources.pop(key))
        disposition, superseded = _admit(reading, sources, clock, reading.observation_key in seen)
        seen.add(reading.observation_key)
        steps.append(
            {
                "observation_key": reading.observation_key,
                "subject_id": subject,
                "as_of_tick": clock,
                "disposition": disposition,
                "expired_observation_keys": expired,
                "superseded_observation_keys": superseded,
                **_snapshot(sources, clock),
            }
        )
    support: dict[str, object] = {
        "version": "evidence_support_v1",
        "trace_sha256": trace["trace_sha256"],
        "max_age_ticks": MAX_AGE_TICKS,
        "low_inclusive": _LOW,
        "high_inclusive": _HIGH,
        "source_independence": "unassessed",
        "steps": steps,
    }
    support["support_sha256"] = canonical_sha256(support)
    return trace, support
