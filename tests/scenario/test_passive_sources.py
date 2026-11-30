"""Synthetic source coverage, delivery ordering and evaluator-only reconciliation."""

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import CONFIG_ROOT, IsolatedWorkspace
from pydantic import ValidationError
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.constants import ATTRIBUTED_METRIC_FILE, PASSIVE_SOURCE_FILES
from pacd_sim.engine.scheduler import ScheduledEvent
from pacd_sim.harness.run import ConfigurationError, _validate_sensing_sources, load_yaml_config
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.telemetry.sources import source_opportunities

from .test_approval_burden import Command


def _launch(ws: IsolatedWorkspace, command: Command, index: int, seed: int = 424242) -> Path:
    return Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / PASSIVE_SOURCE_FILES[index]),
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
            "--metrics",
            str(ws.config_root / "metrics" / ATTRIBUTED_METRIC_FILE),
            "--seed",
            str(seed),
        )["run_dir"]
    )


@pytest.mark.scenario
@pytest.mark.parametrize("outage", [False, True])
def test_verified_opportunity_census_and_source_clocks(
    isolated_workspace: IsolatedWorkspace, command: Command, outage: bool
) -> None:
    run = _launch(isolated_workspace, command, int(outage))
    result = command("verify", str(run), "--show-sensor-coverage", "--show-event-sequence")
    coverage = result["sensor_coverage"]
    assert coverage["horizon_tick"] == 8 and coverage["declared_opportunities"] == 18
    assert [event["id"] for event in result["event_sequence"]["events"]] == [
        "event-a",
        "event-b",
        "event-c",
    ]
    by_kind = {item["source_kind"]: item for item in coverage["sources"]}
    expected = {
        "identity": (3, 3),
        "endpoint": (2, 2),
        "saas": (2, 1),
        "cloud_service": (3, 1),
        "deception": (1, 1),
        "mission": (3, 1),
    }
    for kind, (eligible, expected_deliveries) in expected.items():
        item = by_kind[kind]
        delivered = 0 if outage else expected_deliveries
        censored = 2 if kind == "cloud_service" else 0
        assert (
            item["eligible"],
            item["delivered"],
            item["lost"],
            item["censored"],
            item["not_covered"],
        ) == (eligible, delivered, eligible - delivered - censored, censored, 3 - eligible)
        assert item["in_window"] == eligible - censored
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    census = [r for r in rows if r["event_type"] == "sensor_opportunity"]
    assert len(census) == 18 and all(
        (r["tick"], r["source_module"], r["action_id"]) == (8, "telemetry.sources", "")
        for r in census
    )
    assert rows[-19:-1] == census
    observed_rows = [r for r in rows if r["event_type"] == "observation"]
    observed = [(r["tick"], json.loads(r["payload_json"])) for r in observed_rows]
    assert all(p["event_kind"] == "sensor_measurement" for _, p in observed)
    assert [(tick, p["sensor_id"], p["event_id"]) for tick, p in observed] == (
        []
        if outage
        else [
            (2, "sensor-identity", "event-a"),
            (2, "sensor-deception", "event-b"),
            (3, "sensor-identity", "event-b"),
            (4, "sensor-endpoint", "event-a"),
            (5, "sensor-endpoint", "event-b"),
            (5, "sensor-saas", "event-c"),
            (6, "sensor-identity", "event-c"),
            (7, "sensor-mission", "event-c"),
            (8, "sensor-cloud_service", "event-a"),
        ]
    )
    for fact in coverage["opportunities"]:
        if fact["status"] == "delivered":
            assert (fact["delivered_tick"], fact["sensor_id"], fact["event_id"]) in [
                (t, p["sensor_id"], p["event_id"]) for t, p in observed
            ]
        else:
            assert fact["observation_id"] is None and fact["delivered_tick"] is None
            if fact["status"] == "censored":
                assert fact["due_tick"] > 8
    trace = command("evidence-trace", str(run))["evidence_trace"]
    assert [r["reading"]["source_key"] for r in trace["decisions"]] == (
        [] if outage else [1, 2, 1, 3, 3, 4, 1, 5, 6]
    )
    evidence = [r for r in rows if r["event_type"] == "evidence"]
    assert len(evidence) == len(observed)
    assert all(
        json.loads(r["payload_json"])["classification"] == "unlabelled_sensor_measurement"
        for r in evidence
    )
    assert all(r["event_type"] != "simulated_execution" for r in rows)
    if outage:
        assert set(r["event_type"] for r in rows) == {
            "sensor_opportunity",
            "run_started",
            "manifest",
        }


