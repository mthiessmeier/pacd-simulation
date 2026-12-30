"""Passive, seed-reproducible measurements from scenario-local synthetic sources."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from pacd_sim.configuration import ObservationSource
from pacd_sim.engine.scheduler import ScheduledEvent
from pacd_sim.telemetry.generator import (
    DetectorProfile,
    Observation,
    Sensor,
    SyntheticTelemetryGenerator,
)

type DeliveryStatus = Literal["not_covered", "censored", "lost", "delivered"]


@dataclass(frozen=True)
class Opportunity:
    source_kind: str
    sensor_id: str
    event_id: str
    measured_tick: int
    due_tick: int | None
    status: DeliveryStatus
    observation: Observation | None

    def audit_payload(self) -> dict[str, object]:
        return {
            "source_kind": self.source_kind,
            "event_id": self.event_id,
            "measured_tick": self.measured_tick,
            "due_tick": self.due_tick,
            "observation_id": self.observation.id if self.observation else None,
            "delivered_tick": self.observation.tick if self.observation else None,
        }


def source_opportunities(
    sources: tuple[ObservationSource, ...],
    events: Iterable[ScheduledEvent],
    *,
    seed: int,
    version: str,
    horizon: int,
    noise: float,
) -> tuple[Opportunity, ...]:
    """Reconcile each source/event pair at the observation horizon, including absent readings."""
    generators: list[tuple[ObservationSource, SyntheticTelemetryGenerator]] = []
    for source in sorted(sources, key=lambda item: item.kind):
        profile = DetectorProfile(
            id=f"profile-{source.kind}",
            configuration_version=version,
            benign_signal_mean=source.signal_mean,
            adversary_signal_mean=source.signal_mean,
            unknown_signal_mean=source.signal_mean,
            noise_standard_deviation=noise,
        )
        sensor = Sensor(
            id=f"sensor-{source.kind}",
            configuration_version=version,
            detector_profile_id=profile.id,
            delay_ticks=source.delay_ticks,
            coverage=source.delivery_probability,
        )
        generators.append((source, SyntheticTelemetryGenerator(seed, sensor, profile)))
    opportunities: list[Opportunity] = []
    for event in sorted(events, key=lambda item: (item.tick, item.id)):
        measurement = event.model_copy(update={"kind": "sensor_measurement"})
        for source, generator in generators:
            due = event.tick + source.delay_ticks if event.id in source.event_ids else None
            observation = None
            status: DeliveryStatus
            if due is None:
                status = "not_covered"
            elif due > horizon:
                status = "censored"
            else:
                observation = generator.generate(measurement)
                if observation is not None and source.diagnostic_fault is not None:
                    # Operate only on the sampled value. Never consult the scripted label.
                    if source.diagnostic_fault == "invert_signal_v1":
                        observation = observation.model_copy(
                            update={"signal": 1.0 - observation.signal}
                        )
                    else:
                        observation = observation.model_copy(update={"integrity": 0.0})
                status = "lost" if observation is None else "delivered"
            opportunities.append(
                Opportunity(
                    source.kind, generator.sensor.id, event.id, event.tick, due, status, observation
                )
            )
    return tuple(opportunities)


def ordered_deliveries(opportunities: tuple[Opportunity, ...]) -> tuple[Observation, ...]:
    return tuple(
        sorted(
            (item.observation for item in opportunities if item.observation is not None),
            key=lambda item: (item.tick, item.event_tick, item.event_id, item.sensor_id),
        )
    )
