"""Hand-computed reference points for the diagnostic calibration replay."""

from decimal import ROUND_DOWN, Context, localcontext
from fractions import Fraction

import pytest

from pacd_sim.configuration import CalibrationRules
from pacd_sim.metrics.calibration import IssuedForecast, score_forecasts
from pacd_sim.reproducibility.calibration_replay import replay_calibration_details


def _rules(clip: float = 0.01) -> CalibrationRules:
    return CalibrationRules.model_validate(
        {
            "bin_edges": [0.0, 0.125, 0.25, 0.5, 0.75, 1.0],
            "log_clip": clip,
            "confidence_thresholds": [0.5, 0.75, 0.9, 1.0],
        }
    )


def test_hand_calculated_endpoints_sparse_bins_tied_thresholds_and_eligible_scores() -> None:
    # The last two forecasts would change every denominator if scored.
    points = [(0.0, True), (0.25, False), (0.5, False), (0.75, True), (0.9, False), (1.0, False)]
    eligible = [(Fraction(str(p)), y) for p, y in points]
    rules = _rules()
    expected_bins = [
        {
            "lower": lo,
            "upper": hi,
            "includes_upper": hi == 1,
            "count": n,
            "positives": positives,
            "mean_probability_exact": mean,
            "positive_fraction_exact": rate,
        }
        for lo, hi, n, positives, mean, rate in (
            (0.0, 0.125, 1, 1, "0", "1"),
            (0.125, 0.25, 0, 0, None, None),
            (0.25, 0.5, 1, 0, "1/4", "0"),
            (0.5, 0.75, 1, 0, "1/2", "0"),
            (0.75, 1.0, 3, 1, "53/60", "1/3"),
        )
    ]
    curve = [
        {
            "threshold": cutoff,
            "covered": n,
            "abstained": 6 - n,
            "correct": correct,
            "coverage_exact": coverage,
            "selective_accuracy_exact": accuracy,
        }
        for cutoff, n, correct, coverage, accuracy in (
            (0.5, 6, 2, "1", "1/3"),
            (0.75, 5, 2, "5/6", "2/5"),
            (0.9, 3, 0, "1/2", "0"),
            (1.0, 2, 0, "1/3", "0"),
        )
    ]
    # Realized, clipped probabilities are .01, .75, .5, .75, .1, .01.
    expected = {
        "bins": expected_bins,
        "expected_calibration_error_exact": "17/30",
        "clipped_probabilities": 2,
        "mean_natural_log_loss_decimal34": "2.130239465072289264064271234477942",
        "confidence_coverage": curve,
    }
    assert replay_calibration_details(eligible, rules) == expected
    issued = [
        IssuedForecast(
            event_id=f"event-{i}",
            subject_id="subject",
            tick=i,
            source_sequence=2 * i + 1,
            forecast_sequence=2 * i + 2,
            source_semantic_sha256="1" * 64,
            forecast_semantic_sha256="2" * 64,
            probability=p,
            release_tick=i if i < 6 else None if i == 6 else 8,
            status="scored" if i < 6 else "unlabelled" if i == 6 else "release_after_horizon",
            outcome=outcome,
        )
        for i, (p, outcome) in enumerate([*points, (0.0, None), (1.0, None)])
    ]
    assert score_forecasts(issued, rules, 7) == {
        **expected,
        "issued": 8,
        "scored": 6,
        "unlabelled": 1,
        "release_after_horizon": 1,
        "brier_sum_exact": "637/200",
        "brier_mean_exact": "637/1200",
    }


def test_no_outcomes_and_no_covered_predictions_have_distinct_denominators() -> None:
    rules = _rules()
    empty = replay_calibration_details([], rules)
    assert empty["mean_natural_log_loss_decimal34"] is None
    assert empty["expected_calibration_error_exact"] is None
    assert empty["clipped_probabilities"] == 0
    bins = empty["bins"]
    assert isinstance(bins, list) and len(bins) == 5
    for item in bins:
        assert item["count"] == item["positives"] == 0
        assert item["mean_probability_exact"] is item["positive_fraction_exact"] is None
    curve = empty["confidence_coverage"]
    assert isinstance(curve, list) and len(curve) == 4
    for point in curve:
        assert point["covered"] == point["correct"] == point["abstained"] == 0
        assert point["coverage_exact"] is point["selective_accuracy_exact"] is None
    tie = replay_calibration_details([(Fraction(1, 2), True)], rules)
    assert tie["mean_natural_log_loss_decimal34"] == "0.6931471805599453094172321214581766"
    thresholds = tie["confidence_coverage"]
    assert isinstance(thresholds, list) and thresholds[0]["correct"] == 1
    for point in thresholds[1:]:
        assert point["abstained"] == 1 and point["covered"] == 0
        assert point["coverage_exact"] == "0" and point["selective_accuracy_exact"] is None


@pytest.mark.parametrize(
    ("p", "outcome", "expected"),
    [
        (0, False, "5.000000000000000000000000000000000E-324"),
        (1, True, "5.000000000000000000000000000000000E-324"),
        (0, True, "744.4281322176367012472284719845078"),
        (1, False, "744.4281322176367012472284719845078"),
    ],
)
def test_smallest_clip_preserves_the_complement_under_a_different_decimal_context(
    p: int, outcome: bool, expected: str
) -> None:
    with localcontext(Context(prec=4, rounding=ROUND_DOWN)):
        result = replay_calibration_details([(Fraction(p), outcome)], _rules(5e-324))
    assert result["mean_natural_log_loss_decimal34"] == expected
    assert result["clipped_probabilities"] == 1
