"""Source correlation, chronology and uncertainty in the observation-only support view."""

import math
from typing import Any, cast

import pytest

from pacd_sim.evidence.context import EvidenceReading, evidence_trace
from pacd_sim.evidence.support import evidence_trace_with_support
from pacd_sim.reproducibility.canonical import canonical_sha256


def _read(
    key: int,
    source: int,
    signal: float,
    measured: int = 1,
    delivered: int = 1,
    subject: str | None = "a",
) -> EvidenceReading:
    return EvidenceReading(
        observation_key=key,
        source_key=source,
        signal=signal,
        measured_tick=measured,
        delivered_tick=delivered,
        subject_id=subject,
    )


def _steps(*readings: EvidenceReading) -> list[dict[str, Any]]:
    trace, support = evidence_trace_with_support(readings)
    assert trace == evidence_trace(readings)
    assert support["trace_sha256"] == trace["trace_sha256"]
    assert support.pop("support_sha256") == canonical_sha256(support)
    steps = cast(list[dict[str, Any]], support["steps"])
    for step, decision in zip(steps, cast(list[dict[str, Any]], trace["decisions"]), strict=True):
        assert step["as_of_tick"] == decision["as_of_tick"]
        assert len(step["sources"]) == decision["eligible_distinct_source_count"]
    return steps


def test_tied_source_does_not_add_pairs_and_disagreement_cannot_cast_two_votes() -> None:
    first = _read(1, 32, 0.25)
    high = _read(2, 14, 0.75)
    echo = _read(3, 32, 0.25)
    opposite = _read(4, 32, 0.9)
    renewal = _read(5, 32, 0.5, 2, 2)
    steps = _steps(first, high, echo, echo, opposite, first, renewal)
    assert steps[0]["comparison"] == "insufficient"
    for step in steps[1:4]:
        assert "eligible_pairs" not in step and len(step["sources"]) == 2
        assert step["contrary_source_pairs"] == [[14, 32]]
        assert step["comparison"] == "contrary"
    assert steps[1]["sources"][1]["observation_keys"] == [1]
    assert steps[2]["disposition"] == "tied_measurement"
    assert steps[3]["disposition"] == "duplicate"
    assert steps[3]["sources"][1]["observation_keys"] == [1, 3]
    for step in steps[4:6]:
        assert step["sources"][1] == {
            "source_key": 32,
            "measured_tick": 1,
            "age_ticks": 0,
            "observation_keys": [1, 3, 4],
            "band": "unresolved",
        }
        assert step["comparison"] == "unresolved"
        assert not step["contrary_source_pairs"]
        assert step["signal_range"] == [0.25, 0.9]
    latest = steps[-1]
    assert latest["disposition"] == "newer_measurement"
    assert latest["superseded_observation_keys"] == [1, 3, 4]
    assert latest["comparison"] == "no_observed_conflict"
    assert len(latest["sources"]) == 2 and latest["signal_range"] == [0.5, 0.75]


def test_exact_signal_boundaries_and_unresolved_tie_do_not_hide_other_contrary_sources() -> None:
    steps = _steps(
        _read(1, 1, math.nextafter(0.25, 1)),
        _read(2, 2, math.nextafter(0.75, 0)),
        _read(3, 3, 0),
        _read(4, 4, 1),
        _read(5, 2, 0.6),
    )
    assert [s["band"] for s in steps[1]["sources"]] == ["intermediate", "intermediate"]
    assert steps[2]["comparison"] == "no_observed_conflict"
    assert len(steps[3]["sources"]) == 4 and steps[3]["contrary_source_pairs"] == [[3, 4]]
    assert steps[4]["sources"][1]["band"] == "unresolved"
    assert [s["source_key"] for s in steps[4]["sources"] if s["band"] != "unresolved"] == [1, 3, 4]
    assert steps[4]["contrary_source_pairs"] == [[3, 4]]
    assert steps[4]["comparison"] == "contrary"


def test_late_arrival_duplicate_expiry_and_subject_isolation() -> None:
    newest = _read(1, 1, 0.8, 4, 4)
    delayed = _read(2, 1, 0.1, 2, 5)
    other = _read(3, 1, 0.1, 6, 6, "b")
    boundary = _read(4, 2, 0.2, 4, 7)
    later = _read(5, 2, 0.8, 8, 8, "b")
    stale = _read(6, 3, 0.5, 4, 8)
    steps = _steps(newest, delayed, other, boundary, later, newest, stale)
    assert steps[1]["disposition"] == "older_measurement"
    assert steps[1]["signal_range"] == [0.8, 0.8]
    assert steps[2]["sources"][0]["observation_keys"] == [3]
    assert steps[3]["contrary_source_pairs"] == [[1, 2]]
    assert [s["age_ticks"] for s in steps[3]["sources"]] == [3, 3]
    assert steps[4]["contrary_source_pairs"] == [[1, 2]]
    assert steps[5]["as_of_tick"] == 8
    assert steps[5]["expired_observation_keys"] == [1, 4]
    assert steps[5]["disposition"] == "duplicate"
    assert steps[6]["disposition"] == "stale"
    for step in steps[5:]:
        assert step["sources"] == [] and step["signal_range"] is None
        assert step["comparison"] == "insufficient"


def test_reset_missing_subject_and_future_suffix_cannot_change_earlier_steps() -> None:
    assert _steps() == []
    first = _read(1, 1, 0.9)
    prefix = _steps(first)
    episode = _steps(first, _read(2, 2, 0.1))
    assert episode[:-1] == prefix and episode[-1]["comparison"] == "contrary"
    for subject in (None, "synthetic-unknown"):
        early, missing = _steps(first, _read(2, 2, 0.1, subject=subject))
        assert early == prefix[0]
        assert missing["disposition"] == "no_subject"
        assert not missing["sources"] and missing["signal_range"] is None
    assert _steps(first) == prefix


def test_reject_malformed_inputs_before_releasing_either_view() -> None:
    first = _read(1, 1, 0.2)
    assert len(_steps(*((first,) * 100))) == 100
    for readings in (
        (first,) * 101,
        (first, _read(1, 2, 0.2)),
        (first, _read(2, 2, 1.0, 0, 0)),
        (first.model_copy(update={"signal": float("nan")}),),
        (first.model_copy(update={"measured_tick": 2}),),
    ):
        with pytest.raises(ValueError):
            evidence_trace_with_support(readings)
