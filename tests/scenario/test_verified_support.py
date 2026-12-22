"""Compare support seen at delivery with the evaluator's separate end-of-window census."""

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace, file_sha256
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim import cli
from pacd_sim.constants import SENSING_EVIDENCE_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command


def _run(ws: IsolatedWorkspace, command: Command, name: str, seed: int = 424242) -> str:
    cfg = ws.config_root
    options = []
    if name.startswith("sensor_"):
        options = ["--metrics", str(cfg / "metrics" / SENSING_EVIDENCE_FILE)]
    return str(
        command(
            "diagnostic",
            "--scenario",
            str(cfg / f"scenarios/diagnostic_{name}.yaml"),
            "--baseline",
            str(cfg / "defenders/static_review.yaml"),
            "--seed",
            str(seed),
            *options,
        )["run_dir"]
    )


@pytest.mark.scenario
def test_delayed_opposition_remains_in_census_but_expires_for_fresh_support(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    for name in ("sensor_fabric", "sensor_delayed", "sensor_outage"):
        run = _run(ws, command, name)
        files = {path: file_sha256(path) for path in Path(run).rglob("*") if path.is_file()}
        default = command("evidence-trace", run)
        assert "evidence_support" not in default
        report = command("evidence-trace", run, "--show-support")
        assert report == command("evidence-trace", run, "--show-support")
        assert report["status"] == "VERIFIED" and report["execution_identity_assured"]
        support = report.pop("evidence_support")
        assert canonical_json_bytes(report) == canonical_json_bytes(default)
        assert default == command("evidence-trace", run)
        assert files == {path: file_sha256(path) for path in Path(run).rglob("*") if path.is_file()}
        assert support["version"] == "evidence_support_v1"
        assert support["trace_sha256"] == default["evidence_trace"]["trace_sha256"]
        assert support.pop("support_sha256") == canonical_sha256(support)
        assert support["source_independence"] == "unassessed"
        assert support["max_age_ticks"] == 3
        assert (support["low_inclusive"], support["high_inclusive"]) == (0.25, 0.75)
        steps = support["steps"]
        census = command("verify", run, "--show-source-conflict")["source_conflict"]
        if name == "sensor_outage":
            assert not steps
            assert census["opportunity_counts"]["lost"] == 12
            continue
        assert census["contrary_pair_fraction"]["numerator"] == 3
        assert census["contrary_event_fraction"]["numerator"] == 2
        assert [row["observation_key"] for row in steps] == list(range(1, len(steps) + 1))
        conflicts = [
            (row["as_of_tick"], row["subject_id"], row["contrary_source_pairs"])
            for row in steps
            if row["comparison"] == "contrary"
        ]
        if name == "sensor_delayed":
            assert len(steps) == 7 and not conflicts
            for row in steps[3:5]:
                assert row["disposition"] == "stale"
                assert not row["sources"] and row["signal_range"] is None
            continue
        assert len(steps) == 9
        assert conflicts == [
            (4, "identity-a", [[1, 3]]),
            (5, "identity-b", [[1, 3], [2, 3]]),
        ]
        assert steps[3]["signal_range"] == [0.15, 0.85]
        assert steps[4]["signal_range"] == [0.15, 0.9]
        assert steps[5]["expired_observation_keys"] == [1, 4]
        assert steps[8]["disposition"] == "stale"
        assert steps[8]["signal_range"] == [0.6, 0.85]
        assert [(s["source_key"], s["observation_keys"]) for s in steps[8]["sources"]] == [
            (1, [7]),
            (4, [6]),
            (5, [8]),
        ]


@pytest.mark.reproducibility
def test_equal_visible_worlds_reset_and_independent_development_seed(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    benign, adverse = (
        command("evidence-trace", _run(ws, command, name), "--show-support")
        for name in ("guarded_benign", "guarded_adverse")
    )
    assert benign["raw_semantic_hash"] != adverse["raw_semantic_hash"]
    assert benign["evidence_trace"] == adverse["evidence_trace"]
    assert benign["evidence_support"] == adverse["evidence_support"]
    tie = benign["evidence_support"]["steps"][1]
    assert tie["disposition"] == "tied_measurement"
    assert tie["sources"][0]["observation_keys"] == [1, 2] and "eligible_pairs" not in tie
    first, other, repeat = (
        command("evidence-trace", _run(ws, command, "sensor_fabric", seed), "--show-support")[
            "evidence_support"
        ]
        for seed in (424242, 424243, 424242)
    )
    assert first == repeat and first["support_sha256"] != other["support_sha256"]
    assert [len(item["steps"]) for item in (first, other)] == [9, 11]


@pytest.mark.negative
def test_missing_receipt_and_rehashed_signal_withhold_both_views(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    def deny_projection(*_: object) -> None:
        pytest.fail("attempted support projection before verification")

    run = Path(_run(isolated_workspace, command, "sensor_fabric"))
    receipt = Path(command("verify", str(run))["receipt_path"])
    monkeypatch.setattr(cli, "evidence_trace_with_support", deny_projection)

    def withheld(semantic_valid: bool) -> None:
        result = command("evidence-trace", str(run), "--show-support", code=1)
        assert result["status"] == "INVALID"
        assert result["semantic_content_valid"] is semantic_valid
        assert "evidence_support" not in result and "evidence_trace" not in result

    held = receipt.rename(receipt.with_suffix(".held"))
    try:
        withheld(True)
    finally:
        held.rename(receipt)
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    row = next(r for r in rows if r["event_type"] == "observation")
    row["payload_json"] = canonical_json_bytes(
        json.loads(row["payload_json"]) | {"signal": 0.01}
    ).decode()
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)
    withheld(False)
