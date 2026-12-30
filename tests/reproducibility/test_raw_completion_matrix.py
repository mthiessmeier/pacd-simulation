"""R-MD-097. Equal raw observations can support different verified attempt outcomes."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple, get_args
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from scenario.conftest import command as command
from scenario.test_approval_burden import Command
from scenario.test_identified_summary import _digest
from scenario.test_mission_allocation import _withheld
from scenario.test_paired_coordination import paired_plan
from scenario.test_raw_custody import _run
from scenario.test_resource_audit import _pin, _slot

from pacd_sim import constants as c
from pacd_sim.audit.writer import event_schema
from pacd_sim.harness import run as harness
from pacd_sim.metrics.summarize import (
    episode_record,
    summarize_raw_events,
    summary_from_raw,
    summary_from_raw_table,
    write_episode_summary,
)
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import (
    read_episode_csv,
    semantic_events_hash,
    semantic_summary_hash,
    write_manifest,
)


class Profile(NamedTuple):
    metric: str
    summary: str | None
    scenario: str = c.DEFAULT_SCENARIO_FILE
    defender: str = "diagnostic_baseline"


# Pin the mapping explicitly. Some raw formats share a flat summary layout.
PROFILES: dict[str | None, Profile] = {
    None: Profile(c.DEFAULT_METRIC_FILE, None),
    "provenance_v1": Profile(c.PROVENANCE_METRIC_FILE, None),
    "attributed_v1": Profile(c.ATTRIBUTED_METRIC_FILE, None),
    "definition_ids_v1": Profile(c.DEFINITION_EVENT_FILE, None),
    "episode_ids_v1": Profile(c.EPISODE_SUMMARY_FILE, "episode_identity_v1"),
    "episode_accounting_v1": Profile(c.ACCOUNTING_METRIC_FILE, "episode_accounting_v1"),
    "episode_occurrence_v1": Profile(c.OCCURRENCE_METRIC_FILE, "episode_accounting_v1"),
    "episode_execution_v1": Profile(c.EXECUTION_METRIC_FILE, "episode_execution_v1"),
    "episode_controls_v1": Profile(c.CONTROL_METRIC_FILE, "episode_controls_v1"),
    "episode_burden_v1": Profile(
        c.BURDEN_METRIC_FILE, "episode_burden_v1", c.REVIEW_BURDEN_FILE, "static_review"
    ),
    "episode_process_v1": Profile(
        c.PROCESS_METRIC_FILE,
        "episode_process_v1",
        "diagnostic_guarded_benign.yaml",
        "review_independent",
    ),
    "episode_mission_v1": Profile(
        c.MISSION_METRIC_FILE, "episode_mission_v1", c.SERVICE_INTERRUPTION_FILE, "static_review"
    ),
    "episode_calibration_v1": Profile(
        c.CALIBRATION_METRIC_FILE, "episode_calibration_v1", "diagnostic_repeated_readings.yaml"
    ),
    "episode_sensing_evidence_v1": Profile(
        c.SENSING_EVIDENCE_FILE,
        "episode_sensing_evidence_v1",
        "diagnostic_sensor_fabric.yaml",
        "static_review",
    ),
}
PEERS = (
    "raw/events.jsonl",
    "raw/events.parquet",
    "derived/episode_summary.csv",
    "derived/episode_summary.parquet",
)


@pytest.mark.reproducibility
def test_all_raw_formats_have_a_reconstruction_case() -> None:
    assert set(PROFILES) == {None, *get_args(c.RawEventFormat.__value__)}
    assert set(PROFILES) == {None, *c.METRIC_EVENT_FORMATS.values()}
    for wire, profile in PROFILES.items():
        assert c.METRIC_EVENT_FORMATS.get(profile.metric) == wire


def _snapshot(*runs: Path) -> dict[Path, tuple[int, int, int, str]]:
    snapshot = {}
    for run in runs:
        for directory in (run / "raw", run / "derived"):
            for path in directory.iterdir():
                info = path.stat()
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                snapshot[path] = (info.st_dev, info.st_ino, info.st_mtime_ns, digest)
    return snapshot


def _summary_digest(row: dict[str, object]) -> str:
    # Reproduce the projection independently. A sampled process contributes its
    # instrument and windows to replay while both files retain the actual sample.
    fields = {
        k: v for k, v in row.items() if k not in ("run_id", "episode_id", "summary_semantic_hash")
    }
    if row.get("summary_format") == "episode_process_v1":
        burden = json.loads(str(row["operational_burden_json"]))
        sample = burden["process_observation"]
        assert burden.pop("process_observation_sha256") == _digest(sample)
        burden["process_observation"] = {
            k: sample[k] for k in ("profile", "cpu_window", "peak_window")
        }
        fields["operational_burden_json"] = burden
    return _digest([fields])


def _rebuild(run: Path, wire: str | None, scratch: Path) -> tuple[str, str]:
    # No sibling manifest, plan, receipt, configuration, or retained summary.
    scratch.mkdir()
    source = scratch / "events.parquet"
    source.write_bytes((run / "raw/events.parquet").read_bytes())
    target = scratch / "derived"
    row = summarize_raw_events(source, target, workspace_root=scratch)
    assert source.read_bytes() == (run / "raw/events.parquet").read_bytes()

    lines = run / "raw/events.jsonl"
    rows = [json.loads(line) for line in lines.read_bytes().splitlines()]
    assert rows[-1]["event_type"] == "manifest"
    assert json.loads(rows[-1]["payload_json"])["event_chain_status"] == "COMPLETED"
    assert all(r.get("raw_event_format") == wire and r["run_id"] == run.name for r in rows)
    decoded = pa.Table.from_pylist(rows, schema=event_schema(wire))
    assert decoded.equals(pq.read_table(source), check_metadata=True)
    assert row == summary_from_raw_table(decoded)
    assert row.get("summary_format") == PROFILES[wire].summary
    assert row["completion_status"] == "EVENT_CHAIN_COMPLETED" and row["event_count"] == len(rows)
    assert row == read_episode_csv(target / "episode_summary.csv")
    assert [row] == pq.read_table(target / "episode_summary.parquet").to_pylist()

    raw_hash, summary_hash = semantic_events_hash(lines), _summary_digest(row)
    assert semantic_events_hash(source) == raw_hash
    if PROFILES[wire].summary is not None:
        assert row["raw_semantic_hash"] == raw_hash
        assert row["summary_semantic_hash"] == summary_hash
    manifest = json.loads((run / "manifest.json").read_bytes())
    assert raw_hash == manifest["raw_semantic_hash"]
    assert summary_hash == manifest["summary_semantic_hash"]
    for name in PEERS:
        original = run / name
        assert (
            hashlib.sha256(original.read_bytes()).hexdigest() == manifest["artifact_hashes"][name]
        )
        if name.startswith("derived/"):
            copy = target / original.name
            assert copy.read_bytes() == original.read_bytes()
            assert semantic_summary_hash(copy) == semantic_summary_hash(original) == summary_hash
    return raw_hash, summary_hash


def _stop_after_manifest(
    run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
) -> Path:
    write_manifest(run_dir, manifest, workspace_root=workspace_root)
    raise RuntimeError("late worker failure with both raw and both summary peers present")


@pytest.mark.reproducibility
@pytest.mark.parametrize("wire", PROFILES, ids=[wire or "legacy" for wire in PROFILES])
def test_regeneration_is_independent_of_attempt_completion(
    isolated_workspace: IsolatedWorkspace, command: Command, wire: str | None
) -> None:
    ws = isolated_workspace
    profile = PROFILES[wire]
    if profile.metric == c.PROCESS_METRIC_FILE:
        # Enroll both roles for each pair. Launch the same role twice and keep
        # both unlaunched partners visible in the denominator.
        a, first, b, second = paired_plan(ws, profile.metric)["attempts"][:4]
        slots = [first, second, a, b]
    else:
        # Bind the declared scenario name, which can differ from the filename.
        first = _slot(ws, 1, Path(profile.scenario).stem, profile.defender, profile.metric)
        first["comparison_mode"] = "controlled"
        second = first | {"attempt_id": "arm-2", "invocation_id": f"{2:032x}"}
        slots = [first, second]
    pin = _pin(ws, slots, failure_audit="raw_prefix_v1")
    launch = [
        "diagnostic",
        *pin,
        "--scenario",
        str(ws.config_root / "scenarios" / profile.scenario),
        "--baseline",
        str(ws.config_root / f"defenders/{profile.defender}.yaml"),
        "--metrics",
        str(ws.config_root / "metrics" / profile.metric),
        "--seed",
        "424242",
        "--invocation-id",
    ]
    with patch.object(harness, "write_manifest", _stop_after_manifest):
        assert command(*launch, first["invocation_id"], code=1)["status"] == "FAILED"
    (failed,) = ws.output_root.glob("*-" + first["invocation_id"])
    control = Path(command(*launch, second["invocation_id"])["run_dir"])
    before = _snapshot(failed, control)
    receipts = ws.root / "var/receipts"
    assert not (receipts / (first["invocation_id"] + ".json")).exists()
    receipt = receipts / (second["invocation_id"] + ".json")
    original = receipt.read_bytes()
    identity = _rebuild(failed, wire, ws.root / "failed")
    assert "metrics" not in command("metrics", str(failed), code=1)
    positive = command("metrics", str(control))
    assert positive["valid"] and positive["metrics"] is not None
    assert (positive["raw_semantic_hash"], positive["summary_semantic_hash"]) == identity

    read = ["metrics", *pin, "--terminal-evidence"]
    accepted = command(*read)
    late, verified, *partners = accepted["attempts"]
    assert [slot["status"] for slot in partners] == ["INCOMPLETE"] * (len(slots) - 2)
    assert accepted["completion_fraction"]["denominator"] == len(slots)
    assert accepted["completion_fraction"]["numerator"] == 1
    assert late["status"] == "FAILED" and late["metrics"] is late["metrics_sha256"] is None
    evidence = late["terminal_evidence"]
    assert evidence["raw_chain"]["terminal_marker_observed"]
    assert evidence["raw_semantic_sha256"] == identity[0]
    assert not evidence["completed_measurements_eligible"]
    assert verified["status"] == "COMPLETED" and verified["metrics"] == positive["metrics"]
    assert verified["terminal_evidence"]["completed_measurements_eligible"]

    invalid = canonical_json_bytes(json.loads(original) | {"summary_semantic_hash": "0" * 64})
    for reason, substitute in (
        ("completion_without_receipt", None),
        ("completion_verification_failed", invalid),
    ):
        with _withheld(ws, receipt, substitute=substitute):
            assert _rebuild(control, wire, ws.root / reason) == identity
            single = command("metrics", str(control), code=1)
            assert single["semantic_content_valid"] and not single["execution_identity_assured"]
            assert not single["valid"] and "metrics" not in single
            rejected = command(*read)
            retained, unverified, *waiting = rejected["attempts"]
            assert retained == late and waiting == partners
            assert unverified["status"] == "INVALID" and unverified["reason"] == reason
            assert unverified["metrics"] is unverified["metrics_sha256"] is None
            assert not unverified["terminal_evidence"]["completed_measurements_eligible"]
            assert rejected["completion_fraction"]["denominator"] == len(slots)
            assert rejected["completion_fraction"]["numerator"] == 0
            assert rejected["observed_counts"] is None
    assert receipt.read_bytes() == original
    assert command(*read) == accepted
    assert _snapshot(failed, control) == before


@pytest.mark.negative
def test_semantically_equal_sibling_cannot_replace_any_retained_peer(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    run, sibling = (_run(ws, command, c.OCCURRENCE_METRIC_FILE) for _ in range(2))
    before = _snapshot(run, sibling)
    positive = command("metrics", str(run))
    pins = {p.name: before[p][-1] for p in (run / "derived").iterdir()}
    other = episode_record(summary_from_raw(sibling / "raw/events.parquet"))
    target = ws.root / "mismatched-reconstruction"
    with pytest.raises(ValueError, match="digests"):
        write_episode_summary(other, target, workspace_root=ws.root, expected_hashes=pins)
    assert not target.exists()
    for name in PEERS:
        peer, donor = run / name, sibling / name
        project = semantic_events_hash if name.startswith("raw/") else semantic_summary_hash
        assert project(peer) == project(donor)
        assert peer.read_bytes() != donor.read_bytes()
        with _withheld(ws, peer, substitute=donor.read_bytes()):
            denied = command("metrics", str(run), code=1)
            assert not denied["valid"] and "metrics" not in denied
    assert command("metrics", str(run)) == positive
    assert _snapshot(run, sibling) == before
