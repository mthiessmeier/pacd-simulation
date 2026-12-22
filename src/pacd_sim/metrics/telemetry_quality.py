"""Evaluator-only contrasts of independently replayed, single-impairment controls."""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.configuration import ScenarioConfig
from pacd_sim.constants import PASSIVE_QUALITY
from pacd_sim.evidence.context import MAX_AGE_TICKS
from pacd_sim.metrics.fractions import fraction
from pacd_sim.metrics.telemetry_delay import passive_measurement
from pacd_sim.reproducibility.canonical import canonical_sha256, derive_component_seed

_REFERENCE = "diagnostic_sensor_clear"
_CONDITION = "static_signal_review_v1"

type _Row = Mapping[str, Any]


@dataclass(frozen=True)
class QualityInput:
    """A completed episode's observations and the identity of every common input."""

    name: str
    seed: int
    config_sha256: str
    common_sha256: str
    streams_sha256: str
    raw_semantic_sha256: str
    measurement: dict[str, Any]


def _common(config: _Row) -> str:
    # Only strip fields whose values the typed scenario checks against the named
    # intervention. Ordering, eligibility, means, script, clock and review all remain.
    scenario = dict(config["scenario"])
    del scenario["name"]
    scenario["telemetry"] = {
        k: v for k, v in scenario["telemetry"].items() if k != "noise_standard_deviation"
    }
    scenario["observation_sources"] = [
        {
            k: v
            for k, v in s.items()
            if k not in {"delay_ticks", "delivery_probability", "diagnostic_fault"}
        }
        for s in scenario["observation_sources"]
    ]
    return canonical_sha256(dict(config) | {"scenario": scenario})


def _source_counts(measurement: _Row) -> list[dict[str, object]]:
    """Attribute silence to the sensor whose delivery was due."""
    readings = {r["observation_id"]: r for r in measurement["attribution"]["readings"]}
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for item in measurement["opportunities"]:
        values = counts[item["sensor_id"]]
        values[item["status"]] += 1
        if item["status"] != "delivered":
            continue
        record = readings.pop(item["observation_id"])
        if (record["sensor_id"], record["event_id"]) != (item["sensor_id"], item["event_id"]):
            raise ValueError("Review input belongs to a different sensor or event")
        values["stale_delivered"] += int(item["age_ticks"] > MAX_AGE_TICKS)
        values["quiet_delivered"] += int(item["quiet"])
        values["failed_integrity"] += int(record["integrity"] == 0.0)
        values["submitted_candidates"] += int(record["candidate_action_id"] is not None)
    if readings:
        raise ValueError("Review input lacks an attributed delivery")
    result = []
    for sensor, count in sorted(counts.items()):
        due = count["delivered"] + count["lost"]
        result.append(
            {
                "sensor_id": sensor,
                "covered": due + count["censored"],
                "due_in_window": due,
                **{
                    key: count[key]
                    for key in (
                        "not_covered",
                        "censored",
                        "lost",
                        "delivered",
                        "stale_delivered",
                        "quiet_delivered",
                        "failed_integrity",
                        "submitted_candidates",
                    )
                },
                "loss_fraction": fraction(count["lost"], due, "fraction_of_due_readings"),
                "quiet_fraction": fraction(
                    count["quiet_delivered"], count["delivered"], "fraction_of_deliveries"
                ),
            }
        )
    return result


@dataclass(frozen=True)
class QualityDesign:
    """The matching key and scheduled observations before reading any outcomes."""

    common_sha256: str
    streams: list[dict[str, str]]
    acquisitions: frozenset[tuple[str, str, int]]
    horizon_tick: int

    @property
    def streams_sha256(self) -> str:
        return canonical_sha256(self.streams)


