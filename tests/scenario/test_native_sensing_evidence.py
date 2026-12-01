"""Native CAL-005/006 fields require the eligible event stream and retain real denominators."""

import csv
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import SENSING_EVIDENCE_FILE
from pacd_sim.metrics.summarize import SENSING_EVIDENCE_SUMMARY_SCHEMA, summarize_raw_events
from pacd_sim.reproducibility.canonical import (
    canonical_json,
    canonical_json_bytes,
    canonical_sha256,
)

from .test_approval_burden import Command


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    ("scenario", "baseline", "ratio"),
    [
        ("sensor_fabric", "static_review", "2/3"),
        ("sensor_outage", "static_review", None),
        ("sensing_nominal", "sensing_contextual", "1"),
        ("sensing_nominal", "sensing_scheduled", "0"),
        ("sensing_delayed", "sensing_contextual", None),
    ],
)
def test_native_sources_and_stage_populations(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    baseline: str,
    ratio: str | None,
) -> None:
    ws = isolated_workspace
    args = [
        "diagnostic",
        "--scenario",
        str(ws.config_root / f"scenarios/diagnostic_{scenario}.yaml"),
        "--baseline",
        str(ws.config_root / f"defenders/{baseline}.yaml"),
    ]
    ordinary = Path(command(*args)["run_dir"])
    invoked = command(*args, "--metrics", str(ws.config_root / "metrics" / SENSING_EVIDENCE_FILE))
    run = Path(invoked["run_dir"])
    episode = command("metrics", str(run))
    assert "sensing_evidence" not in command("metrics", str(ordinary))["metrics"]
    measure = episode["metrics"]["sensing_evidence"]
    table = pq.read_table(run / "derived/episode_summary.parquet")
    assert table.schema.equals(SENSING_EVIDENCE_SUMMARY_SCHEMA, check_metadata=True)
    with (run / "derived/episode_summary.csv").open(encoding="utf8", newline="") as f:
        assert (
            next(csv.DictReader(f))["sensing_evidence_json"]
            == table.to_pylist()[0]["sensing_evidence_json"]
            == canonical_json(measure)
        )
    restored = ws.root / "standalone-sensing"
    raw = pq.read_table(run / "raw/events.parquet")
    summarize_raw_events(run / "raw/events.parquet", restored, workspace_root=ws.root)
    for name in ("episode_summary.csv", "episode_summary.parquet"):
        assert (restored / name).read_bytes() == (run / "derived" / name).read_bytes()
    if baseline == "static_review":
        view = command("verify", str(ordinary), "--show-source-conflict")["source_conflict"]
        conflict = measure["conflict"]
        assert measure["freshness"] is None and conflict["contrary_events"]["exact"] == ratio
        assert conflict["contrary_pairs"]["exact"] == ("1/3" if ratio else None)
        assert conflict["source_events"] == view["source_event_count"] == 3
        assert conflict["lost"] == view["opportunity_counts"]["lost"]
        assert conflict["normalized_references"] == view["linked_normalized_references"]
    else:
        view = command("metrics", str(ordinary), "--sensing-freshness")["metrics"][
            "guarded_review"
        ]["sensing_freshness"]
        freshness = measure["freshness"]
        assert measure["conflict"] is None and freshness["execution"]["stale"]["exact"] == ratio
        for stage in ("candidate", "execution"):
            assert freshness[stage]["total"] == view[stage]["total_count"]
            assert freshness[stage]["stale"]["numerator"] == view[stage]["stale_count"]
            assert (
                freshness[stage]["stale"]["denominator"]
                == view[stage]["stale_fraction"]["denominator"]
            )
        assert freshness["max_age_ticks"] == 3
    slots = {
        "format": "pacd-attempt-register-v1",
        "attempts": [
            {"attempt_id": "observed", "invocation_id": invoked["invocation_id"], "seed": 424242},
            {"attempt_id": "never-launched", "invocation_id": "1" * 32, "seed": 424242},
        ],
    }
    register = ws.root / "sensing-register.json"
    register.write_bytes(canonical_json_bytes(slots))
    registered = command(
        "metrics", "--register", str(register), "--register-sha256", canonical_sha256(slots)
    )
    ok, absent = registered["attempts"]
    assert ok["metrics_sha256"] == episode["metrics_sha256"] and ok["metrics"] == episode["metrics"]
    assert absent["status"] == "INCOMPLETE" and absent["metrics"] is None

    rows = raw.to_pylist()
    # Keep the true terminal marker and change an evaluator-relevant raw fact.
    target = next((r for r in rows if r["event_type"] == "sensor_opportunity"), None)
    if target:
        target["outcome"] = "lost" if target["outcome"] != "lost" else "delivered"
    else:
        target = next(r for r in rows if r["event_type"] == "observation")
        payload = json.loads(target["payload_json"])
        target["payload_json"] = canonical_json(payload | {"signal": 1 - payload["signal"]})
    substituted = ws.root / "changed-raw.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=raw.schema), substituted)
    dest = ws.root / "withheld"
    with pytest.raises(ValueError):
        summarize_raw_events(substituted, dest, workspace_root=ws.root)
    assert not dest.exists()


@pytest.mark.negative
def test_unattributed_action_condition_refused_before_allocation(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    before = list(ws.output_root.iterdir()) if ws.output_root.exists() else []
    failure = command(
        "diagnostic", "--metrics", str(ws.config_root / "metrics" / SENSING_EVIDENCE_FILE), code=2
    )
    assert "passive or selection" in str(failure)
    assert (list(ws.output_root.iterdir()) if ws.output_root.exists() else []) == before
