"""Changing a measured policy contract requires a corresponding versioned replay."""

from pacd_sim.defenders.baselines.static import STATIC_REVIEW_VERSION
from pacd_sim.defenders.pacd import corroboration
from pacd_sim.metrics.review_freshness import (
    CORROBORATION_GAP_V1,
    ELEVATED_SIGNAL_V1,
    REVIEW_CONDITIONS,
)


def test_review_contract_matches_each_evaluated_v1_policy() -> None:
    assert REVIEW_CONDITIONS == (STATIC_REVIEW_VERSION, corroboration.POLICY)
    assert CORROBORATION_GAP_V1 == corroboration.MAX_GAP_TICKS == 3
    assert ELEVATED_SIGNAL_V1 == corroboration.MINIMUM_SIGNAL == 0.75