@pytest.mark.reproducibility
def test_duplicate_run_replays_source_streams_and_registered_seed_changes_delivery(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    reports = [
        command(
            "verify", str(_launch(isolated_workspace, command, 0, seed)), "--show-sensor-coverage"
        )
        for seed in (424242, 424242, 424243)
    ]
    first, repeat, other = reports
    assert first["raw_semantic_hash"] == repeat["raw_semantic_hash"] != other["raw_semantic_hash"]
    assert first["sensor_coverage"] == repeat["sensor_coverage"]

    def delivered(report: dict[str, object], sensor: str) -> list[str]:
        coverage = report["sensor_coverage"]
        assert isinstance(coverage, dict)
        return [
            item["event_id"]
            for item in coverage["opportunities"]
            if item["sensor_id"] == sensor and item["status"] == "delivered"
        ]

    assert delivered(first, "sensor-mission") == ["event-c"]
    assert delivered(other, "sensor-mission") == ["event-a", "event-b"]
    assert delivered(first, "sensor-saas") == ["event-c"]
    assert delivered(other, "sensor-saas") == ["event-a", "event-c"]


@pytest.mark.reproducibility
def test_source_noise_and_delivery_are_invariant_to_evaluator_truth() -> None:
    scenario = ScenarioConfig.model_validate(
        load_yaml_config(CONFIG_ROOT / "scenarios" / PASSIVE_SOURCE_FILES[0])
    )
    assert scenario.observation_sources
    event = ScheduledEvent(
        id="event-a",
        tick=1,
        kind="benign_administrative",
        identity_id="identity-a",
        configuration_version=scenario.protocol_version,
    )

    def stream(kind: str, seed: int) -> tuple[object, ...]:
        assert scenario.observation_sources is not None
        return source_opportunities(
            scenario.observation_sources,
            [event.model_copy(update={"kind": kind})],
            seed=seed,
            version=scenario.protocol_version,
            horizon=8,
            noise=0.1,
        )

    assert stream("benign_administrative", 424242) == stream("simulated_adversary", 424242)
    assert stream("benign_administrative", 424242) != stream("benign_administrative", 424243)


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    "mutation",
    ["source", "status", "clock", "absence", "order", "measurement", "truth", "missing_delivery"],
)
def test_rehashed_opportunity_withholds_coverage(
    isolated_workspace: IsolatedWorkspace, command: Command, mutation: str
) -> None:
    run = _launch(isolated_workspace, command, 0)
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    row = next(
        r for r in rows if r["event_type"] == "sensor_opportunity" and r["outcome"] == "lost"
    )
    if mutation in {"measurement", "truth", "missing_delivery"}:
        observed = next(r for r in rows if r["event_type"] == "observation")
        if mutation == "missing_delivery":
            rows.remove(observed)
        else:
            payload = json.loads(observed["payload_json"])
            if mutation == "truth":
                payload["event_kind"] = "benign_administrative"
            else:
                payload["signal"] = "not-a-measurement"
            observed["payload_json"] = canonical_json_bytes(payload).decode().strip()
    elif mutation == "source":
        row["entity_id"] = "sensor-endpoint"
    elif mutation == "status":
        row["outcome"] = "censored"
    elif mutation == "order":
        i = rows.index(row)
        rows[i], rows[i + 1] = rows[i + 1], rows[i]
    else:
        payload = json.loads(row["payload_json"])
        payload["due_tick" if mutation == "clock" else "observation_id"] = (
            8 if mutation == "clock" else "observation-sensor-mission-event-a"
        )
        row["payload_json"] = canonical_json_bytes(payload).decode().strip()
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)
    result = command("verify", str(run), "--show-sensor-coverage", code=1)
    assert not result["semantic_content_valid"] and "sensor_coverage" not in result


@pytest.mark.scenario
def test_source_contracts_and_governed_roles() -> None:
    path = CONFIG_ROOT / "scenarios" / PASSIVE_SOURCE_FILES[0]
    config = load_yaml_config(path)
    sources = config["observation_sources"]
    assert isinstance(sources, list)
    first = sources[0]
    events = config["events"]
    assert isinstance(events, list)
    many_events = [events[0] | {"id": f"event-{i}"} for i in range(17)]
    with pytest.raises(ValidationError, match="100-opportunity"):
        ScenarioConfig.model_validate(config | {"events": many_events})
    for bad in (
        None,
        [],
        [first, first],
        [first | {"kind": "network"}],
        [first | {"event_ids": ["absent"]}],
        [first | {"event_ids": ["event-a", "event-a"]}],
        [first | {"delivery_probability": 1.1}],
    ):
        with pytest.raises(ValidationError):
            ScenarioConfig.model_validate(config | {"observation_sources": bad})
    baseline = CONFIG_ROOT / "defenders/static_review.yaml"
    for spoof in (
        path.with_name("diagnostic_maintenance_window.yaml"),
        path.parent.parent / path.name,
    ):
        with pytest.raises(ConfigurationError, match="Passive sources"):
            _validate_sensing_sources(
                CONFIG_ROOT.parent,
                spoof,
                CONFIG_ROOT / "policies/diagnostic_safety.yaml",
                baseline,
                config,
                load_yaml_config(baseline),
            )
