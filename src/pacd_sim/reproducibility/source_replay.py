"""Independently reconstruct passive source coverage and deliveries from registered inputs."""

import numpy as np

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.reproducibility.canonical import create_rng, derive_component_seed
from pacd_sim.telemetry.generator import Observation


def expected_matched_observations(scenario: ScenarioConfig, seed: int) -> tuple[Observation, ...]:
    """Rebuild full-coverage matched events without using the producing detector."""
    guard = scenario.guarded_review
    if guard is None or scenario.observation_sources is not None:
        raise ValueError("Matched review requires the governed single detector")
    sensor = "sensor-synthetic-diagnostic"
    observations = []
    for event in sorted(scenario.events, key=lambda item: (item.tick, item.id)):
        key = derive_component_seed(seed, f"telemetry/{sensor}/{event.id}")
        rng = np.random.default_rng(key)
        # The coverage draw precedes noise even with full synthetic coverage.
        rng.random()
        signal = rng.normal(guard.matched_signal_mean, scenario.telemetry.noise_standard_deviation)
        observations.append(
            Observation(
                id=f"observation-{sensor}-{event.id}",
                configuration_version=scenario.protocol_version,
                tick=event.tick + scenario.telemetry.delay_ticks,
                event_id=event.id,
                event_tick=event.tick,
                event_kind=event.kind,
                sensor_id=sensor,
                identity_id=event.identity_id,
                signal=max(0.0, min(1.0, float(signal))),
                integrity=1.0,
            )
        )
    return tuple(observations)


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
                    bounded = max(0.0, min(1.0, float(signal)))
                    if source.diagnostic_fault == "invert_signal_v1":
                        bounded = 1.0 - bounded
                    reading = Observation(
                        id=f"observation-{sensor}-{event.id}",
                        event_id=event.id,
                        event_kind="sensor_measurement",
                        sensor_id=sensor,
                        tick=due,
                        event_tick=event.tick,
                        identity_id=event.identity_id,
                        configuration_version=scenario.protocol_version,
                        signal=bounded,
                        integrity=0.0 if source.diagnostic_fault == "failed_integrity_v1" else 1.0,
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
