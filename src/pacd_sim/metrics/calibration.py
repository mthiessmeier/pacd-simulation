"""Score staged synthetic subject forecasts against separately declared evaluator labels."""

import json
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from fractions import Fraction
from typing import Literal, Self

from pydantic import model_validator

from pacd_sim.configuration import CalibrationRules, CalibrationStudy
from pacd_sim.reproducibility.canonical import canonical_json, canonical_sha256
from pacd_sim.reproducibility.manifest import semantic_events_hash
from pacd_sim.schema import Probability, Sha256Digest, Signed64Count, StableId, StrictFrozenModel


class IssuedForecast(StrictFrozenModel):
    event_id: StableId
    subject_id: StableId
    tick: Signed64Count
    source_sequence: Signed64Count
    forecast_sequence: Signed64Count
    source_semantic_sha256: Sha256Digest
    forecast_semantic_sha256: Sha256Digest
    probability: Probability
    status: Literal["scored", "unlabelled", "release_after_horizon"]
    release_tick: Signed64Count | None
    outcome: bool | None

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if not 0 < self.source_sequence < self.forecast_sequence:
            raise ValueError("Each forecast must follow its source observation")
        return self


def _ratio(total: Fraction | int, count: int) -> str | None:
    return str(Fraction(total) / count) if count else None


def score_forecasts(
    forecasts: Sequence[IssuedForecast],
    rules: CalibrationRules,
    horizon: int,
) -> dict[str, object]:
    by_bin: list[list[tuple[Fraction, bool]]] = [[] for _ in rules.bin_edges[1:]]
    scored: list[tuple[Fraction, bool]] = []
    pending = unlabelled = clipped = 0
    brier = Fraction()
    previous_sequence = previous_tick = 0
    with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):
        log_sum = Decimal(0)
        epsilon = Fraction(str(rules.log_clip))
        for f in forecasts:
            if f.source_sequence <= previous_sequence or not previous_tick <= f.tick <= horizon:
                raise ValueError("Forecasts must retain their observed ordering and horizon")
            previous_sequence, previous_tick = f.forecast_sequence, f.tick
            release = f.release_tick
            if release is not None and release < f.tick:
                raise ValueError("Label precedes its forecast")
            expected = (
                "unlabelled"
                if release is None
                else "release_after_horizon"
                if release > horizon
                else "scored"
            )
            if f.status != expected or (f.outcome is not None) != (expected == "scored"):
                raise ValueError("Forecast outcome does not match its declared availability")
            if f.outcome is None:
                pending += int(expected == "release_after_horizon")
                unlabelled += int(expected == "unlabelled")
                continue
            p = Fraction(str(f.probability))
            scored.append((p, f.outcome))
            brier += (p - int(f.outcome)) ** 2
            i = min(bisect_right(rules.bin_edges, f.probability) - 1, len(by_bin) - 1)
            by_bin[i].append((p, f.outcome))
            limited = max(epsilon, min(1 - epsilon, p))
            clipped += int(limited != p)
            realized = limited if f.outcome else 1 - limited
            # Inputs are finite decimal fractions. Preserve the complement even for
            # the smallest positive clip before rounding the logarithm to 34 digits.
            with localcontext() as exact_context:
                exact_context.prec = len(str(realized.denominator)) + 34
                decimal_probability = Decimal(realized.numerator) / Decimal(realized.denominator)
            log_sum -= decimal_probability.ln()
        log_mean = str(log_sum / len(scored)) if scored else None
    bins = []
    gaps = Fraction()
    for i, values in enumerate(by_bin):
        n = len(values)
        total_p = sum((p for p, _ in values), Fraction())
        positives = sum(y for _, y in values)
        gaps += abs(total_p - positives)
        bins.append(
            {
                "lower": rules.bin_edges[i],
                "upper": rules.bin_edges[i + 1],
                "includes_upper": i == len(by_bin) - 1,
                "count": n,
                "positives": positives,
                "mean_probability_exact": _ratio(total_p, n),
                "positive_fraction_exact": _ratio(positives, n),
            }
        )
    curve = []
    for cutoff in rules.confidence_thresholds:
        keep = [(p, y) for p, y in scored if max(p, 1 - p) >= Fraction(str(cutoff))]
        correct = sum((p >= Fraction(1, 2)) == y for p, y in keep)
        curve.append(
            {
                "threshold": cutoff,
                "covered": len(keep),
                "abstained": len(scored) - len(keep),
                "correct": correct,
                "coverage_exact": _ratio(len(keep), len(scored)),
                "selective_accuracy_exact": _ratio(correct, len(keep)),
            }
        )
    return {
        "issued": len(forecasts),
        "scored": len(scored),
        "unlabelled": unlabelled,
        "release_after_horizon": pending,
        "brier_sum_exact": str(brier),
        "brier_mean_exact": _ratio(brier, len(scored)),
        "bins": bins,
        "expected_calibration_error_exact": _ratio(gaps, len(scored)),
        "clipped_probabilities": clipped,
        "mean_natural_log_loss_decimal34": log_mean,
        "confidence_coverage": curve,
    }


