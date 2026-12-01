"""Recompute the two native episode peers and their self-digest from the enrolled raw stream."""

import csv
import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.constants import EPISODE_SUMMARY_FILE
from pacd_sim.metrics.summarize import (
    IDENTIFIED_SUMMARY_SCHEMA,
    summarize_raw_events,
    summary_from_raw,
    write_episode_summary,
)
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import semantic_summary_hash
from pacd_sim.reproducibility.verify import verify_run_with_summary

from .test_approval_burden import Command
from .test_comparison_plan import example


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def test_unversioned_summary_collection_hash_is_format_independent(tmp_path: Path) -> None:
    rows = [{"seed": 1, "event_count": 2}, {"seed": 3, "event_count": 4}]
    csv_file = tmp_path / "legacy.csv"
    csv_file.write_text("seed,event_count\n1,2\n3,4\n", encoding="utf-8")
    parquet = tmp_path / "legacy.parquet"
    pq.write_table(pa.Table.from_pylist(rows), parquet)
    assert (
        semantic_summary_hash(csv_file)
        == semantic_summary_hash(parquet)
        == semantic_summary_hash(rows)
    )


def _run(ws: IsolatedWorkspace, command: Command) -> Path:
    return Path(
        command("diagnostic", "--metrics", str(ws.config_root / "metrics" / EPISODE_SUMMARY_FILE))[
            "run_dir"
        ]
    )