def quality_design(config: _Row, seed: int) -> QualityDesign | None:
    """Check the registered dose before excluding its parameters from the matching key."""
    if (
        config["scenario"].get("name") not in PASSIVE_QUALITY
        or config["baseline_definition"].get("name") != _CONDITION
        or config["metric_definition"].get("raw_event_format") != "episode_sensing_evidence_v1"
    ):
        return None
    scenario = ScenarioConfig.model_validate(config["scenario"])
    if scenario.guarded_review is None or scenario.observation_sources is None:
        raise ValueError("Missing governed passive observations")
    # These are scheduled stream identities. A censored, uncovered or disabled
    # delivery does not imply that a draw was actually consumed.
    streams = []
    for source in sorted(scenario.observation_sources, key=lambda s: s.kind):
        for event in sorted(source.event_ids):
            namespace = f"telemetry/sensor-{source.kind}/{event}"
            streams.append(
                {
                    "namespace": namespace,
                    "component_seed_hex": f"{derive_component_seed(seed, namespace):016x}",
                }
            )
    acquisitions = frozenset(
        (f"sensor-{s.kind}", e.id, e.tick)
        for s in scenario.observation_sources
        for e in scenario.events
    )
    return QualityDesign(_common(config), streams, acquisitions, scenario.guarded_review.end_tick)


def matched_quality_input(
    config: _Row, seed: int, raw_hash: str, rows: tuple[dict[str, object], ...]
) -> QualityInput | None:
    """Project only the opted-in, replay-verified passive study after terminal verification."""
    design = quality_design(config, seed)
    if design is None:
        return None
    measurement = passive_measurement(rows, design.horizon_tick)
    actual = [
        (item["sensor_id"], item["event_id"], item["measured_tick"])
        for item in measurement["opportunities"]
    ]
    if len(actual) != len(design.acquisitions) or set(actual) != design.acquisitions:
        raise ValueError("Passive acquisition census differs from the configured population")
    measurement["by_sensor"] = _source_counts(measurement)
    measurement["scheduled_streams"] = design.streams
    return QualityInput(
        config["scenario"]["name"],
        seed,
        canonical_sha256(config),
        design.common_sha256,
        design.streams_sha256,
        raw_hash,
        measurement,
    )


def _point(
    name: str, slots: list[_Row], inputs: Mapping[str, QualityInput], pin: str
) -> dict[str, Any]:
    observed = {}
    attempts = []
    incomplete_evidence = False
    for slot in slots:
        aid = slot["attempt_id"]
        value = inputs.get(aid) if slot["status"] == "COMPLETED" else None
        if value is not None and (
            slot["metrics"] is None
            or not slot["run_id"]
            or slot["observed"] != slot["expected"]
            or slot["observed_invocation_id"] != slot["invocation_id"]
            or slot["observed_plan_sha256"] != pin
            or slot["observed_seed"] != slot["seed"]
            or value.name != name
            or value.seed != slot["seed"]
            or value.config_sha256 != slot["expected"]["config_sha256"]
        ):
            value = None
        rejected = slot["status"] == "COMPLETED" and value is None
        incomplete_evidence |= rejected
        digest = None
        if value is not None:
            digest = canonical_sha256(
                [
                    value.config_sha256,
                    value.common_sha256,
                    value.streams_sha256,
                    value.raw_semantic_sha256,
                    value.measurement,
                ]
            )
            observed[digest] = value
        attempts.append(
            {
                "attempt_id": aid,
                "invocation_id": slot["invocation_id"],
                "run_id": slot["run_id"],
                "status": slot["status"],
                "reason": "unqualified_quality_input" if rejected else slot["reason"],
                "config_sha256": slot["expected"]["config_sha256"],
                "common_sha256": value.common_sha256 if value else None,
                "streams_sha256": value.streams_sha256 if value else None,
                "raw_semantic_sha256": value.raw_semantic_sha256 if value else None,
                "measurement_sha256": digest,
            }
        )
    eligibility = (
        "not_enrolled"
        if not slots
        else "unqualified"
        if incomplete_evidence
        else "unobserved"
        if not observed
        else "discordant_repeats"
        if len(observed) > 1
        else "observed"
    )
    qualified = next(iter(observed.values())) if eligibility == "observed" else None
    return {
        "scenario": name,
        "intervention": dict(PASSIVE_QUALITY[name]._asdict()),
        "attempts": attempts,
        "declared": len(slots),
        "status_counts": dict(Counter(s["status"] for s in slots)),
        "distinct_verified_results": len(observed),
        "eligibility": eligibility,
        "common_sha256": qualified.common_sha256 if qualified else None,
        "streams_sha256": qualified.streams_sha256 if qualified else None,
        "observed": qualified.measurement if qualified else None,
    }


