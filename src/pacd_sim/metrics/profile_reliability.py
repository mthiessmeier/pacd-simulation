"""Sample-weighted categorical agreement for a scripted passive sensing observer."""

from collections.abc import Sequence

from pacd_sim.configuration import PassiveProfileBeliefs
from pacd_sim.metrics.dispositions import fraction
from pacd_sim.metrics.user_service_friction import GuardedStatePoint


def profile_reliability(
    beliefs: PassiveProfileBeliefs, timeline: Sequence[GuardedStatePoint]
) -> dict[str, object]:
    """Read final state at each ordered probe, including the last transition at a tied tick."""
    points = iter(timeline)
    point = next(points, None)
    actual: str | None = None
    samples = []
    comparable = matches = stale_count = 0
    for probe in beliefs.probes:
        while point is not None and point.tick <= probe.tick:
            actual = dict(point.session_profiles).get(beliefs.session_id)
            point = next(points, None)
        estimate = probe.estimate
        age = probe.tick - estimate.as_of_tick if estimate is not None else None
        stale = age > beliefs.max_age_ticks if age is not None else None
        correct = (
            estimate.profile == actual if estimate is not None and actual is not None else None
        )
        if correct is not None:
            comparable += 1
            matches += int(correct)
        stale_count += int(stale is True)
        samples.append(
            {
                "tick": probe.tick,
                "as_of_tick": estimate.as_of_tick if estimate is not None else None,
                "estimated_profile": estimate.profile if estimate is not None else None,
                "actual_profile": actual,
                "age_ticks": age,
                "stale": stale,
                "correct": correct,
            }
        )
    return {
        "format": "pacd-profile-reliability-v1",
        "metric_id": "POL-005",
        "observer_model": beliefs.model,
        "session_id": beliefs.session_id,
        "max_age_ticks": beliefs.max_age_ticks,
        "sample_count": len(samples),
        "missing_pair_count": len(samples) - comparable,
        "stale_estimate_count": stale_count,
        "agreement": fraction(matches, comparable, "fraction_of_comparable_probes"),
        "samples": samples,
    }
