"""Evaluator-selected per-event provenance and strict replay across both raw peers."""

import hashlib
import json
from datetime import datetime
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from pydantic import ValidationError
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.audit.writer import EVENT_SCHEMA, PROVENANCE_EVENT_SCHEMA
from pacd_sim.configuration import MetricConfig
from pacd_sim.constants import (
    DEFAULT_BASELINE_FILE,
    DEFAULT_METRIC_FILE,
    DEFAULT_SCENARIO_FILE,
    LIMITATIONS_IDENTITY_FILE,
    LIMITATIONS_MISSION_FILE,
    PROVENANCE_METRIC_FILE,
)
from pacd_sim.harness import run as harness
from pacd_sim.metrics.summarize import summary_from_raw_table
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import semantic_events_hash

from .test_approval_burden import Command
from .test_comparison_plan import example


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("scenario", "defender", "fixture"),
    [
        (DEFAULT_SCENARIO_FILE, DEFAULT_BASELINE_FILE, None),
        (LIMITATIONS_IDENTITY_FILE, DEFAULT_BASELINE_FILE, "scripted_identity"),
        (LIMITATIONS_MISSION_FILE, "static_review.yaml", "guarded_dependency"),
    ],
)
def test_diagnostic_reconstructs_every_event(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    defender: str,
    fixture: str | None,
) -> None:
    configs = isolated_workspace.config_root
    launch = [
        "diagnostic",
        "--scenario",
        str(configs / "scenarios" / scenario),
        "--baseline",
        str(configs / "defenders" / defender),
        "--metrics",
        str(configs / "metrics" / PROVENANCE_METRIC_FILE),
    ]
    result = command(*launch)
    run = Path(result["run_dir"])
    verified = command("verify", str(run))
    assert verified["valid"]
    if fixture is None:
        assert "limitations" not in verified
    else:
        assert verified["limitations"]["fixture"] == fixture
        assert verified["limitations"]["config_hash"] == result["config_hash"]
    manifest = json.loads((run / "manifest.json").read_bytes())
    interval = [datetime.fromisoformat(manifest[key]) for key in ("started_at", "ended_at")]
    exact = hashlib.sha256((run / "canonical_config.json").read_bytes()).hexdigest()
    table = pq.read_table(run / "raw/events.parquet")
    assert table.schema.equals(PROVENANCE_EVENT_SCHEMA, check_metadata=True)
    rows = table.to_pylist()
    assert len(rows) > 1
    assert (run / "raw/events.jsonl").read_bytes().splitlines() == [
        canonical_json_bytes(row) for row in rows
    ]
    for row in rows:
        assert row["configuration_hash"] == row["config_hash"] == exact
        assert row["raw_event_format"] == "provenance_v1"
        assert interval[0] <= datetime.fromisoformat(row["created_at"]) <= interval[1]
    assert [summary_from_raw_table(table)] == pq.read_table(
        run / "derived/episode_summary.parquet"
    ).to_pylist()
    repeat = command(*launch)
    assert (
        repeat["raw_semantic_hash"] == manifest["raw_semantic_hash"] == semantic_events_hash(rows)
    )
    assert repeat["summary_semantic_hash"] == manifest["summary_semantic_hash"]


@pytest.mark.negative
@pytest.mark.parametrize(
    ("change", "error"),
    [
        ("configuration_hash", "configuration_hash"),
        ("created_at", "outside the manifest interval"),
        ("noncanonical", "invalid created_at"),
        ("oversized", "bounded UTF-8"),
        ("raw_event_format", "raw_event_format"),
        ("downgrade", "schema"),
        ("upgrade", "schema"),
        ("within_interval", "receipt"),
    ],
)
def test_refreshed_peers_cannot_substitute_provenance(
    isolated_workspace: IsolatedWorkspace, command: Command, change: str, error: str
) -> None:
    metric_file = DEFAULT_METRIC_FILE if change == "upgrade" else PROVENANCE_METRIC_FILE
    result = command(
        "diagnostic", "--metrics", str(isolated_workspace.config_root / "metrics" / metric_file)
    )
    run = Path(result["run_dir"])
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    schema = PROVENANCE_EVENT_SCHEMA
    honest_time = json.loads((run / "manifest.json").read_bytes())["started_at"]
    started = datetime.fromisoformat(honest_time).isoformat(timespec="microseconds")
    if change == "downgrade":
        schema = EVENT_SCHEMA
        rows = [{name: row[name] for name in schema.names} for row in rows]
    elif change == "upgrade":
        for row in rows:
            row.update(
                raw_event_format="provenance_v1",
                created_at=started,
                configuration_hash=row["config_hash"],
            )
    elif change == "noncanonical":
        rows[-1]["created_at"] = started.replace("T", " ")
    elif change == "oversized":
        rows[-1]["created_at"] = "0" * 33
    elif change == "within_interval":
        assert rows[-1]["created_at"] != started
        rows[-1]["created_at"] = started
        assert semantic_events_hash(rows) == result["raw_semantic_hash"]
    else:
        rows[-1][change] = {
            "configuration_hash": "9" * 64,
            "created_at": "2000-01-01T00:00:00.000000+00:00",
            "raw_event_format": "provenance_v2",
        }[change]
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=schema)
    verified = command("verify", str(run), code=1)
    assert not verified["valid"]
    assert verified["semantic_content_valid"] == (change == "within_interval")
    assert any(error.casefold() in message.casefold() for message in verified["errors"])


@pytest.mark.scenario
def test_registered_format_binds_before_allocation(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    digest = harness.validate_diagnostic_configuration_files(
        ws.repo_root, metric_file=PROVENANCE_METRIC_FILE
    )["config_hash"]
    for attempt in doc["attempts"]:
        attempt["expected"]["config_sha256"] = digest
    path = ws.root / "plan.json"
    path.write_bytes(canonical_json_bytes(doc))
    plan = ["--plan", str(path), "--plan-sha256", canonical_sha256(doc)]
    launch = ["diagnostic", *plan, "--invocation-id", doc["attempts"][0]["invocation_id"]]
    command(*launch, code=2)
    assert not (ws.root / "var/invocations").exists()
    command(*launch, "--metrics", str(ws.config_root / "metrics" / PROVENANCE_METRIC_FILE))
    report = command("metrics", *plan)
    assert [row["status"] for row in report["attempts"]] == ["COMPLETED"] + ["INCOMPLETE"] * 4
    assert report["completion_fraction"]["value"] == 0.2
    assert all(row["metrics"] is None for row in report["attempts"][1:])


def test_metric_opt_in_requires_its_governed_source(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    directory = ws.config_root / "metrics"
    source = directory / PROVENANCE_METRIC_FILE
    legacy = harness.load_yaml_config(directory / DEFAULT_METRIC_FILE)
    assert MetricConfig.model_validate(legacy).model_dump(mode="json") == legacy
    for value in (None, False, "unknown"):
        with pytest.raises(ValidationError):
            MetricConfig.model_validate(legacy | {"raw_event_format": value})
    misplaced = ws.config_root / "scenarios" / source.name
    misplaced.write_bytes(source.read_bytes())
    command("diagnostic", "--metrics", str(misplaced), code=2)
    source.write_bytes(canonical_json_bytes(legacy))
    command("diagnostic", "--metrics", str(source), code=2)
    assert not (ws.root / "var/invocations").exists()
