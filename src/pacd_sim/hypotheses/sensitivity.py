"""Diagnostic sensitivity of competing beliefs to unmeasured sensor reliability."""

from collections.abc import Mapping, Sequence
from fractions import Fraction
from math import prod
from typing import Any, Final

from pydantic import ConfigDict

from pacd_sim.evidence.context import MAX_AGE_TICKS, MAX_READINGS, EvidenceReading
from pacd_sim.evidence.support import evidence_trace_with_support
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import Probability, StrictFrozenModel

_PRIOR: Final = Fraction(1, 10)
_SCALE: Final = 10**12


class MarkedDelivery(StrictFrozenModel):
    """Only visible measurement fields and integrity, without scripted categories."""

    model_config = ConfigDict(revalidate_instances="always")
    reading: EvidenceReading
    integrity: Probability


def _floor(value: Fraction) -> Fraction:
    """Round an endpoint outwards without emitting unbounded rational strings."""
    return Fraction(value.numerator * _SCALE // value.denominator, _SCALE)


def _bounds(negative: Fraction, positive: Fraction) -> dict[str, object]:
    # negative and positive are the remaining mass factors in the two extremes.
    low = _floor(_PRIOR * negative)
    benign_low = _floor((1 - _PRIOR) * positive)
    return {
        "compromise": [str(low), str(1 - benign_low)],
        "benign": [str(benign_low), str(1 - low)],
    }


def _project(
    groups: Sequence[Mapping[str, Any]],
    known: Mapping[int, MarkedDelivery],
    now: int,
    low: float,
    high: float,
) -> dict[str, object]:
    """Retain one contribution per source, including when tied readings conflict."""
    blocks = []
    down = []
    up = []
    for group in groups:
        if now - group["measured_tick"] > MAX_AGE_TICKS:
            continue
        keys = group["observation_keys"]
        decreases = [Fraction()]
        increases = [Fraction()]
        for key in keys:
            item = known[key]
            signal = item.reading.signal
            strength = Fraction(str(item.integrity))
            if signal <= low:
                decreases.append((1 - Fraction(str(signal))) * strength / 2)
            elif signal >= high:
                increases.append(Fraction(str(signal)) * strength)
        # Among alternatives on the newest tied measurement, allow either
        # extreme. Multiplying both effects would count one origin twice.
        down.append(1 - max(decreases))
        up.append(1 - max(increases))
        blocks.append(
            {
                "source_key": group["source_key"],
                "measurement_tick": group["measured_tick"],
                "age_ticks": now - group["measured_tick"],
                "observation_keys": keys,
                "integrities": [known[key].integrity for key in keys],
                "band": group["band"],
                "source_reliability": None,
                "can_decrease": down[-1] != 1,
                "can_increase": up[-1] != 1,
            }
        )
    # Removing an increasing update can only lower the result. All remaining
    # decreasing updates commute. The opposite argument gives the upper bound.
    return {
        "sources": blocks,
        "prior_only": all(factor == 1 for factor in down + up),
        "one_source_total": _bounds(min(down, default=Fraction(1)), min(up, default=Fraction(1))),
        "one_per_source": _bounds(prod(down, start=Fraction(1)), prod(up, start=Fraction(1))),
    }


def reliability_sensitivity(
    deliveries: tuple[MarkedDelivery, ...], horizon: int
) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    """Return verified visible prefixes and bounds under the declared sensitivity rules."""
    if len(deliveries) > MAX_READINGS:
        raise ValueError("Too many sensitivity readings")
    if type(horizon) is not int or not 0 <= horizon < 2**63:
        raise ValueError("Invalid observation horizon")
    validated = tuple(MarkedDelivery.model_validate(item) for item in deliveries)
    trace, support = evidence_trace_with_support(tuple(item.reading for item in validated))
    known: dict[int, MarkedDelivery] = {}
    latest: dict[str, list[dict[str, Any]]] = {}
    steps = []
    basis: dict[str, Any] = support
    for item, step in zip(validated, basis["steps"], strict=True):
        key = item.reading.observation_key
        if known.setdefault(key, item) != item:
            raise ValueError("Observation integrity changed across duplicate deliveries")
        subject = step["subject_id"]
        now = step["as_of_tick"]
        if now > horizon:
            raise ValueError("Delivery after the observation horizon")
        bounds = None
        if subject not in (None, "synthetic-unknown"):
            latest[subject] = step["sources"]
            bounds = _project(
                step["sources"], known, now, basis["low_inclusive"], basis["high_inclusive"]
            )
        steps.append(
            {
                "observation_key": key,
                "integrity": item.integrity,
                "subject_id": subject,
                "as_of_tick": now,
                "disposition": step["disposition"],
                "comparison": step["comparison"],
                "sensitivity": bounds,
            }
        )
    final = [
        {
            "subject_id": subject,
            "sensitivity": _project(
                groups, known, horizon, basis["low_inclusive"], basis["high_inclusive"]
            ),
        }
        for subject, groups in sorted(latest.items())
    ]
    result: dict[str, object] = {
        "format": "pacd-reliability-sensitivity-v1",
        "support_sha256": support["support_sha256"],
        "interpretation": "diagnostic_bounds_without_estimated_reliability",
        "prior_compromise": str(_PRIOR),
        "reliance_range": [0, 1],
        "max_age_ticks": MAX_AGE_TICKS,
        "low_inclusive": basis["low_inclusive"],
        "high_inclusive": basis["high_inclusive"],
        "source_independence": "unassessed",
        "outward_rounding_scale": _SCALE,
        "steps": steps,
        "horizon_tick": horizon,
        "at_horizon": final,
    }
    return trace, support, {**result, "sensitivity_sha256": canonical_sha256(result)}
