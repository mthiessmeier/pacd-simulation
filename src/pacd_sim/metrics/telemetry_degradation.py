"""Matched diagnostic loss curves for governed passive sensors at a fixed seed."""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.metrics.fractions import fraction
from pacd_sim.reproducibility.canonical import canonical_sha256

_LEVELS = {
    "diagnostic_sensor_fabric": "0",
    "diagnostic_sensor_half_delivery": "1/2",
    "diagnostic_sensor_outage": "1",
}
# Declared full-delivery multipliers apply to this development fixture's nominal probabilities.
_NOMINAL = {
    "identity": "1",
    "endpoint": "1",
    "saas": "0.65",
    "cloud_service": "1",
    "deception": "1",
    "mission": "0.5",
}


@dataclass(frozen=True)
class MatchedLossInput:
    level: str
    configuration_except_loss_sha256: str
    raw_semantic_sha256: str


def matched_loss_input(
    config: Mapping[str, Any], raw_semantic_sha256: str
) -> MatchedLossInput | None:
    """Verify the named dose and bind all other scientific inputs before comparison."""
    scenario = config["scenario"]
    level = _LEVELS.get(scenario.get("name"))
    if (
        level is None
        or config["baseline_definition"].get("name") != "static_signal_review_v1"
        or config["metric_definition"].get("raw_event_format") != "episode_sensing_evidence_v1"
    ):
        return None
    sources = scenario.get("observation_sources", [])
    scale = 1 - Fraction(level)
    if (
        {s["kind"] for s in sources} != set(_NOMINAL)
        or len(sources) != len(_NOMINAL)
        or any(
            Fraction(str(s["delivery_probability"])) != scale * Fraction(_NOMINAL[s["kind"]])
            for s in sources
        )
    ):
        return None
    normalized = {k: v for k, v in scenario.items() if k not in {"name", "observation_sources"}}
    normalized["observation_sources"] = [
        {k: v for k, v in s.items() if k != "delivery_probability"} for s in sources
    ]
    return MatchedLossInput(
        level, canonical_sha256(dict(config) | {"scenario": normalized}), raw_semantic_sha256
    )


def _point(metrics: Mapping[str, Any]) -> dict[str, object] | None:
    sensing = metrics.get("sensing_evidence")
    if not sensing or sensing["conflict"] is None:
        return None
    sample = sensing["conflict"]
    delivered, lost = sample["delivered_origins"], sample["lost"]
    return {
        "scheduled_within_horizon": delivered + lost,
        "delivered": delivered,
        "lost": lost,
        "censored": sample["censored"],
        "not_covered": sample["not_covered"],
        "delivery_fraction": fraction(
            delivered, delivered + lost, "fraction_of_in_window_opportunities"
        ),
        "contrary_event_fraction": sample["contrary_events"],
        "submitted_candidates": metrics["counts"]["candidate_action_count"],
    }


def telemetry_degradation(
    plan: ComparisonPlan, rows: Sequence[Mapping[str, Any]], inputs: Mapping[str, MatchedLossInput]
) -> dict[str, object]:
    if len(plan.attempts) != len(rows):
        raise ValueError("Loss curve input differs from the declared slot population")
    groups: dict[tuple[int, str, str, str, str], list[int]] = defaultdict(list)
    outside = []
    for i, attempt in enumerate(plan.attempts):
        expected = attempt.expected
        if attempt.attempt_id != rows[i]["attempt_id"]:
            raise ValueError("Loss curve input does not match its prospective attempt")
        if (
            expected.scenario not in _LEVELS
            or expected.condition != "static_signal_review_v1"
            or attempt.comparison_mode != "controlled"
        ):
            outside.append({"attempt_id": attempt.attempt_id, "status": rows[i]["status"]})
            continue
        key = (
            attempt.seed,
            expected.code_commit,
            expected.condition,
            expected.seed_registry_sha256,
            expected.events_sha256,
        )
        groups[key].append(i)

    curves = []
    for key, indices in groups.items():
        by_level: dict[str, list[int]] = defaultdict(list)
        for i in indices:
            by_level[_LEVELS[plan.attempts[i].expected.scenario]].append(i)
        bases = set()
        points: list[dict[str, Any]] = []
        for level in _LEVELS.values():
            slots = []
            observed: dict[str, dict[str, object]] = {}
            unqualified = False
            for i in by_level[level]:
                a, row = plan.attempts[i], rows[i]
                basis = inputs.get(a.attempt_id)
                sample = (
                    _point(row["metrics"])
                    if row["status"] == "COMPLETED"
                    and row["metrics"] is not None
                    and basis is not None
                    and basis.level == level
                    else None
                )
                reason = row["reason"]
                fingerprint = None
                if sample is not None and basis is not None:
                    bases.add(basis.configuration_except_loss_sha256)
                    fingerprint = canonical_sha256(
                        {
                            "matching_inputs": basis.configuration_except_loss_sha256,
                            "measurement": sample,
                            "raw_semantic_sha256": basis.raw_semantic_sha256,
                        }
                    )
                    observed[fingerprint] = sample
                    reason = "verified_loss_point"
                elif row["status"] == "COMPLETED":
                    unqualified = True
                    reason = "unqualified_loss_or_measurement_profile"
                slots.append(
                    {
                        "attempt_id": a.attempt_id,
                        "invocation_id": a.invocation_id,
                        "expected_config_sha256": a.expected.config_sha256,
                        "status": row["status"],
                        "reason": reason,
                        "measurement_sha256": fingerprint,
                        "raw_semantic_sha256": basis.raw_semantic_sha256
                        if sample is not None and basis
                        else None,
                        "configuration_except_loss_sha256": basis.configuration_except_loss_sha256
                        if sample is not None and basis
                        else None,
                    }
                )
            if not slots:
                eligibility = "not_enrolled"
            elif unqualified:
                eligibility = "unqualified"
            elif not observed:
                eligibility = "unobserved"
            elif len(observed) > 1:
                eligibility = "discordant_repeats"
            else:
                eligibility = "observed"
            points.append(
                {
                    "additional_delivery_loss_exact": level,
                    "attempts": slots,
                    "declared": len(slots),
                    "status_counts": dict(Counter(s["status"] for s in slots)),
                    "distinct_verified_results": len(observed),
                    "eligibility": eligibility,
                    "observed": next(iter(observed.values()))
                    if eligibility == "observed"
                    else None,
                    "change_from_nominal": None,
                }
            )
        status = (
            "mismatched_nondegradation_inputs"
            if len(bases) > 1
            else "unobserved_nominal"
            if points[0]["observed"] is None
            else "all_levels_observed"
            if all(p["observed"] is not None for p in points)
            else "partial"
        )
        reference = points[0]["observed"]
        if status in ("partial", "all_levels_observed") and reference is not None:
            for pt in points:
                measured = pt["observed"]
                if measured is not None:
                    pt["change_from_nominal"] = {
                        "delivered": measured["delivered"] - reference["delivered"],
                        "submitted_candidates": measured["submitted_candidates"]
                        - reference["submitted_candidates"],
                    }
        curves.append(
            {
                "seed": key[0],
                "code_commit": key[1],
                "condition": key[2],
                "seed_registry_sha256": key[3],
                "events_sha256": key[4],
                "status": status,
                "verified_input_families": sorted(bases),
                "points": points,
            }
        )
    return {
        "format": "pacd-passive-telemetry-loss-grid-v1",
        "metric_id": "GEN-003",
        "axis": "fractional_reduction_from_nominal_delivery_probability",
        "declared_slots": len(rows),
        "outside_grid": outside,
        "curves": curves,
    }
