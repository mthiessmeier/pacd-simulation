"""Observe isolated source faults through the governed run and replay commands."""

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.constants import SENSING_EVIDENCE_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes

from .test_approval_burden import Command


def _options(ws: IsolatedWorkspace, name: str) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / f"diagnostic_sensor_{name}.yaml"),
        "--baseline",
        str(ws.config_root / "defenders/static_review.yaml"),
        "--metrics",
        str(ws.config_root / "metrics" / SENSING_EVIDENCE_FILE),
        "--seed",
        "424242",
    ]


def _record(command: Command, run: str) -> tuple[list[dict[str, Any]], list[float]]:
    check = command("verify", run, "--show-sensor-coverage")
    assert check["status"] == "VERIFIED" and check["execution_identity_assured"]
    assert check["sensor_coverage"]["declared_opportunities"] == 18
    visible = [
        d["observation"] for d in command("defender-trace", run)["defender_trace"]["decisions"]
    ]
    assert all(set(r) == {"tick", "subject_id", "signal"} for r in visible)
    rows = [json.loads(line) for line in (Path(run) / "raw/events.jsonl").read_bytes().splitlines()]
    evidence = [json.loads(r["payload_json"]) for r in rows if r["event_type"] == "evidence"]
    assert len(visible) == len(evidence) == 14
    assert all(r["classification"] == "unlabelled_sensor_measurement" for r in evidence)
    assert all(r["outcome"] != "executed" for r in rows)
    identities = [i for i, r in enumerate(evidence) if "sensor-identity-" in r["evidence_id"]]
    assert len(identities) == 3
    assert all(e["integrity"] == 1.0 for i, e in enumerate(evidence) if i not in identities)
    return visible, [evidence[i]["integrity"] for i in identities]


@pytest.mark.scenario
def test_independent_faults_and_seeded_noise_do_not_reveal_hidden_labels(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    reports = {}
    for name in ("clear", "inverted", "untrusted", "noisy"):
        location = command(*_options(ws, name))["run_dir"]
        reports[name] = _record(command, location)
    reference, flags = reports["clear"]
    assert flags == [1.0] * 3
    assert reports["untrusted"] == (reference, [0.0] * 3)
    assert reports["inverted"] == (
        [row | {"signal": 1.0 - 0.85} if row["signal"] == 0.85 else row for row in reference],
        flags,
    )
    noisy, metadata = reports["noisy"]
    assert noisy != reference and metadata == flags
    assert noisy == [
        clear | {"signal": item["signal"]} for clear, item in zip(reference, noisy, strict=True)
    ]
    repeat = command(*_options(ws, "noisy"))["run_dir"]
    assert _record(command, repeat) == reports["noisy"]


@pytest.mark.negative
@pytest.mark.parametrize(
    ("profile", "kind", "field", "replacement"),
    [("inverted", "observation", "signal", 0.85), ("untrusted", "evidence", "integrity", 1.0)],
)
def test_rehashed_removal_of_the_impairment_is_rejected(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    profile: str,
    kind: str,
    field: str,
    replacement: float,
) -> None:
    run = Path(command(*_options(isolated_workspace, profile))["run_dir"])
    original = pq.read_table(run / "raw/events.parquet")
    rows = original.to_pylist()
    row = next(
        r for r in rows if r["event_type"] == kind and "sensor-identity" in r["payload_json"]
    )
    payload = json.loads(row["payload_json"])
    assert payload[field] != replacement
    row["payload_json"] = canonical_json_bytes(payload | {field: replacement}).decode()
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=original.schema)
    failed = command("verify", str(run), "--show-sensor-coverage", code=1)
    assert failed["status"] == "INVALID" and not failed["semantic_content_valid"]
    assert "sensor_coverage" not in failed
    assert "evidence_support" not in command("evidence-trace", str(run), "--show-support", code=1)


@pytest.mark.negative
def test_misplaced_fault_is_refused_before_allocation(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    options = _options(ws, "clear")
    config = Path(options[2])
    source = config.read_text(encoding="utf-8")
    changed = source.replace(
        "signal_mean: 0.15}", "signal_mean: 0.15, diagnostic_fault: invert_signal_v1}"
    )
    assert changed != source
    config.write_text(changed, encoding="utf-8")
    refused = command(*options, code=2)
    assert refused["status"] == "INVALID" and "declared impairment" in refused["reason"]
    assert not list(ws.output_root.iterdir())
    assert not (ws.root / "var/invocations").exists()
