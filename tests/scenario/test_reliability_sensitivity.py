"""The public sensitivity read uses one authenticated, observation-only snapshot."""

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.receipts import receipt_path_for

from .test_approval_burden import Command
from .test_mission_allocation import _inventory, _withheld
from .test_verified_support import _run

FLAG = "--show-sensitivity"


def _view(cmd: Command, run: str) -> dict[str, Any]:
    before = _inventory(Path(run))
    args = ["evidence-trace", run]
    supplied = cmd(*args, FLAG)
    assert supplied == cmd(*args, "--show-support", FLAG)
    reply: dict[str, Any] = supplied.pop("reliability_sensitivity")
    assert supplied == cmd(*args, "--show-support")
    assert before == _inventory(Path(run))
    assert reply["support_sha256"] == supplied["evidence_support"]["support_sha256"]
    assert reply.pop("sensitivity_sha256") == canonical_sha256(reply)
    assert reply["source_independence"] == "unassessed"
    assert reply["reliance_range"] == [0, 1]
    rows = pq.read_table(Path(run) / "raw/events.parquet").to_pylist()
    assert rows[-1]["tick"] == reply["horizon_tick"]
    assert [s["integrity"] for s in reply["steps"]] == [
        json.loads(row["payload_json"])["integrity"]
        for row in rows
        if row["event_type"] == "evidence"
    ]
    return reply


@pytest.mark.reproducibility
def test_truth_independent_sensitivity_and_replay(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    views = []
    hashes = []
    for name in ("guarded_benign", "guarded_adverse", "guarded_benign"):
        run = _run(isolated_workspace, command, name)
        v = _view(command, run)
        hashes.append(command("verify", run)["raw_semantic_hash"])
        views.append(v)
        text = canonical_json_bytes(v)
        for banned in (
            b"event_kind",
            b"event_id",
            b"sensor_id",
            b"adversary",
            b"benign_admin",
            b"compromised",
            b"confidence",
            b"classification",
            b"observation_id",
        ):
            assert banned not in text
        assert len(v["steps"]) == 4
        assert all(
            s["sensitivity"]["one_per_source"]["compromise"] == ["1/10", "91/100"]
            for s in v["steps"]
        )
        tie = v["steps"][1]["sensitivity"]["sources"]
        assert len(tie) == 1 and tie[0]["observation_keys"] == [1, 2]
        # Last measurement at tick four is stale at the verified horizon of eight.
        assert v["at_horizon"][0]["sensitivity"]["prior_only"]
    assert hashes[0] != hashes[1] and hashes[0] == hashes[2]
    assert views[0] == views[1] == views[2]


@pytest.mark.reproducibility
def test_fresh_opposition_delayed_signals_and_missing_readings(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    def get(name: str) -> dict[str, Any]:
        return _view(command, _run(isolated_workspace, command, name))

    both = get("sensor_fabric")["steps"][4]
    assert both["comparison"] == "contrary" and both["as_of_tick"] == 5
    bound = both["sensitivity"]
    assert [s["source_key"] for s in bound["sources"]] == [1, 2, 3]
    # The two high readings are .85 and .90. Retaining one gives an upper
    # endpoint .91. Allowing both gives 1-.90*.15*.10. The low is .15.
    assert bound["one_source_total"]["compromise"] == ["23/400", "91/100"]
    assert bound["one_per_source"]["compromise"] == ["23/400", "1973/2000"]
    delayed = get("sensor_delayed")
    assert all(step["sensitivity"]["prior_only"] for step in delayed["steps"][3:5])
    outage = get("sensor_outage")
    assert outage["steps"] == outage["at_horizon"] == []


@pytest.mark.scenario
def test_integrity_cannot_create_reliance_on_an_untrusted_sensor(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    a, b = (
        _view(command, _run(isolated_workspace, command, name))
        for name in ("sensor_clear", "sensor_untrusted")
    )
    assert len(a["steps"]) == len(b["steps"]) == 14
    changed = 0
    for good, marked in zip(a["steps"], b["steps"], strict=True):
        if good["integrity"] != marked["integrity"]:
            changed += 1
            assert good["integrity"] == 1 and marked["integrity"] == 0
            key = marked["observation_key"]
            (source,) = [
                g for g in marked["sensitivity"]["sources"] if key in g["observation_keys"]
            ]
            assert not source["can_increase"] and not source["can_decrease"]
    assert changed == 3 and a["steps"] != b["steps"]


@pytest.mark.negative
def test_unverified_integrity_cannot_release_sensitivity(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    path = Path(_run(ws, command, "sensor_fabric"))
    key = path.name.split("-")[-1]
    args = ["evidence-trace", str(path), FLAG]
    original = command(*args)
    with _withheld(ws, receipt_path_for(ws.root, key)):
        unavailable = command(*args, code=1)
        assert "reliability_sensitivity" not in unavailable
    assert command(*args) == original
    table = pq.read_table(path / "raw/events.parquet")
    rows = table.to_pylist()
    changed = next(r for r in rows if r["event_type"] == "evidence")
    payload = json.loads(changed["payload_json"])
    payload["integrity"] = 0.5
    changed["payload_json"] = canonical_json_bytes(payload).decode()
    _rewrite_raw_events_with_refreshed_closure(path, rows, schema=table.schema)
    assert not command("verify", str(path), code=1)["valid"]
    assert "reliability_sensitivity" not in command(*args, code=1)
