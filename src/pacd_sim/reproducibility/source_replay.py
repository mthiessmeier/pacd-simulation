"""Independently reconstruct passive source coverage and deliveries from registered inputs."""

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.reproducibility.canonical import create_rng
from pacd_sim.telemetry.generator import Observation


def expected_source_records(
    scenario: ScenarioConfig, seed: int
) -> tuple[tuple[Observation, ...], list[dict[str, object]]]:
    if scenario.guarded_review is None or scenario.observation_sources is None:
        raise ValueError("passive source replay requires a governed horizon")
    horizon = scenario.guarded_review.end_tick
    records: list[dict[str, object]] = []
    delivered: list[Observation] = []
    for event in sorted(scenario.events, key=lambda item: (item.tick, item.id)):
        for source in sorted(scenario.observation_sources, key=lambda item: item.kind):
            sensor = f"sensor-{source.kind}"
            due = event.tick + source.delay_ticks if event.id in source.event_ids else None
            reading = None
            if due is None:
                outcome = "not_covered"
            elif due > horizon:
                outcome = "censored"
            else:
                rng = create_rng(seed, f"telemetry/{sensor}/{event.id}")
                received = (
                    source.delivery_probability > 0 and rng.random() <= source.delivery_probability
                )
                outcome = "delivered" if received else "lost"
                if received:
                    signal = rng.normal(
                        source.signal_mean, scenario.telemetry.noise_standard_deviation
                    )
                    reading = Observation(
                        id=f"observation-{sensor}-{event.id}",
                        event_id=event.id,
                        event_kind="sensor_measurement",
                        sensor_id=sensor,
                        tick=due,
                        event_tick=event.tick,
                        identity_id=event.identity_id,
                        configuration_version=scenario.protocol_version,
                        signal=max(0.0, min(1.0, float(signal))),
                    )
                    delivered.append(reading)
            records.append(
                {
                    "event_type": "sensor_opportunity",
                    "tick": float(horizon),
                    "entity_id": sensor,
                    "action_id": "",
                    "disposition": "",
                    "outcome": outcome,
                    "payload": {
                        "source_kind": source.kind,
                        "event_id": event.id,
                        "measured_tick": event.tick,
                        "due_tick": due,
                        "observation_id": reading.id if reading else None,
                        "delivered_tick": reading.tick if reading else None,
                    },
                }
            )
    delivered.sort(key=lambda item: (item.tick, item.event_tick, item.event_id, item.sensor_id))
    return tuple(delivered), records
