"""Independent oracles for the registered, passive-only observation controls."""

import hashlib
import json
from collections import Counter
from copy import deepcopy
from typing import Any

import numpy as np
import pytest
from conftest import CONFIG_ROOT
from pydantic import ValidationError

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.constants import PASSIVE_QUALITY, PASSIVE_SOURCE_FILES
from pacd_sim.engine.scheduler import ScheduledEvent
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.reproducibility.source_replay import expected_source_records
from pacd_sim.telemetry.sources import Opportunity, ordered_deliveries, source_opportunities


def _config(name: str) -> dict[str, Any]:
    return load_yaml_config(CONFIG_ROOT / "scenarios" / f"diagnostic_sensor_{name}.yaml")


def test_interventions_leave_the_same_script_and_sensor_population() -> None:
    original = _config("fabric")
    assert [name.removeprefix("diagnostic_sensor_") for name in PASSIVE_QUALITY] == [
        "clear",
        "boundary",
        "late",
        "lossy",
        "blackout",
        "noisy",
        "inverted",
        "untrusted",
    ]
    for name in PASSIVE_QUALITY:
        row = _config(name.removeprefix("diagnostic_sensor_"))
        assert ScenarioConfig.model_validate(row).model_dump(mode="json") == row
        row["name"] = original["name"]
        row["telemetry"] = original["telemetry"]
        for sensor, reference in zip(
            row["observation_sources"], original["observation_sources"], strict=True
        ):
            sensor.pop("diagnostic_fault", None)
            for key in ("delay_ticks", "delivery_probability"):
                sensor[key] = reference[key]
        assert row == original
    # Existing files serialize without an added default, null or empty marker.
    for filename in PASSIVE_SOURCE_FILES:
        legacy = load_yaml_config(CONFIG_ROOT / "scenarios" / filename)
        if legacy["name"] not in PASSIVE_QUALITY:
            assert ScenarioConfig.model_validate(legacy).model_dump(mode="json") == legacy


@pytest.mark.negative
def test_unknown_misplaced_or_combined_faults_are_invalid() -> None:
    original = _config("inverted")
    snapshots = []
    invalid: tuple[object, ...] = (None, True, 0, "", "invert", "failed_integrity_v1", {})
    for value in invalid:
        data = deepcopy(original)
        data["observation_sources"][0]["diagnostic_fault"] = value
        snapshots.append(data)
    for key in ("observation_sources", "telemetry"):
        snapshots.append(original | {key: _config("noisy")[key]})
    for suffix in ("fabric", "noisy", "untrusted", "clear", "other"):
        snapshots.append(original | {"name": f"diagnostic_sensor_{suffix}"})
    fewer = deepcopy(original)
    fewer["observation_sources"].pop()
    snapshots.append(fewer)
    for k, v in (
        ("delay_ticks", 1),
        ("delivery_probability", 0.7),
        ("diagnostic_fault", "invert_signal_v1"),
    ):
        data = deepcopy(original)
        data["observation_sources"][1][k] = v
        snapshots.append(data)
    for sample in snapshots:
        with pytest.raises(ValidationError):
            ScenarioConfig.model_validate(sample)


def _draw(seed: int, kind: str, identifier: str, mean: float, sigma: float) -> tuple[float, float]:
    # Reproduce the declared component schedule without either simulation helper.
    definition = {
        "domain": "pacd-simulation/component-seed/v1",
        "namespace": f"telemetry/sensor-{kind}/{identifier}",
        "run_seed": seed,
    }
    material = json.dumps(definition, sort_keys=True, separators=(",", ":")).encode()
    component = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
    rng = np.random.default_rng(component)
    return float(rng.random()), float(np.clip(rng.normal(mean, sigma), 0, 1))


@pytest.mark.parametrize("seed", [424242, 424243])
@pytest.mark.parametrize("name", list(PASSIVE_QUALITY))
def test_known_stream_and_measurement_oracle(name: str, seed: int) -> None:
    scenario = ScenarioConfig.model_validate(_config(name.removeprefix("diagnostic_sensor_")))
    sources = scenario.observation_sources or ()
    assert sources and scenario.guarded_review and scenario.guarded_review.end_tick == 8

    def generate(kind: str) -> tuple[Opportunity, ...]:
        events = (
            ScheduledEvent(
                id=e.id,
                tick=e.tick,
                kind=kind,
                identity_id=e.identity_id,
                configuration_version=scenario.protocol_version,
            )
            for e in reversed(scenario.events)
        )
        return source_opportunities(
            tuple(reversed(sources)),
            events,
            seed=seed,
            version=scenario.protocol_version,
            horizon=8,
            noise=scenario.telemetry.noise_standard_deviation,
        )

    opportunities = generate("benign_administrative")
    assert opportunities == generate("simulated_adversary")
    deliveries, replay = expected_source_records(scenario, seed)
    assert ordered_deliveries(opportunities) == deliveries
    assert len(opportunities) == len(replay) == 18
    assert len({(o.sensor_id, o.event_id) for o in opportunities}) == 18
    counts = Counter(o.status for o in opportunities)
    assert counts["not_covered"] == 4
    assert counts["censored"] == (4 if name.endswith("_late") else 0)
    if name.endswith("_lossy"):
        assert 0 < counts["lost"] < 14
    else:
        assert counts["lost"] == (14 if name.endswith("_blackout") else 0)
    for item, receipt in zip(opportunities, replay, strict=True):
        assert receipt["outcome"] == item.status and receipt["entity_id"] == item.sensor_id
        assert receipt["payload"] == item.audit_payload()
        source = next(s for s in sources if s.kind == item.source_kind)
        tick = next(e.tick for e in scenario.events if e.id == item.event_id)
        assert item.measured_tick == tick
        if item.event_id not in source.event_ids:
            assert item.due_tick is None and item.observation is None
            assert item.status == "not_covered"
            continue
        due = tick + source.delay_ticks
        assert item.due_tick == due
        if due > 8:
            assert item.status == "censored" and item.observation is None
            continue
        draw, signal = _draw(
            seed,
            source.kind,
            item.event_id,
            source.signal_mean,
            scenario.telemetry.noise_standard_deviation,
        )
        if source.delivery_probability == 0 or draw > source.delivery_probability:
            assert item.status == "lost" and item.observation is None
            continue
        reading = item.observation
        assert item.status == "delivered" and reading is not None
        assert reading.event_kind == "sensor_measurement" and reading.tick == due
        changed = name.endswith("_inverted") and source.kind == "identity"
        flagged = name.endswith("_untrusted") and source.kind == "identity"
        assert reading.signal == (1.0 - signal if changed else signal)
        assert reading.integrity == (0.0 if flagged else 1.0)
