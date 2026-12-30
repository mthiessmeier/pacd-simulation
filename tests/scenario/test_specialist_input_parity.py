"""Compare delivered specialist arguments with the authenticated pre-arbitration trace."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import MATCHED_REVIEW_FILES, MATCHED_REVIEW_NAMES
from pacd_sim.defenders.baselines.static import propose_review
from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal
from pacd_sim.defenders.pacd.corroboration import CorroboratedReviewPlanner, ReviewStep
from pacd_sim.engine.scheduler import ScheduledEvent
from pacd_sim.harness import matched_review
from pacd_sim.harness import run as harness
from pacd_sim.harness.static_review import sensor_reading
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256, create_rng
from pacd_sim.reproducibility.verify import verify_run_with_summary
from pacd_sim.telemetry import generator

from .test_approval_burden import Command
from .test_paired_coordination import paired_plan

METRIC = "diagnostic_draft_dictionary.yaml"
REGISTRY = "diagnostic_debug_seeds.json"
SCENARIO = "diagnostic_guarded_benign.yaml"
SEED = 424242
SENSOR = "sensor-synthetic-diagnostic"
SUBJECT = "identity-guarded-user"
EVENTS = [
    "event-guarded-first",
    "event-guarded-tie",
    "event-guarded-next",
    "event-guarded-followup",
]
DELIVERED = [2, 2, 3, 5]


def _document(
    ws: IsolatedWorkspace, version: int, *, metric: str = METRIC, pairs: int = 1
) -> dict[str, Any]:
    doc = paired_plan(ws, metric)
    doc["format"] = f"pacd-development-comparison-plan-v{version}"
    doc["attempts"] = doc["attempts"][: 2 * pairs]
    for i, name in enumerate(MATCHED_REVIEW_FILES):
        inputs = harness.validate_diagnostic_configuration_files(
            ws.repo_root,
            metric_file=metric,
            seed_file=REGISTRY,
            scenario_file=SCENARIO,
            defender_file=name,
        )
        for slot in doc["attempts"][i::2]:
            expected = slot["expected"]
            assert expected["config_sha256"] == inputs["config_hash"]
            expected["seed_registry_sha256"] = inputs["seed_registry_hash"]
            if "metric_dictionary_sha256" in inputs:
                expected["metric_dictionary_sha256"] = inputs["metric_dictionary_sha256"]
    return doc


def _pin(ws: IsolatedWorkspace, doc: dict[str, Any], name: str = "specialists.json") -> list[str]:
    path = ws.root / name
    path.write_bytes(canonical_json_bytes(ComparisonPlan.model_validate(doc)))
    return ["--plan", str(path), "--plan-sha256", hashlib.sha256(path.read_bytes()).hexdigest()]


def _launch(
    ws: IsolatedWorkspace,
    pin: list[str],
    slot: dict[str, Any],
    *,
    registry: str = REGISTRY,
    metric: str = METRIC,
) -> list[str]:
    index = MATCHED_REVIEW_NAMES.index(slot["expected"]["condition"])
    return [
        "diagnostic",
        *pin,
        "--scenario",
        str(ws.config_root / "scenarios" / SCENARIO),
        "--baseline",
        str(ws.config_root / "defenders" / MATCHED_REVIEW_FILES[index]),
        "--metrics",
        str(ws.config_root / "metrics" / metric),
        "--seeds",
        str(ws.config_root / "seeds" / registry),
        "--seed",
        str(SEED),
        "--invocation-id",
        slot["invocation_id"],
    ]


@dataclass
class _Trace:
    components: list[tuple[int, str]] = field(default_factory=list)
    sensors: list[dict[str, object]] = field(default_factory=list)
    profiles: list[dict[str, object]] = field(default_factory=list)
    observations: list[generator.Observation] = field(default_factory=list)
    roles: list[tuple[str, dict[str, object], dict[str, object] | None]] = field(
        default_factory=list
    )

    @staticmethod
    def visible(reading: BaselineObservation) -> dict[str, object]:
        # Examine the live object as well as the wire. A projection could hide an extra field.
        assert type(reading) is BaselineObservation
        assert vars(reading).keys() == {"tick", "subject_id", "signal"}
        assert vars(reading) == reading.model_dump() and not reading.model_extra
        return dict(vars(reading))


@contextmanager
def _observe_boundaries() -> Iterator[_Trace]:
    """Delegate every call unchanged and record only the synthetic test inputs."""
    trace = _Trace()
    generate = generator.SyntheticTelemetryGenerator.generate
    observe = CorroboratedReviewPlanner.observe

    def component(run_seed: int, namespace: str) -> np.random.Generator:
        trace.components.append((run_seed, namespace))
        rng = create_rng(run_seed, namespace)
        # Rebuild the component seed independently. Zero noise alone cannot expose an
        # unintended stream change. Comparing state here consumes no random samples.
        material = json.dumps(
            {
                "domain": "pacd-simulation/component-seed/v1",
                "namespace": namespace,
                "run_seed": run_seed,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
        expected_seed = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
        assert rng.bit_generator.state == np.random.default_rng(expected_seed).bit_generator.state
        return rng

    def deliver(
        provider: generator.SyntheticTelemetryGenerator, event: ScheduledEvent
    ) -> generator.Observation | None:
        trace.sensors.append(provider.sensor.model_dump())
        trace.profiles.append(provider._profile.model_dump())
        result = generate(provider, event)
        if result is not None:
            trace.observations.append(result)
        return result

    def propose(reading: BaselineObservation) -> ReviewProposal | None:
        visible = trace.visible(reading)
        result = propose_review(reading)
        trace.roles.append(("static", visible, result.model_dump() if result else None))
        return result

    def corroborate(planner: CorroboratedReviewPlanner, reading: BaselineObservation) -> ReviewStep:
        visible = trace.visible(reading)
        step = observe(planner, reading)
        trace.roles.append(("pacd", visible, step.proposal.model_dump() if step.proposal else None))
        return step

    with (
        patch.object(generator, "create_rng", component),
        patch.object(generator.SyntheticTelemetryGenerator, "generate", deliver),
        patch.object(matched_review, "propose_review", propose),
        patch.object(CorroboratedReviewPlanner, "observe", corroborate),
    ):
        yield trace


def _assert_equalized_inputs(trace: _Trace, run: Path, ws: IsolatedWorkspace) -> None:
    raw = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
    observations = [r for r in raw if r["event_type"] == "observation"]
    ballots = [r for r in raw if r["event_type"] == "baseline_decision"]
    assert trace.components == [(SEED, f"telemetry/{SENSOR}/{event}") for event in EVENTS]
    assert len(trace.sensors) == len(trace.profiles) == len(observations) == len(ballots) == 4
    assert len(trace.roles) == 8
    verified, material = verify_run_with_summary(
        run, workspace_root=ws.root, repo_root=ws.repo_root, include_observations=True
    )
    assert verified.valid and material is not None and len(material.observations) == 4
    proposal = {
        "target_id": SUBJECT,
        "action_type": "require_human_review",
        "requested_authority": "human",
    }
    for i, (event, tick) in enumerate(zip(EVENTS, DELIVERED, strict=True)):
        sensor, detector = trace.sensors[i], trace.profiles[i]
        assert sensor["id"] == SENSOR and sensor["detector_profile_id"] == detector["id"]
        assert (
            sensor["enabled"] is True and sensor["delay_ticks"] == 1 and sensor["coverage"] == 1.0
        )
        assert detector["noise_standard_deviation"] == 0.0
        assert detector["benign_signal_mean"] == detector["adversary_signal_mean"] == 0.9
        item = trace.observations[i]
        assert item.event_id == event and item.sensor_id == SENSOR and item.identity_id == SUBJECT
        assert item.integrity == 1.0 and item.tick == item.event_tick + 1 == tick
        assert observations[i]["tick"] == ballots[i]["tick"] == tick
        assert observations[i]["entity_id"] == ballots[i]["entity_id"] == SUBJECT
        assert json.loads(observations[i]["payload_json"]) == {
            "event_id": event,
            "event_kind": "benign_administrative",
            "sensor_id": SENSOR,
            "signal": 0.9,
            "synthetic": True,
        }
        expected = {"tick": tick, "subject_id": SUBJECT, "signal": 0.9}
        assert material.observations[i].model_dump() == expected
        assert trace.roles[2 * i : 2 * i + 2] == [
            ("pacd", expected, proposal if i >= 2 else None),
            ("static", expected, proposal),
        ]
        ballot = json.loads(ballots[i]["payload_json"])
        assert ballot["observation_id"] == item.id
        assert ballot["observation_sha256"] == canonical_sha256(expected)
        assert ballot["specialist_review"]["opportunity"] is (i == 2)


@pytest.mark.reproducibility
@pytest.mark.parametrize("version", [2, 3])
def test_specialists_receive_identical_minimal_inputs_before_the_arbitration_difference(
    isolated_workspace: IsolatedWorkspace, command: Command, version: int
) -> None:
    ws = isolated_workspace
    doc = _document(ws, version)
    pin = _pin(ws, doc)
    traces, configs = {}, {}
    for i in (1, 0):
        with _observe_boundaries() as trace:
            run = Path(command(*_launch(ws, pin, doc["attempts"][i]))["run_dir"])
        _assert_equalized_inputs(trace, run, ws)
        traces[i] = trace
        config = json.loads((run / "canonical_config.json").read_bytes())
        assert canonical_sha256(config) == doc["attempts"][i]["expected"]["config_sha256"]
        baseline = config["baseline_definition"]
        assert baseline.pop("name") == MATCHED_REVIEW_NAMES[i]
        assert baseline["actions"] == "require_human_review"
        assert baseline["observations"] == "synthetic_only"
        configs[i] = config
    assert configs[0] == configs[1] and traces[0] == traces[1]
    assert canonical_sha256(traces[0].sensors) == canonical_sha256(traces[1].sensors)
    assert canonical_sha256(traces[0].profiles) == canonical_sha256(traces[1].profiles)
    view = command("metrics", *pin, "--fairness-modes")
    modes = view["fairness_modes"]
    assert modes["eligible_controlled_pairs"] == 1
    assert [m["verified_attempts"] for m in modes["modes"]] == [2, 0]
    pair = view["paired_coordination"]["pairs"][0]
    assert pair["status"] == "matched"
    left, right = pair["coordinated"], pair["independent"]
    assert left["decision_inputs_sha256"] == right["decision_inputs_sha256"]
    assert left["forwarded_referrals"] == 1 and right["forwarded_referrals"] == 2
    assert pair["independent_minus_coordinated"]["unavailable_mission_ticks"] == 0


@pytest.mark.negative
@pytest.mark.parametrize("field", ["tick", "subject_id", "signal", "sensor_delay"])
def test_changed_delivery_cannot_supply_a_verified_pair_difference(
    isolated_workspace: IsolatedWorkspace, command: Command, field: str
) -> None:
    ws = isolated_workspace
    doc = _document(ws, 3)
    pin = _pin(ws, doc)
    left, right = doc["attempts"]
    command(*_launch(ws, pin, left))
    changes = {"tick": 4, "subject_id": None, "signal": 0.89}
    injected: list[str] = []

    def changed(observation: generator.Observation) -> BaselineObservation:
        reading = sensor_reading(observation)
        if observation.event_id == EVENTS[-1] and field in changes:
            injected.append(field)
            return BaselineObservation.model_validate(
                reading.model_dump() | {field: changes[field]}
            )
        return reading

    def sensor(**options: object) -> generator.Sensor:
        if field == "sensor_delay":
            injected.append(field)
            options["delay_ticks"] = 2
        return generator.Sensor.model_validate(options)

    injection = (
        patch.object(harness, "Sensor", sensor)
        if field == "sensor_delay"
        else patch.object(harness, "sensor_reading", changed)
    )
    with (
        injection,
        patch.object(matched_review, "propose_review", wraps=propose_review) as role,
    ):
        result = command(*_launch(ws, pin, right), code=1 if field == "sensor_delay" else 2)
    assert injected == [field]
    if field == "sensor_delay":
        assert result["status"] == "FAILED"
        role.assert_not_called()
    else:
        assert "delivered tick, subject_id and signal" in result["reason"]
        assert role.call_count == 3
    invocation = right["invocation_id"]
    assert not (ws.root / "var/receipts" / (invocation + ".json")).exists()
    (run,) = ws.output_root.glob("*-" + invocation)
    assert json.loads((run / "status.json").read_bytes())["completion_status"] == "FAILED"
    assert command("verify", str(run), code=1)["valid"] is False
    assert "metrics" not in command("metrics", str(run), code=1)
    report = command("metrics", *pin, "--fairness-modes")
    assert report["completion_fraction"]["value"] == 0.5
    assert report["attempts"][1]["metrics"] is None
    assert report["fairness_modes"]["eligible_controlled_pairs"] == 0
    pair = report["paired_coordination"]["pairs"][0]
    assert pair["status"] == "partner_not_completed"
    assert all(delta is None for delta in pair["independent_minus_coordinated"].values())
