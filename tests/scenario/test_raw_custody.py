"""Physical event custody across repeated episodes, timed wires and calibration."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import (
    _refresh_integrity_closure,
    _rewrite_raw_events_with_refreshed_closure,
)

from pacd_sim.audit.writer import EVENT_SCHEMA, AttributedAuditEvent
from pacd_sim.constants import (
    ATTRIBUTED_METRIC_FILE,
    CALIBRATION_METRIC_FILE,
    DEFAULT_METRIC_FILE,
    PROVENANCE_METRIC_FILE,
)
from pacd_sim.metrics.summarize import summarize_raw_events, summary_from_raw_table
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import semantic_events_hash

from .test_approval_burden import Command


def _run(ws: IsolatedWorkspace, command: Command, metric: str) -> Path:
    cfg = ws.config_root
    extra = []
    if metric == CALIBRATION_METRIC_FILE:
        extra = ["--scenario", str(cfg / "scenarios/diagnostic_repeated_readings.yaml")]
    return Path(
        command(
            "diagnostic",
            "--metrics",
            str(cfg / "metrics" / metric),
            "--seed",
            "424242",
            *extra,
        )["run_dir"]
    )


def _regenerate(ws: IsolatedWorkspace, run: Path) -> None:
    dest = ws.root / "rebuilt" / run.name
    dest.parent.mkdir(exist_ok=True)
    summarize_raw_events(run / "raw/events.parquet", dest, workspace_root=ws.root)
    for name in ("episode_summary.csv", "episode_summary.parquet"):
        assert (dest / name).read_bytes() == (run / "derived" / name).read_bytes()


@pytest.mark.reproducibility
def test_legacy_repeats_retain_the_original_wire_and_semantics(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    runs = [_run(ws, command, DEFAULT_METRIC_FILE) for _ in range(2)]
    hashes = []
    for run in runs:
        report = command("verify", str(run))
        assert report["valid"] and report["execution_identity_assured"]
        hashes.append((report["raw_semantic_hash"], report["summary_semantic_hash"]))
        raw = pq.read_table(run / "raw/events.parquet")
        assert raw.schema.equals(EVENT_SCHEMA, check_metadata=True)
        assert not {"created_at", "source_module", "configuration_hash"}.intersection(
            raw.schema.names
        )
        assert (run / "raw/events.jsonl").read_bytes().splitlines() == [
            canonical_json_bytes(row) for row in raw.to_pylist()
        ]
        _regenerate(ws, run)
    assert runs[0] != runs[1] and hashes[0] == hashes[1]


@pytest.mark.negative
@pytest.mark.parametrize(
    "metric", [DEFAULT_METRIC_FILE, PROVENANCE_METRIC_FILE, ATTRIBUTED_METRIC_FILE]
)
@pytest.mark.parametrize("fault", ["splice", "repeat_sequence", "prefix_repeat"])
def test_same_configuration_cannot_join_cross_run_or_repeated_positions(
    isolated_workspace: IsolatedWorkspace, command: Command, metric: str, fault: str
) -> None:
    ws = isolated_workspace
    run = _run(ws, command, metric)
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    if fault == "splice":
        peer = _run(ws, command, metric)
        other = pq.read_table(peer / "raw/events.parquet").to_pylist()
        assert rows[1]["config_hash"] == other[1]["config_hash"]
        assert rows[1]["run_id"] != other[1]["run_id"]
        rows[1] = other[1]
        assert semantic_events_hash(rows) == semantic_events_hash(run / "raw/events.parquet")
        reason = "mix run"
    else:
        if fault == "prefix_repeat":
            assert rows[-1]["event_type"] == "manifest"
            rows = rows[:-1]
            prefix = summary_from_raw_table(table.slice(0, len(rows)))
            assert prefix["completion_status"] == "INCOMPLETE"
            reason = "prefix sequence"
        else:
            reason = "noncontiguous raw event chain"
        rows[1]["sequence"] = rows[0]["sequence"]
    substituted = ws.root / "mixed.parquet"
    destination = ws.root / "invalid-summary"
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), substituted)
    with pytest.raises(ValueError, match=reason):
        summarize_raw_events(substituted, destination, workspace_root=ws.root)
    assert not destination.exists()


@pytest.mark.negative
@pytest.mark.parametrize(
    ("scenario", "baseline", "producer"),
    [
        ("sensor_delayed", "static_review", "defenders.baselines.static"),
        ("guarded_adverse", "review_independent", "harness.matched_review"),
        ("sensing_nominal", "sensing_disabled", "polymorphism.sensing"),
        ("sensing_nominal", "sensing_adaptive", "polymorphism.sensing"),
        ("sensing_nominal", "sensing_scheduled", "polymorphism.selection"),
    ],
)
def test_baseline_decision_cannot_claim_a_different_producer_in_raw_regeneration(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    baseline: str,
    producer: str,
) -> None:
    ws = isolated_workspace
    run = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / f"scenarios/diagnostic_{scenario}.yaml"),
            "--baseline",
            str(ws.config_root / f"defenders/{baseline}.yaml"),
            "--metrics",
            str(ws.config_root / "metrics" / ATTRIBUTED_METRIC_FILE),
        )["run_dir"]
    )
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    target = next(r for r in rows if r["event_type"] == "baseline_decision")
    assert target["source_module"] == producer
    _regenerate(ws, run)
    for wrong in (
        "polymorphism.selection",
        "polymorphism.sensing",
        "harness.matched_review",
        "defenders.baselines.static",
    ):
        if wrong == producer:
            continue
        target["source_module"] = wrong
        assert AttributedAuditEvent.model_validate(target).source_module == wrong
        with pytest.raises(ValueError, match="source_module"):
            summary_from_raw_table(pa.Table.from_pylist(rows, schema=table.schema))
    target["source_module"] = producer
    payload = json.loads(target["payload_json"])
    del payload["policy"]
    target["payload_json"] = canonical_json_bytes(payload).decode()
    with pytest.raises(ValueError, match="source_module"):
        summary_from_raw_table(pa.Table.from_pylist(rows, schema=table.schema))


@pytest.mark.negative
@pytest.mark.parametrize(
    ("outcome", "wrong"),
    [("verified", "harness.run"), ("not_executed", "execution.verification")],
)
def test_verification_emitter_must_match_the_recorded_outcome(
    isolated_workspace: IsolatedWorkspace, command: Command, outcome: str, wrong: str
) -> None:
    ws = isolated_workspace
    run = _run(ws, command, ATTRIBUTED_METRIC_FILE)
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    row = next(r for r in rows if r["event_type"] == "verification" and r["outcome"] == outcome)
    assert row["source_module"] != wrong
    row["source_module"] = wrong
    # Both are allowed on verification events. The occurrence determines which applies.
    assert AttributedAuditEvent.model_validate(row).source_module == wrong
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)
    invalid = command("verify", str(run), code=1)
    assert not invalid["semantic_content_valid"]
    assert any("source_module" in error for error in invalid["errors"])
    dest = ws.root / "invalid-emitter"
    with pytest.raises(ValueError, match="source_module"):
        summarize_raw_events(run / "raw/events.parquet", dest, workspace_root=ws.root)
    assert not dest.exists()


@pytest.mark.negative
def test_a_failed_execution_check_cannot_claim_the_withholding_producer(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    run = _run(isolated_workspace, command, ATTRIBUTED_METRIC_FILE)
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    row = next(r for r in rows if r["event_type"] == "verification" and r["outcome"] == "verified")
    payload = json.loads(row["payload_json"])
    payload["expected_effect_observed"] = False
    row.update(
        outcome="verification_failed",
        disposition="FAILED",
        payload_json=canonical_json_bytes(payload).decode(),
    )
    # This synthetic standalone observation cannot confer a completion receipt.
    failed = summary_from_raw_table(pa.Table.from_pylist(rows, schema=table.schema))
    assert failed["verified_execution_count"] == 0
    row["source_module"] = "harness.run"
    with pytest.raises(ValueError, match="source_module"):
        summary_from_raw_table(pa.Table.from_pylist(rows, schema=table.schema))
    row["outcome"] = "unknown"
    with pytest.raises(ValueError, match="source_module"):
        summary_from_raw_table(pa.Table.from_pylist(rows, schema=table.schema))


@pytest.mark.reproducibility
def test_in_window_forecast_time_changes_physical_peers_only(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    run = _run(ws, command, CALIBRATION_METRIC_FILE)
    report = command("verify", str(run))
    manifest = json.loads((run / "manifest.json").read_bytes())
    canonical = (run / "canonical_config.json").read_bytes()
    assert (
        canonical
        == json.dumps(
            json.loads(canonical), sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    )
    expected_hash = hashlib.sha256(canonical).hexdigest()
    started, ended = (datetime.fromisoformat(manifest[k]) for k in ("started_at", "ended_at"))
    jsonl, parquet = run / "raw/events.jsonl", run / "raw/events.parquet"
    before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (jsonl, parquet)]
    table = pq.read_table(parquet)
    rows = table.to_pylist()
    assert jsonl.read_bytes().splitlines() == [canonical_json_bytes(r) for r in rows]
    for row in rows:
        assert row["configuration_hash"] == row["config_hash"] == expected_hash
        clock = datetime.fromisoformat(row["created_at"])
        assert started <= clock <= ended
        assert clock.astimezone(UTC).isoformat(timespec="microseconds") == row["created_at"]
    issued = next(row for row in rows if row["event_type"] == "hypothesis")
    changed = started.isoformat(timespec="microseconds")
    if changed == issued["created_at"]:
        changed = ended.isoformat(timespec="microseconds")
    assert changed != issued["created_at"]
    issued["created_at"] = changed
    jsonl.write_bytes(b"".join(canonical_json_bytes(r) + b"\n" for r in rows))
    _refresh_integrity_closure(run, ("raw/events.jsonl",))
    assert (
        semantic_events_hash(jsonl) == semantic_events_hash(parquet) == report["raw_semantic_hash"]
    )
    mismatch = command("verify", str(run), code=1)
    assert not mismatch["semantic_content_valid"]
    assert any("not exactly identical" in error for error in mismatch["errors"])

    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)
    for path, original in zip((jsonl, parquet), before, strict=True):
        assert hashlib.sha256(path.read_bytes()).hexdigest() != original
        assert semantic_events_hash(path) == report["raw_semantic_hash"]
    _regenerate(ws, run)
    changed_report = command("verify", str(run), code=1)
    assert (
        changed_report["semantic_content_valid"]
        and not changed_report["execution_identity_assured"]
    )
    assert any("receipt" in error.lower() for error in changed_report["errors"])
    assert "metrics" not in command("metrics", str(run), code=1)
