"""Check the observed identities linking evaluator declarations, deliveries and decisions."""

import json
from collections.abc import Mapping
from typing import Any, cast

from pacd_sim.configuration import EventConfig, ObservationSource, ScenarioConfig
from pacd_sim.reproducibility.canonical import canonical_sha256


def _passive_delivery(
    row: Mapping[str, object],
    payload: Mapping[str, Any],
    event: EventConfig,
    source: ObservationSource,
    observation_id: str,
    horizon: float,
) -> int | None:
    due = event.tick + source.delay_ticks if event.id in source.event_ids else None
    status = row["outcome"]
    expected_status = "not_covered" if due is None else "censored" if due > horizon else None
    if (
        row["tick"] != horizon
        or type(payload["measured_tick"]) is not int
        or (payload["due_tick"] is not None and type(payload["due_tick"]) is not int)
        or (payload["delivered_tick"] is not None and type(payload["delivered_tick"]) is not int)
        or payload["measured_tick"] != event.tick
        or payload["due_tick"] != due
        or (status != expected_status if expected_status else status not in {"delivered", "lost"})
    ):
        raise ValueError("Sensor opportunity contradicts its governed source and horizon")
    if expected_status is None and (
        (source.delivery_probability == 0 and status != "lost")
        or (source.delivery_probability == 1 and status != "delivered")
    ):
        raise ValueError("Sensor delivery contradicts its governed coverage")
    if status == "delivered":
        if (
            payload["observation_id"] != observation_id
            or payload["delivered_tick"] != due
            or due is None
        ):
            raise ValueError("Delivered opportunity differs from its observation identity or time")
        return due
    elif payload["observation_id"] is not None or payload["delivered_tick"] is not None:
        raise ValueError("An undelivered opportunity claims an observation")
    return None


def _processing_stages(
    rows: list[dict[str, object]],
    index: int,
    observation_id: str,
    subject: str,
    hypothesis_subject: str,
    tick: float,
    signal: object,
) -> set[int]:
    if index + 3 >= len(rows):
        raise ValueError("Observation has no complete processing chain")
    evidence, state, hypothesis = rows[index + 1 : index + 4]
    evidence_data = json.loads(str(evidence["payload_json"]))
    hypothesis_data = json.loads(str(hypothesis["payload_json"]))
    measurements = (
        evidence_data.get("confidence"),
        evidence_data.get("integrity"),
        hypothesis_data.get("compromise_probability"),
    )
    if any(type(v) not in (int, float) or not 0 <= v <= 1 for v in measurements):
        raise ValueError("Evidence or belief observation is outside its typed probability range")
    classifications = (
        "benign_negative_control",
        "synthetic_adversary_indicator",
        "unlabelled_sensor_measurement",
    )
    if (
        evidence_data.get("classification") not in classifications
        or hypothesis_data.get("classification") not in classifications
    ):
        raise ValueError("Unknown evidence or belief classification in the observation chain")
    if (
        evidence["event_type"] != "evidence"
        or state["event_type"] != "state_update"
        or hypothesis["event_type"] != "hypothesis"
        or any(r["tick"] != tick for r in (evidence, state, hypothesis))
        or evidence["entity_id"] != subject
        or hypothesis["entity_id"] != hypothesis_subject
        or evidence_data["evidence_id"] != "evidence-" + observation_id
    ):
        raise ValueError("Evidence or belief does not bind the original observation occurrence")
    stages = {index + 1, index + 3}
    if index + 4 < len(rows) and rows[index + 4]["event_type"] in {
        "baseline_decision",
        "defender_decision",
    }:
        decision = rows[index + 4]
        details = json.loads(str(decision["payload_json"]))
        observed = {
            "tick": int(tick),
            "subject_id": None if subject == "synthetic-unknown" else subject,
            "signal": signal,
        }
        if (
            decision["tick"] != tick
            or decision["entity_id"] != subject
            or details["observation_id"] != observation_id
            or details["observation_sha256"] != canonical_sha256(observed)
        ):
            raise ValueError("Condition decision does not bind the original delivered observation")
        stages.add(index + 4)
    return stages


def validate_reading_bindings(scenario: ScenarioConfig, rows: list[dict[str, object]]) -> None:
    """Reconcile retained wire references without resampling a historical sensor."""
    declared = {event.id: event for event in scenario.events}
    sources = {f"sensor-{s.kind}": s for s in scenario.observation_sources or ()}
    delivered: dict[tuple[str, str], float] = {}
    announced: dict[tuple[str, str], float] = {}
    opportunities: set[tuple[str, str]] = set()
    expected_processing: set[int] = set()
    order: list[tuple[float, int, str, str]] = []
    for index, row in enumerate(rows):
        kind = row["event_type"]
        payload = json.loads(str(row["payload_json"]))
        if index < len(rows) - 1 and (
            "evaluator_scenario" in payload or "evaluator_condition" in payload
        ):
            raise ValueError("Evaluator declarations belong only to the terminal raw event")
        if kind in {"evidence", "hypothesis", "baseline_decision", "defender_decision"}:
            if index not in expected_processing:
                raise ValueError("Processing record has no preceding observation in its occurrence")
            continue
        if kind not in {"observation", "sensor_opportunity"}:
            continue
        event = declared.get(payload.get("event_id"))
        if event is None:
            raise ValueError("Delivery does not name an original event")
        sensor = row["entity_id"] if kind == "sensor_opportunity" else payload.get("sensor_id")
        if not isinstance(sensor, str):
            raise ValueError("Missing original sensor identity")
        pair = (sensor, event.id)
        observation_id = f"observation-{sensor}-{event.id}"
        source = sources.get(sensor)
        if sources and source is None:
            raise ValueError("Delivery does not name a governed sensor")
        if kind == "sensor_opportunity":
            if source is None or pair in opportunities or payload["source_kind"] != source.kind:
                raise ValueError("Duplicate or ungoverned sensor opportunity")
            opportunities.add(pair)
            delivery_tick = _passive_delivery(
                row, payload, event, source, observation_id, cast(float, rows[-1]["tick"])
            )
            if delivery_tick is not None:
                announced[pair] = delivery_tick
            continue
        tick = cast(float, row["tick"])
        subject = event.identity_id or "synthetic-unknown"
        if (
            pair in delivered
            or payload.get("synthetic") is not True
            or type(payload.get("signal")) not in (int, float)
            or not 0 <= payload["signal"] <= 1
            or row["entity_id"] != subject
            or row["outcome"] != "observed"
            or payload["event_kind"] != ("sensor_measurement" if sources else event.kind)
            or (not sources and sensor != "sensor-synthetic-diagnostic")
            or tick
            != event.tick + (source.delay_ticks if source else scenario.telemetry.delay_ticks)
        ):
            raise ValueError(
                "Observed reading contradicts the original sensor, event, subject or delivery tick"
            )
        delivered[pair] = tick
        order.append((tick, event.tick, event.id, sensor))
        expected_processing.update(
            _processing_stages(
                rows,
                index,
                observation_id,
                subject,
                event.identity_id or "belief-state-synthetic",
                tick,
                payload["signal"],
            )
        )
    if order != sorted(order):
        raise ValueError("Observed deliveries are out of their governed source order")
    if sources:
        if (
            opportunities != {(sensor, event) for sensor in sources for event in declared}
            or announced != delivered
        ):
            raise ValueError(
                "Observed deliveries do not reconcile to the passive opportunity inventory"
            )
    elif {pair[1] for pair in delivered} != set(declared):
        raise ValueError("Full-coverage readings do not reconcile to the original event inventory")
