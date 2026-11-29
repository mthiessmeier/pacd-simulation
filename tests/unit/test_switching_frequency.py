"""Elapsed exposure and cost availability in the guarded POL-003 projection."""

from typing import Any

import pytest

from pacd_sim.metrics.dispositions import guarded_review_metrics


@pytest.mark.parametrize("horizon, expected_rate", [(0, None), (9, 0.0)])
def test_unchanged_state_uses_elapsed_time_and_preserves_missing_costs(
    horizon: int, expected_rate: float | None
) -> None:
    rows = [
        {"event_type": "baseline_decision", "outcome": "noop", "tick": 0},
        {"event_type": "baseline_decision", "outcome": "noop", "tick": horizon},
        {"event_type": "manifest", "tick": horizon},
    ]
    report: dict[str, Any] = guarded_review_metrics(rows, include_switching_frequency=True)
    view = report["switching_frequency"]
    assert view["transitions"] == []
    assert view["changes_per_tick"] == dict(
        numerator=0, denominator=horizon, value=expected_rate, unit="profile_changes_per_tick"
    )
    assert view["mission_unavailability"] is None
    assert view["operational_cost"] is None
