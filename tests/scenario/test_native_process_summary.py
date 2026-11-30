"""Exercise actual native process records and preserve unavailable observations."""

import csv
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import PROCESS_METRIC_FILE
from pacd_sim.metrics.process_sample import PreterminalProcess
from pacd_sim.metrics.summarize import PROCESS_SUMMARY_SCHEMA, summarize_raw_events
from pacd_sim.reproducibility.canonical import canonical_json, canonical_sha256
from pacd_sim.reproducibility.manifest import semantic_events_hash, semantic_summary_hash

from .test_approval_burden import Command
from .test_worker_resources import _args


@pytest.mark.reproducibility
@pytest.mark.parametrize("condition", ["review_coordinated.yaml", "review_independent.yaml"])
def test_native_process_peers_and_normalized_repeats(
    isolated_workspace: IsolatedWorkspace, command: Command, condition: str
) -> None:
    ws = isolated_workspace
    semantic = []
    fingerprints = []
    for i in range(2):
        root = Path(command(*_args(ws, condition, PROCESS_METRIC_FILE))["run_dir"])
        assert command("verify", str(root))["valid"]
        public = command("metrics", str(root), "--operational-burden")["metrics"]
        summary = pq.read_table(root / "derived/episode_summary.parquet")
        assert summary.schema.equals(PROCESS_SUMMARY_SCHEMA, check_metadata=True)
        (row,) = summary.to_pylist()
        burden = json.loads(row["operational_burden_json"])
        assert public["sampled_burden"] == burden
        assert (
            public["operational_burden"]["proposals"]["submitted_candidate_count"]
            == burden["submitted_candidates"]
        )
        raw_path = root / "raw/events.parquet"
        rows = pq.read_table(raw_path).to_pylist()
        sample = json.loads(rows[-1]["payload_json"])["process_observation"]
        assert sample == burden["process_observation"]
        assert sample["preceding_row_sha256"] == canonical_sha256(rows[-2])
        assert sample["preceding_sequence"] == rows[-2]["sequence"]
        manifest = json.loads((root / "manifest.json").read_bytes())
        assert (
            canonical_sha256(sample)
            == manifest["preterminal_process_sha256"]
            == burden["process_observation_sha256"]
        )
        assert (
            sample["scope"] == "shared_test_process"
            and sample["peak_method"] == "unavailable_shared_process"
        )
        assert all(
            sample[key] is None
            for key in (
                "episode_cpu_ns",
                "start_process_ns",
                "end_process_ns",
                "peak_resident_bytes",
            )
        )
        assert manifest["worker_resources"]["episode_cpu_ns"] >= 0
        with (root / "derived/episode_summary.csv").open(encoding="utf8", newline="") as f:
            (peer,) = csv.DictReader(f)
        assert peer["operational_burden_json"] == canonical_json(burden)
        output = ws.root / f"regenerated-{i}"
        summarize_raw_events(raw_path, output, workspace_root=ws.root)
        assert all(
            (output / name).read_bytes() == (root / "derived" / name).read_bytes()
            for name in ("episode_summary.csv", "episode_summary.parquet")
        )
        assert semantic_events_hash(root / "raw/events.jsonl") == semantic_events_hash(raw_path)
        assert (
            semantic_summary_hash(root / "derived/episode_summary.csv")
            == row["summary_semantic_hash"]
        )
        semantic.append((row["raw_semantic_hash"], row["summary_semantic_hash"]))
        fingerprints.append(burden["process_observation_sha256"])
    assert semantic[0] == semantic[1] and fingerprints[0] != fingerprints[1]