class CalibrationEpisode(StrictFrozenModel):
    format: Literal["diagnostic-calibration-episode-v1"] = "diagnostic-calibration-episode-v1"
    label_basis: Literal["declared_synthetic_subject_state_at_delivery"] = (
        "declared_synthetic_subject_state_at_delivery"
    )
    horizon_ticks: Signed64Count
    study_sha256: Sha256Digest
    rules: CalibrationRules
    forecasts: list[IssuedForecast]
    scores: dict[str, object]

    @model_validator(mode="after")
    def _reconcile_scores(self) -> Self:
        if len({f.event_id for f in self.forecasts}) != len(self.forecasts):
            raise ValueError("Calibration requires distinct observed event occurrences")
        if canonical_json(self.scores) != canonical_json(
            score_forecasts(self.forecasts, self.rules, self.horizon_ticks)
        ):
            raise ValueError(
                "Calibration scores differ from the staged forecasts and eligible outcomes"
            )
        return self


def calibration_from_rows(
    rows: Sequence[Mapping[str, object]],
    study: CalibrationStudy,
    horizon: int,
) -> CalibrationEpisode:
    labels = {o.event_id: o for o in study.outcomes}
    forecasts = []
    source = None
    for row in rows:
        if row["event_type"] == "observation":
            if source is not None:
                raise ValueError("New delivery displaced an unissued forecast")
            source = row
        elif row["event_type"] == "hypothesis":
            if source is None or (source["entity_id"], source["tick"]) != (
                row["entity_id"],
                row["tick"],
            ):
                raise ValueError("Forecast and source delivery differ in subject or time")
            event = json.loads(str(source["payload_json"]))["event_id"]
            p = json.loads(str(row["payload_json"]))["compromise_probability"]
            label = labels.pop(event, None)
            tick = int(float(str(row["tick"])))
            if label is not None and (label.subject_id, label.forecast_tick) != (
                row["entity_id"],
                tick,
            ):
                raise ValueError("Declared label belongs to a different subject or time")
            release = label.release_tick if label else None
            status = (
                "unlabelled"
                if release is None
                else "release_after_horizon"
                if release > horizon
                else "scored"
            )
            forecasts.append(
                IssuedForecast.model_validate(
                    {
                        "event_id": event,
                        "subject_id": row["entity_id"],
                        "tick": tick,
                        "source_sequence": source["sequence"],
                        "forecast_sequence": row["sequence"],
                        "source_semantic_sha256": semantic_events_hash([source]),
                        "forecast_semantic_sha256": semantic_events_hash([row]),
                        "probability": p,
                        "release_tick": release,
                        "status": status,
                        "outcome": label.compromised
                        if label is not None and status == "scored"
                        else None,
                    }
                )
            )
            source = None
    if source is not None or labels:
        raise ValueError("Declared label or delivery lacks its enrolled forecast")
    rules = CalibrationRules.model_validate(
        {k: getattr(study, k) for k in CalibrationRules.model_fields}
    )
    return CalibrationEpisode(
        horizon_ticks=horizon,
        study_sha256=canonical_sha256(study),
        rules=rules,
        forecasts=forecasts,
        scores=score_forecasts(forecasts, rules, horizon),
    )
