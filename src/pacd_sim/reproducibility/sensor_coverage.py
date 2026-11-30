"""Evaluator-only coverage accounting from verified passive-source records."""

import json
from collections import Counter
from typing import cast

from pacd_sim.configuration import ScenarioConfig


def verified_sensor_coverage(
    raw_rows: tuple[dict[str, object], ...], scenario: ScenarioConfig
) -> dict[str, object]:
    if scenario.guarded_review is None or scenario.observation_sources is None:
        raise ValueError("sensor coverage requires a passive source fixture")
    counts: dict[str, Counter[str]] = {}
    opportunities = []
    for row in raw_rows:
        if row["event_type"] != "sensor_opportunity":
            continue
        payload = json.loads(cast(str, row["payload_json"]))
        sensor = cast(str, row["entity_id"])
        status = cast(str, row["outcome"])
        counts.setdefault(sensor, Counter())[status] += 1
        opportunities.append({"sensor_id": sensor, "status": status, **payload})
    sources = []
    for source in sorted(scenario.observation_sources, key=lambda item: item.kind):
        sensor = f"sensor-{source.kind}"
        count = counts[sensor]
        sources.append(
            {
                "sensor_id": sensor,
                "source_kind": source.kind,
                "declared_opportunities": count.total(),
                "eligible": count.total() - count["not_covered"],
                "in_window": count["lost"] + count["delivered"],
                **{key: count[key] for key in ("delivered", "lost", "censored", "not_covered")},
            }
        )
    return {
        "format": "pacd-synthetic-sensor-coverage-v1",
        "horizon_tick": scenario.guarded_review.end_tick,
        "declared_opportunities": len(opportunities),
        "sources": sources,
        "opportunities": opportunities,
    }
