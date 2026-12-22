"""Independent finite enumeration of visible-signal sensitivity controls."""

from fractions import Fraction
from itertools import permutations, product
from typing import Any

import pytest

from pacd_sim.evidence.context import EvidenceReading
from pacd_sim.hypotheses.sensitivity import MarkedDelivery, reliability_sensitivity
from pacd_sim.reproducibility.canonical import canonical_json_bytes


def _point(
    index: int,
    source: int,
    signal: float,
    *,
    made: int = 1,
    delivered: int = 1,
    integrity: float = 1.0,
    subject: str | None = "unit-a",
) -> MarkedDelivery:
    return MarkedDelivery(
        reading=EvidenceReading(
            observation_key=index,
            source_key=source,
            signal=signal,
            subject_id=subject,
            measured_tick=made,
            delivered_tick=delivered,
        ),
        integrity=integrity,
    )


def _report(*data: MarkedDelivery, horizon: int = 5) -> dict[str, Any]:
    return reliability_sensitivity(data, horizon)[2]


def _enumerate(items: tuple[MarkedDelivery, ...], single: bool) -> list[str]:
    # Explicitly try every update order, all subsets, ties and partial reliance.
    # This oracle never uses the product-of-complements reduction.
    valid = set()
    for k in range(2 if single else len(items) + 1):
        for chosen in permutations(items, k):
            if len({d.reading.source_key for d in chosen}) != k:
                continue
            for trust in product((Fraction(1, 2), Fraction(1)), repeat=k):
                probability = Fraction(1, 10)
                for d, r in zip(chosen, trust, strict=True):
                    signal = Fraction(str(d.reading.signal))
                    weight = Fraction(str(d.integrity)) * r
                    if signal >= Fraction(3, 4):
                        probability += (1 - probability) * weight * signal
                    elif signal <= Fraction(1, 4):
                        probability -= probability * weight * (1 - signal) / 2
                valid.add(probability)
    return [str(min(valid)), str(max(valid))]


def test_conflict_tie_and_within_source_limits_against_update_permutations() -> None:
    cases = (
        _point(1, 1, 0.25),
        _point(2, 2, 0.75, integrity=0.5),
        _point(3, 2, 0.0),
        _point(4, 3, 1.0, integrity=0.25),
        _point(5, 4, 0.5),
    )
    report = _report(*cases)
    for n, step in enumerate(report["steps"], 1):
        state = step["sensitivity"]
        for key, single in (("one_source_total", True), ("one_per_source", False)):
            lo, hi = _enumerate(cases[:n], single)
            assert state[key]["compromise"] == [lo, hi]
            assert state[key]["benign"] == [str(1 - Fraction(hi)), str(1 - Fraction(lo))]
    tie = report["steps"][-1]["sensitivity"]["sources"][1]
    assert tie["band"] == "unresolved" and tie["observation_keys"] == [2, 3]
    assert tie["can_decrease"] and tie["can_increase"]
    assert all(
        g["source_reliability"] is None for g in report["steps"][-1]["sensitivity"]["sources"]
    )


def test_earlier_prefix_does_not_change_with_future_deliveries_reset_and_expiry() -> None:
    first = _point(1, 1, 0.95)
    duplicate = _point(2, 1, 0.95)
    old = _point(3, 1, 0.15, made=0, delivered=2)
    newer = _point(4, 1, 0.5, made=2, delivered=3)
    neighbor = _point(5, 1, 0.0, made=3, delivered=4, subject="unit-b")
    prefix = _report(first, first, duplicate)
    complete = _report(first, first, duplicate, old, newer, neighbor)
    assert prefix["steps"] == complete["steps"][:3]
    for step in complete["steps"][:4]:
        assert step["sensitivity"]["one_per_source"]["compromise"] == ["1/10", "191/200"]
    assert [s["disposition"] for s in complete["steps"][:5]] == [
        "new_source",
        "duplicate",
        "tied_measurement",
        "older_measurement",
        "newer_measurement",
    ]
    assert complete["steps"][4]["sensitivity"]["prior_only"]
    a, b = complete["at_horizon"]
    assert a["subject_id"] == "unit-a" and a["sensitivity"]["prior_only"]
    assert b["subject_id"] == "unit-b" and b["sensitivity"]["one_per_source"]["compromise"] == [
        "1/20",
        "1/10",
    ]
    assert _report(first, first, duplicate) == prefix
    assert _report()["steps"] == _report()["at_horizon"] == []
    assert not _report(first, horizon=4)["at_horizon"][0]["sensitivity"]["prior_only"]
    assert _report(first, horizon=5)["at_horizon"][0]["sensitivity"]["prior_only"]
    stale = _report(_point(1, 1, 1.0, made=1, delivered=5))
    assert (
        stale["steps"][0]["disposition"] == "stale"
        and stale["steps"][0]["sensitivity"]["prior_only"]
    )


def test_integrity_and_increasing_signal_change_only_the_declared_bound() -> None:
    previous = Fraction(1, 10)
    for signal, integrity in ((0.88, 0.0), (0.75, 0.25), (0.85, 0.25), (0.85, 1.0), (1.0, 1.0)):
        state = _report(_point(1, 1, signal, integrity=integrity))["steps"][0]["sensitivity"]
        low, high = map(Fraction, state["one_per_source"]["compromise"])
        assert low == Fraction(1, 10) <= previous <= high <= 1
        assert state["prior_only"] == (integrity == 0)
        previous = high
    for subject in (None, "synthetic-unknown"):
        unknown = _report(_point(1, 1, 1.0, subject=subject))
        assert unknown["steps"][0]["sensitivity"] is None and not unknown["at_horizon"]


@pytest.mark.negative
def test_invalid_marks_duplicates_and_horizon_are_rejected() -> None:
    a = _point(1, 1, 0.95)
    with pytest.raises(ValueError, match="integrity"):
        _report(a, _point(1, 1, 0.95, integrity=0.0))
    with pytest.raises(ValueError, match="conflicting"):
        _report(a, _point(1, 2, 0.95))
    with pytest.raises(ValueError, match="Too many"):
        _report(*([a] * 101))
    for value in (-1, True, 0, 2**63):
        with pytest.raises(ValueError):
            _report(a, horizon=value)
    for bad in (-0.1, float("nan"), float("inf"), True, "1", 1.01):
        with pytest.raises(ValueError):
            _report(a.model_copy(update={"integrity": bad}))


def test_enclosure_rounds_outward_even_at_the_size_bound() -> None:
    items = tuple(
        _point(i, i, 0.8888888888888888, integrity=0.9999999999999999) for i in range(1, 101)
    )
    report = _report(*items, horizon=1)
    exact = (
        1
        - Fraction(9, 10)
        * (1 - Fraction("0.8888888888888888") * Fraction("0.9999999999999999")) ** 100
    )
    result = report["at_horizon"][0]["sensitivity"]["one_per_source"]
    high = Fraction(result["compromise"][1])
    assert exact <= high < exact + Fraction(1, 10**12)
    assert Fraction(result["benign"][0]) == 1 - high
    assert len(canonical_json_bytes(report)) < 2_000_000