def test_physical_summary_requires_one_authentic_final_marker(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    root = _run(ws, command)
    table = pq.read_table(root / "raw/events.parquet")
    rows = table.to_pylist()
    last = rows[-1]
    payload = json.loads(last["payload_json"])
    assert last["event_type"] == "manifest"
    wrong_status = canonical_json_bytes(payload | {"event_chain_status": "INCOMPLETE"}).decode()
    cases = {
        "wrong-outcome": rows[:-1] + [last | {"outcome": "unknown"}],
        "wrong-status": rows[:-1] + [last | {"payload_json": wrong_status}],
        "early": rows + [rows[-2] | {"sequence": last["sequence"] + 1}],
        "duplicate": rows + [last | {"sequence": last["sequence"] + 1}],
        "gap": rows[:1] + rows[2:],
        "missing-opening": [row | {"sequence": i} for i, row in enumerate(rows[1:], 1)],
        "duplicate-opening": [rows[0], rows[0] | {"sequence": 2}, *rows[2:]],
        "fake-opening": [rows[0] | {"outcome": "later"}, *rows[1:]],
        "backdated-end": [*rows[:-1], last | {"tick": 0}],
        "invalid-start-clock": [rows[0] | {"tick": 0.5}, *rows[1:]],
    }
    for name, changed in cases.items():
        raw = ws.root / (name + ".parquet")
        derived = ws.root / name
        pq.write_table(pa.Table.from_pylist(changed, schema=table.schema), raw)
        with pytest.raises(ValueError, match="terminal"):
            summarize_raw_events(raw, derived, workspace_root=ws.root)
        assert not derived.exists()
    prefix = ws.root / "prefix.parquet"
    pq.write_table(table.slice(0, len(rows) - 1), prefix)
    assert summary_from_raw(prefix)["completion_status"] == "INCOMPLETE"
    assert (
        summary_from_raw(root / "raw/events.parquet")["completion_status"]
        == "EVENT_CHAIN_COMPLETED"
    )


@pytest.mark.reproducibility
def test_malformed_csv_denies_metrics_and_preserves_every_slot(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    from pacd_sim.harness.run import validate_diagnostic_configuration_files

    ws = isolated_workspace
    doc = example(ws)
    for row in doc["attempts"]:
        row["expected"]["config_sha256"] = validate_diagnostic_configuration_files(
            ws.repo_root, metric_file=EPISODE_SUMMARY_FILE
        )["config_hash"]
    path = ws.root / "summary-plan.json"
    path.write_bytes(canonical_json_bytes(doc))
    args = ["--plan", str(path), "--plan-sha256", _digest(doc)]
    run = Path(
        command(
            "diagnostic",
            *args,
            "--invocation-id",
            doc["attempts"][0]["invocation_id"],
            "--metrics",
            str(ws.config_root / "metrics" / EPISODE_SUMMARY_FILE),
        )["run_dir"]
    )
    csv_path = run / "derived/episode_summary.csv"
    with csv_path.open(encoding="utf-8", newline="") as stream:
        keys, data = list(csv.reader(stream))
    for fields, values in (
        (keys + ["scenario_id"], data + [data[keys.index("scenario_id")]]),
        (keys + ["summary_semantic_hash"], data + [data[keys.index("summary_semantic_hash")]]),
        (keys[:-1], data[:-1]),
        (keys, data + ["extra"]),
        (keys, data[:-1]),
        (keys, ["x" * (csv.field_size_limit() + 1), *data[1:]]),
    ):
        with csv_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(fields)
            writer.writerow(values)
        _refresh_integrity_closure(run, ("derived/episode_summary.csv",))
        observed = command("verify", str(run), code=1)
        assert not observed["semantic_content_valid"] and any(
            "CSV" in e for e in observed["errors"]
        )
        report = command("metrics", *args)
        assert [r["status"] for r in report["attempts"]] == ["INVALID", *(["INCOMPLETE"] * 4)]
        assert report["observed_counts"] is None


@pytest.mark.reproducibility
def test_native_summary_reconstructs_both_versioned_peers(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    root = _run(ws, command)
    raw = root / "raw/events.parquet"
    table = pq.read_table(root / "derived/episode_summary.parquet")
    assert table.schema.equals(IDENTIFIED_SUMMARY_SCHEMA, check_metadata=True)
    (row,) = table.to_pylist()
    source = json.loads((root / "canonical_config.json").read_bytes())
    manifest = json.loads((root / "manifest.json").read_bytes())
    assert row["scenario_id"] == _digest(source["scenario"])
    assert row["condition_id"] == _digest(source["baseline_definition"])
    assert row["config_hash"] == _digest(source) and row["code_commit"] == manifest["code_commit"]
    # Recompute the original declared semantic raw preimage independently of the projector.
    fields = {
        "created_at",
        "run_id",
        "started_at",
        "ended_at",
        "run_dir",
        "run_directory",
        "timestamp",
        "duration_seconds",
        "wall_time",
        "path",
        "artifact_path",
        "host_path",
    }

    def stable(value: object) -> object:
        if isinstance(value, dict):
            return {
                k: stable(v)
                for k, v in value.items()
                if k not in fields and not k.endswith("_path")
            }
        if isinstance(value, list):
            return [stable(v) for v in value]
        return value

    normalized = []
    for item in pq.read_table(raw).to_pylist():
        raw_row = {k: v for k, v in item.items() if k not in fields}
        raw_row["payload_json"] = json.loads(raw_row["payload_json"])
        normalized.append(stable(raw_row))
    assert row["raw_semantic_hash"] == manifest["raw_semantic_hash"] == _digest(normalized)
    assert row["summary_semantic_hash"] == _digest(
        [{k: v for k, v in row.items() if k != "summary_semantic_hash"}]
    )
    assert row["summary_semantic_hash"] == manifest["summary_semantic_hash"]
    assert summary_from_raw(raw) == row
    csv_file = root / "derived/episode_summary.csv"
    with csv_file.open(encoding="utf-8", newline="") as handle:
        (csv_row,) = csv.DictReader(handle)
    assert csv_row == {k: str(v) for k, v in row.items()}
    assert semantic_summary_hash(csv_file) == row["summary_semantic_hash"]
    result, material = verify_run_with_summary(root, ws.root, repo_root=ws.repo_root)
    assert result.valid and material is not None and material.episode.model_dump() == row
    rebuilt = ws.root / "var/tmp/identified-peer-replay"
    write_episode_summary(
        material.episode,
        rebuilt,
        workspace_root=ws.root,
        expected_hashes={
            "episode_summary.csv": material.csv_sha256,
            "episode_summary.parquet": material.parquet_sha256,
        },
    )
    assert all(
        (rebuilt / f.name).read_bytes() == f.read_bytes()
        for f in (root / "derived").iterdir()
        if f.name.startswith("episode_summary.")
    )


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["false_self_digest", "coherent_foreign_row", "csv_only"])
def test_native_summary_rejects_refreshed_substitutions(
    isolated_workspace: IsolatedWorkspace, command: Command, fault: str
) -> None:
    root = _run(isolated_workspace, command)
    parquet = root / "derived/episode_summary.parquet"
    csv_file = parquet.with_suffix(".csv")
    table = pq.read_table(parquet)
    (row,) = table.to_pylist()
    if fault == "coherent_foreign_row":
        row["scenario_id"] = "a" * 64
        row["summary_semantic_hash"] = _digest(
            [{k: v for k, v in row.items() if k != "summary_semantic_hash"}]
        )
    else:
        row["summary_semantic_hash"] = "f" * 64
    with csv_file.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=table.schema.names, lineterminator="\n")
        writer.writeheader()
        writer.writerow(row)
    if fault != "csv_only":
        pq.write_table(pa.Table.from_pylist([row], schema=table.schema), parquet)
        manifest_path = root / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest_path.write_bytes(
            canonical_json_bytes(manifest | {"summary_semantic_hash": row["summary_semantic_hash"]})
        )
    _refresh_integrity_closure(
        root, ("derived/episode_summary.csv", "derived/episode_summary.parquet")
    )
    result = command("verify", str(root), "--show-episode-provenance", code=1)
    assert not result["semantic_content_valid"] and "episode_provenance" not in result
    assert any(
        "summary" in s.lower() and ("raw events" in s or "semantic hash" in s)
        for s in result["errors"]
    ), result["errors"]