def _contrast(reference: _Row, point: _Row) -> dict[str, object]:
    """Use only paired observed signals, keeping absence out of the agreement denominator."""
    if reference["eligibility"] != "observed":
        return {"status": "reference_unavailable", "change": None}
    if point["eligibility"] != "observed":
        return {"status": "partner_unavailable", "change": None}
    if reference["common_sha256"] != point["common_sha256"]:
        return {"status": "different_common_inputs", "change": None}
    if reference["streams_sha256"] != point["streams_sha256"]:
        return {"status": "different_sensor_streams", "change": None}
    base, case = reference["observed"], point["observed"]
    changed = paired = 0
    for first, second in zip(base["opportunities"], case["opportunities"], strict=True):
        if any(first[k] != second[k] for k in ("sensor_id", "event_id", "measured_tick")):
            raise ValueError("Different acquisition identities in a matched comparison")
        if first["status"] == second["status"] == "delivered":
            paired += 1
            changed += int(first["signal"] != second["signal"])
    deltas = {
        key: case[key] - base[key]
        for key in (
            "delivered",
            "quiet_delivered",
            "lost",
            "censored",
            "fresh_at_delivery",
            "stale_at_delivery",
            "submitted_candidates",
        )
    }
    for key in ("candidates", "review_responses", "executions"):
        deltas["stale_" + key] = (
            case["attribution"][key]["stale"] - base["attribution"][key]["stale"]
        )
    deltas["failed_integrity"] = sum(
        sensor["failed_integrity"] for sensor in case["by_sensor"]
    ) - sum(sensor["failed_integrity"] for sensor in base["by_sensor"])
    return {
        "status": "matched",
        "change": deltas,
        "changed_signal_fraction": fraction(changed, paired, "fraction_of_paired_deliveries"),
    }


def telemetry_quality(
    plan: ComparisonPlan, rows: Sequence[_Row], inputs: Mapping[str, QualityInput]
) -> dict[str, Any]:
    """Keep per-seed, per-producer contrasts separate, including every retained slot."""
    groups: dict[tuple[int, str, str, str], dict[str, list[_Row]]] = {}
    outside = []
    pin = canonical_sha256(plan)
    for attempt, row in zip(plan.attempts, rows, strict=True):
        declared = attempt.model_dump(exclude={"unit_validation"})
        if any(row.get(k) != v for k, v in declared.items()):
            raise ValueError("Quality sample differs from its prospective slot")
        expected = attempt.expected
        if (
            attempt.comparison_mode != "controlled"
            or expected.condition != _CONDITION
            or expected.scenario not in PASSIVE_QUALITY
        ):
            outside.append({"attempt_id": attempt.attempt_id, "status": row["status"]})
            continue
        key = (
            attempt.seed,
            expected.code_commit,
            expected.seed_registry_sha256,
            expected.events_sha256,
        )
        groups.setdefault(key, defaultdict(list))[expected.scenario].append(row)
    comparisons = []
    for (seed, head, registry, events), group in groups.items():
        points = {name: _point(name, group[name], inputs, pin) for name in PASSIVE_QUALITY}
        reference = points[_REFERENCE]
        contrasts = {
            name: _contrast(reference, point)
            for name, point in points.items()
            if name != _REFERENCE
        }
        comparisons.append(
            {
                "seed": seed,
                "code_commit": head,
                "seed_registry_sha256": registry,
                "events_sha256": events,
                "points": points,
                "contrasts": contrasts,
                "all_matched": all(r["status"] == "matched" for r in contrasts.values()),
            }
        )
    return {
        "format": "pacd-passive-telemetry-quality-v1",
        "metric_id": "GEN-003",
        "reference": _REFERENCE,
        "condition": _CONDITION,
        "direction": "intervention_minus_reference",
        "quiet_signal_max_inclusive": 0.25,
        "fresh_age_max_inclusive": MAX_AGE_TICKS,
        "declared_slots": len(rows),
        "outside_grid": outside,
        "comparisons": comparisons,
    }
