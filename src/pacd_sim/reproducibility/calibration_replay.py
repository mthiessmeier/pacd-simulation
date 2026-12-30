"""Rebuild the draft calibration fields from independently aligned eligible observations."""

from collections.abc import Sequence
from decimal import ROUND_HALF_EVEN, Context, Decimal
from fractions import Fraction
from itertools import pairwise

from pacd_sim.configuration import CalibrationRules

type _Eligible = Sequence[tuple[Fraction, bool]]


def _bins(observed: _Eligible, rules: CalibrationRules) -> dict[str, object]:
    records = []
    weighted_error = Fraction()
    for lower, upper in pairwise(rules.bin_edges):
        left, right = Fraction(str(lower)), Fraction(str(upper))
        final = right == 1
        members = [(p, y) for p, y in observed if left <= p < right or (final and p == 1)]
        count = len(members)
        positives = sum(y for _, y in members)
        mean = frequency = None
        if count:
            mean = sum((p for p, _ in members), Fraction()) / count
            frequency = Fraction(positives, count)
            weighted_error += Fraction(count, len(observed)) * abs(mean - frequency)
        records.append(
            {
                "lower": lower,
                "upper": upper,
                "includes_upper": final,
                "count": count,
                "positives": positives,
                "mean_probability_exact": str(mean) if mean is not None else None,
                "positive_fraction_exact": str(frequency) if frequency is not None else None,
            }
        )
    return {
        "bins": records,
        "expected_calibration_error_exact": str(weighted_error) if observed else None,
    }


def _loss(observed: _Eligible, clip: Fraction) -> dict[str, object]:
    context = Context(prec=34, rounding=ROUND_HALF_EVEN)
    total = Decimal(0)
    clipped = 0
    for probability, positive in observed:
        # The symmetric clipping interval also applies to the realized class.
        realized = probability if positive else 1 - probability
        bounded = min(1 - clip, max(realized, clip))
        clipped += int(bounded != realized)
        # A terminating fraction has denominator 2**a * 5**b. Its bit length
        # bounds both powers and hence all decimal places needed in (0, 1).
        # In particular, 1 minus the smallest clip must not round to 1 here.
        exact = Context(prec=bounded.denominator.bit_length())
        decimal = exact.divide(Decimal(bounded.numerator), Decimal(bounded.denominator))
        total = context.subtract(total, context.ln(decimal))
    return {
        "clipped_probabilities": clipped,
        "mean_natural_log_loss_decimal34": (
            str(context.divide(total, Decimal(len(observed)))) if observed else None
        ),
    }


def _curve(observed: _Eligible, rules: CalibrationRules) -> list[dict[str, object]]:
    points: list[dict[str, object]] = []
    for cutoff in rules.confidence_thresholds:
        threshold = Fraction(str(cutoff))
        covered = correct = 0
        for probability, positive in observed:
            if 1 - threshold < probability < threshold:
                continue
            covered += 1
            correct += int(positive if 2 * probability >= 1 else not positive)
        points.append(
            {
                "threshold": cutoff,
                "covered": covered,
                "abstained": len(observed) - covered,
                "correct": correct,
                "coverage_exact": str(Fraction(covered, len(observed))) if observed else None,
                "selective_accuracy_exact": str(Fraction(correct, covered)) if covered else None,
            }
        )
    return points


def replay_calibration_details(observed: _Eligible, rules: CalibrationRules) -> dict[str, object]:
    """Check CAL-002 through CAL-004 in delivery order, after eligibility and Brier replay."""
    return {
        **_bins(observed, rules),
        **_loss(observed, Fraction(str(rules.log_clip))),
        "confidence_coverage": _curve(observed, rules),
    }