def test_raw_process_refuses_foreign_or_impossible_observations(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    root = Path(command(*_args(ws, "review_independent.yaml", PROCESS_METRIC_FILE))["run_dir"])
    raw = pq.read_table(root / "raw/events.parquet")
    rows = raw.to_pylist()
    end = rows[-1]
    payload = json.loads(end["payload_json"])
    source = payload["process_observation"]
    for name, change in (
        ("foreign", {"run_id": "different-run"}),
        ("different-prefix", {"preceding_sequence": 1}),
        ("wrong-hash", {"preceding_row_sha256": "0" * 64}),
        ("shared-cpu", {"episode_cpu_ns": 0}),
        ("shared-memory", {"peak_resident_bytes": 1}),
    ):
        raw_path = ws.root / (name + ".parquet")
        target = ws.root / name
        changed = end | {
            "payload_json": canonical_json(payload | {"process_observation": source | change})
        }
        pq.write_table(pa.Table.from_pylist([*rows[:-1], changed], schema=raw.schema), raw_path)
        with pytest.raises(ValueError):
            summarize_raw_events(raw_path, target, workspace_root=ws.root)
        assert not target.exists()


def test_clock_arithmetic_and_unsupported_peak_readings() -> None:
    from pacd_sim.metrics.worker_resources import WorkerResources

    original = {
        "run_id": "run-a",
        "config_sha256": "a" * 64,
        "condition_id": "b" * 64,
        "preceding_row_sha256": "c" * 64,
        "preceding_sequence": 9,
        "scope": "dedicated_worker",
        "os_class": "Windows",
        "peak_method": "windows_peak_working_set",
        "peak_resident_bytes": 2000,
        "start_process_ns": 100,
        "end_process_ns": 150,
        "episode_cpu_ns": 50,
    }
    later = WorkerResources.model_validate(
        {
            "profile": "matched_worker_resources_v1",
            "run_id": "run-a",
            "config_sha256": "a" * 64,
            "scope": "dedicated_worker",
            "condition": "review_independent_v1",
            "episode_cpu_ns": 70,
            "decisions": [],
            "peak_method": "windows_peak_working_set",
            "peak_resident_bytes": 2300,
        }
    )
    sample = PreterminalProcess.model_validate(original)
    sample.verify_later_sample(later, "Windows")
    unavailable = PreterminalProcess.model_validate(
        original | {"peak_method": "unavailable_read_error", "peak_resident_bytes": None}
    )
    assert unavailable.episode_cpu_ns == 50 and unavailable.peak_resident_bytes is None
    for change in (
        {"episode_cpu_ns": 49},
        {"end_process_ns": 99},
        {"peak_method": "unavailable_platform", "peak_resident_bytes": None},
    ):
        with pytest.raises(ValueError):
            PreterminalProcess.model_validate(original | change)
    for later_change in (
        {"episode_cpu_ns": 49},
        {"peak_resident_bytes": 1900},
        {"run_id": "run-b"},
    ):
        with pytest.raises(ValueError):
            sample.verify_later_sample(
                WorkerResources.model_validate(later.model_dump() | later_change), "Windows"
            )


def test_self_consistent_process_substitution_fails_the_independent_binding(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

    from pacd_sim.reproducibility.canonical import canonical_json_bytes

    ws = isolated_workspace
    root = Path(command(*_args(ws, "review_independent.yaml", PROCESS_METRIC_FILE))["run_dir"])
    raw = root / "raw/events.parquet"
    table = pq.read_table(raw)
    original_hash = semantic_events_hash(raw)
    rows = table.to_pylist()
    end = rows[-1]
    payload = json.loads(end["payload_json"])
    original = payload["process_observation"]
    original["os_class"] = "OtherOS" if original["os_class"] != "OtherOS" else "AlternateOS"
    end["payload_json"] = canonical_json(payload)
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), raw)
    (root / "raw/events.jsonl").write_bytes(b"".join(canonical_json_bytes(r) + b"\n" for r in rows))
    assert semantic_events_hash(raw) == original_hash
    regenerated = ws.root / "substitution-peers"
    summarize_raw_events(raw, regenerated, workspace_root=ws.root)
    for peer in regenerated.iterdir():
        (root / "derived" / peer.name).write_bytes(peer.read_bytes())
    _refresh_integrity_closure(
        root,
        (
            "raw/events.jsonl",
            "raw/events.parquet",
            "derived/episode_summary.csv",
            "derived/episode_summary.parquet",
        ),
    )
    failure = command("verify", str(root), code=1)
    assert not failure["semantic_content_valid"]
    assert any("separately retained worker digest" in error for error in failure["errors"])
    assert "metrics" not in command("metrics", str(root), code=1)


@pytest.mark.parametrize("digest", [None, "e" * 64])
def test_parent_requires_independently_transported_sample_digest(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    digest: str | None,
) -> None:
    from dataclasses import replace
    from typing import Any

    from pacd_sim.harness import run as harness

    original = harness._run_diagnostic_worker

    def changed(*args: Any, **kwargs: Any) -> harness.RunResult:
        observed = original(*args, **kwargs)
        assert observed.preterminal_process_sha256 and observed.preterminal_process_sha256 != digest
        return replace(observed, preterminal_process_sha256=digest)

    monkeypatch.setattr(harness, "_run_diagnostic_worker", changed)
    ws = isolated_workspace
    invocation = "2" * 32
    failure = command(
        *_args(ws, "review_independent.yaml", PROCESS_METRIC_FILE),
        "--invocation-id",
        invocation,
        code=1,
    )
    assert "independently transported worker result" in failure["reason"]
    (retained,) = ws.output_root.iterdir()
    assert json.loads((retained / "status.json").read_bytes())["completion_status"] == "FAILED"
    assert (retained / "derived/episode_summary.csv").is_file()
    assert not (ws.root / "var/receipts" / (invocation + ".json")).exists()
