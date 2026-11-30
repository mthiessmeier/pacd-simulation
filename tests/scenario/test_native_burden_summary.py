"""Both raw-only peers preserve simulated waits and modeled or absent burden instruments."""

import csv
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import BURDEN_METRIC_FILE
from pacd_sim.metrics.operational_burden import NativeBurden
from pacd_sim.metrics.summarize import (
    BURDEN_SUMMARY_SCHEMA,
    summarize_raw_events,
    summary_from_raw_table,
)
from pacd_sim.reproducibility.canonical import canonical_json
from pacd_sim.reproducibility.manifest import semantic_summary_hash

from .test_approval_burden import Command


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    ("scenario", "condition"),
    [
        ("diagnostic_identity_smoke", "diagnostic_baseline"),
        ("diagnostic_review_contention", "static_review"),
        ("diagnostic_review_override_veto", "static_review"),
        ("diagnostic_guarded_benign", "review_coordinated"),
    ],
)
def test_native_operational_burden_matches_original_observations(
    isolated_workspace: IsolatedWorkspace, command: Command, scenario: str, condition: str
) -> None:
    ws = isolated_workspace
    root = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / (scenario + ".yaml")),
            "--baseline",
            str(ws.config_root / "defenders" / (condition + ".yaml")),
            "--metrics",
            str(ws.config_root / "metrics" / BURDEN_METRIC_FILE),
        )["run_dir"]
    )
    assert command("verify", str(root))["valid"]
    projected = command("metrics", str(root), "--operational-burden")["metrics"][
        "operational_burden"
    ]
    summary = pq.read_table(root / "derived/episode_summary.parquet")
    assert summary.schema.equals(BURDEN_SUMMARY_SCHEMA, check_metadata=True)
    (row,) = summary.to_pylist()
    native = NativeBurden.model_validate_json(row["operational_burden_json"])
    raw = pq.read_table(root / "raw/events.parquet")
    lines = [json.loads(line) for line in (root / "raw/events.jsonl").read_bytes().splitlines()]
    assert (
        row
        == summary_from_raw_table(raw)
        == summary_from_raw_table(pa.Table.from_pylist(lines, schema=raw.schema))
    )
    assert (
        semantic_summary_hash(root / "derived/episode_summary.csv") == row["summary_semantic_hash"]
    )
    with (root / "derived/episode_summary.csv").open(encoding="utf8", newline="") as stream:
        (csv_row,) = csv.DictReader(stream)
    assert csv_row["operational_burden_json"] == canonical_json(native)
    rebuilt = ws.root / "var/tmp/rebuilt-burden"
    summarize_raw_events(root / "raw/events.parquet", rebuilt, workspace_root=ws.root)
    for name in ("episode_summary.csv", "episode_summary.parquet"):
        assert (root / "derived" / name).read_bytes() == (rebuilt / name).read_bytes()
    sources = [
        json.loads(r["payload_json"]) for r in lines if r["event_type"] == "candidate_action"
    ]
    assert native.submitted_candidates == sum(
        p["proposer"] != "diagnostic-safety-probe" for p in sources
    )
    assert native.diagnostic_probes == len(sources) - native.submitted_candidates
    ballots = [
        json.loads(r["payload_json"])["specialist_review"]
        for r in lines
        if r["event_type"] == "baseline_decision"
        and "specialist_review" in json.loads(r["payload_json"])
    ]
    assert native.specialist_offers == (
        sum(len(b["offered_action_ids"]) for b in ballots)
        if condition == "review_coordinated"
        else None
    )
    assert native.peak_resident_bytes is native.episode_cpu_ns is None
    if scenario == "diagnostic_identity_smoke":
        assert (
            native.admitted_requests
            is native.observed_request_ticks
            is native.observed_vetoes
            is None
        )
    else:
        queue = projected["simulated_review"]
        requests = queue["requests"]
        assert native.admitted_requests == len(requests)
        pending = {
            json.loads(r["payload_json"])["request_digest"]: r["tick"]
            for r in lines
            if r["event_type"] == "guarded_review" and r["outcome"] == "pending"
        }
        resolved = {
            json.loads(r["payload_json"])["request_digest"]: r["tick"]
            for r in lines
            if r["event_type"] == "guarded_review"
            and r["outcome"] in ("approved", "denied", "expired")
        }
        assert native.pending_at_horizon == len(pending.keys() - resolved.keys())
        assert native.resolved_wait_count == len(resolved)
        assert native.resolved_wait_ticks == sum(tick - pending[k] for k, tick in resolved.items())
        assert native.observed_request_ticks == sum(
            resolved.get(k, lines[-1]["tick"]) - start for k, start in pending.items()
        )
        assert native.observed_vetoes == queue["override_count"]
        if scenario == "diagnostic_review_override_veto":
            assert native.observed_vetoes == 1
    foreign = json.loads(lines[-1]["payload_json"])
    foreign["evaluator_condition"]["name"] = "unrelated"
    lines[-1]["payload_json"] = canonical_json(foreign)
    with pytest.raises(ValueError, match="original condition identity"):
        summary_from_raw_table(pa.Table.from_pylist(lines, schema=raw.schema))
    with pytest.raises(ValueError, match="reconcile|unmodeled"):
        NativeBurden.model_validate(native.model_dump() | {"resolved_wait_count": 1000})
