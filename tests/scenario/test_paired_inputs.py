"""Auditable controlled inputs on the same pair and denominator as POL-007."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import DEFAULT_METRIC_FILE
from pacd_sim.metrics.paired_inputs import controlled_inputs
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.receipts import receipt_path_for

from .test_approval_burden import Command
from .test_mission_allocation import _inventory, _withheld
from .test_specialist_input_parity import (
    DELIVERED,
    EVENTS,
    METRIC,
    SEED,
    SENSOR,
    SUBJECT,
    _document,
    _launch,
    _observe_boundaries,
    _pin,
)

FLAG = "--paired-inputs"


def _parity(result: dict[str, Any]) -> dict[str, Any]:
    assert result["report_sha256"] == canonical_sha256(
        {k: v for k, v in result.items() if k != "report_sha256"}
    )
    (pair,) = result["paired_coordination"]["pairs"]
    view: dict[str, Any] = pair["input_parity"]
    assert view["stream_basis"] == "reconstructed_component_ids"
    assert view["eligible"] is (pair["status"] == "matched")
    return view


def _seed(namespace: str) -> str:
    doc = {"domain": "pacd-simulation/component-seed/v1", "namespace": namespace, "run_seed": SEED}
    wire = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(wire).hexdigest()[:16]


@pytest.mark.reproducibility
@pytest.mark.parametrize(("version", "metric"), [(2, DEFAULT_METRIC_FILE), (3, METRIC)])
def test_paired_reading_fields_and_streams_identify_the_actual_exposure_and_preserve_unknowns(
    isolated_workspace: IsolatedWorkspace, command: Command, version: int, metric: str
) -> None:
    ws = isolated_workspace
    doc = _document(ws, version, metric=metric)
    pins = _pin(ws, doc)
    read = ["metrics", *pins, "--fairness-modes"]
    assert command("metrics", *pins[:2], FLAG, code=2)["status"] == "INVALID"
    absent = _parity(command(*read, FLAG))
    assert absent["agreement"] is absent["coordinated"] is absent["independent"] is None
    left, right = doc["attempts"]
    with _observe_boundaries() as actual:
        b = command(*_launch(ws, pins, right, metric=metric))
    assert command("metrics", b["run_dir"], FLAG, code=2)["status"] == "INVALID"
    partial = _parity(command(*read, FLAG))
    assert partial["independent"]["run_id"] == b["run_id"]
    assert partial["coordinated"] is partial["agreement"] is None
    a = command(*_launch(ws, pins, left, metric=metric))
    before = _inventory(Path(a["run_dir"]))
    legacy = command(*read)
    full = command(*read, FLAG)
    assert command(*read, FLAG) == full
    view = _parity(full)
    assert view["eligible"]
    assert set(view["agreement"]) == {
        "sensor",
        "visible_readings",
        "interface",
        "exogenous",
        "measurement",
    }
    assert all(view["agreement"].values())
    x, y = view["coordinated"], view["independent"]
    assert x["config_sha256"] != y["config_sha256"]
    assert x["inputs_sha256"] == y["inputs_sha256"] == canonical_sha256(x["inputs"])
    assert x["inputs"] == y["inputs"] and y == partial["independent"]
    for summary, run in ((x, a), (y, b)):
        assert summary["run_id"] == run["run_id"] and summary["config_sha256"] == run["config_hash"]
        assert summary["raw_semantic_sha256"] == run["raw_semantic_hash"]
    common = x["inputs"]
    assert x["component_sha256"] == {k: canonical_sha256(v) for k, v in common.items()}
    assert common["interface"]["reading_fields"] == ["tick", "subject_id", "signal"]
    assert common["interface"]["actions"] == "require_human_review"
    assert common["sensor"] == {
        "id": SENSOR,
        "coverage": 1.0,
        "enabled": True,
        "integrity": 1.0,
        "delay_ticks": 1,
        "matched_signal_mean": 0.9,
        "noise_standard_deviation": 0.0,
    }
    assert common["exogenous"]["events_sha256"] == left["expected"]["events_sha256"]
    streams = common["exogenous"]["streams"]
    readings = common["visible_readings"]
    assert len(streams) == len(EVENTS) == len(readings)
    for i, (event, tick) in enumerate(zip(EVENTS, DELIVERED, strict=True)):
        namespace = f"telemetry/{SENSOR}/{event}"
        assert streams[i] == {
            "ordinal": i + 1,
            "namespace": namespace,
            "component_seed_hex": _seed(namespace),
            "measurement_tick": tick - 1,
        }
        assert actual.components[i] == (SEED, namespace)
        fields = {"tick": tick, "subject_id": SUBJECT, "signal": 0.9}
        assert readings[i] == {
            "ordinal": i + 1,
            "fields": fields,
            "observation_sha256": canonical_sha256(fields),
        }
        assert fields == actual.roles[2 * i][1] == actual.roles[2 * i + 1][1]
    m = common["measurement"]
    assert m["metric_input_sha256"] == canonical_sha256(
        json.loads((Path(a["run_dir"]) / "canonical_config.json").read_bytes())["metric_definition"]
    )
    if metric == METRIC:
        assert canonical_sha256(m["dictionary"]) == left["expected"]["metric_dictionary_sha256"]
        assert m["dictionary"]["status"] == "draft_not_frozen"
    else:
        assert m["dictionary"] is None
    full["paired_coordination"]["pairs"][0].pop("input_parity")
    full.pop("report_sha256")
    assert full == {k: v for k, v in legacy.items() if k != "report_sha256"}
    with _withheld(ws, receipt_path_for(ws.root, a["invocation_id"])):
        missing = command(*read, FLAG)
        assert missing["completion_fraction"]["denominator"] == 2
        assert missing["attempts"][0]["status"] == "INVALID"
        assert _parity(missing) == partial
    assert _inventory(Path(a["run_dir"])) == before
    assert command(*read) == legacy


@pytest.mark.negative
def test_disagreeing_reconstructed_inputs_withhold_every_paired_difference(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = _document(ws, 3)
    pin = _pin(ws, doc)
    for slot in doc["attempts"]:
        command(*_launch(ws, pin, slot))
    read = ["metrics", *pin, FLAG, "--fairness-modes", "--paired-resources"]
    live = command(*read)
    assert _parity(live)["eligible"]
    calls = 0

    def wrong(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        inputs = controlled_inputs(*args, **kwargs)
        if calls == 2:
            fields = json.loads(inputs.common)
            fields["visible_readings"][-1]["fields"]["signal"] = 0.89
            return replace(inputs, common=canonical_json_bytes(fields))
        return inputs

    with patch("pacd_sim.reproducibility.verify.controlled_inputs", wrong):
        report = command(*read)
    assert calls == 2
    parity = _parity(report)
    assert not parity["eligible"] and not parity["agreement"]["visible_readings"]
    pairs = report["paired_coordination"]
    assert pairs["matched_fraction"]["value"] == 0
    assert report["fairness_modes"]["eligible_controlled_pairs"] == 0
    assert all(x is None for x in pairs["pairs"][0]["independent_minus_coordinated"].values())
    assert all(m["denominator"] == 0 for m in pairs["mean_independent_minus_coordinated"].values())
    assert command(*read) == live
