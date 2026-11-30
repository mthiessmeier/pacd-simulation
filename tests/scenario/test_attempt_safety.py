"""Pinned attempt safety observations survive late failure and keep unresolved cases visible."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import semantic_events_hash, write_manifest

from .test_approval_burden import Command
from .test_retry_lineage import _plan


@pytest.mark.scenario
def test_early_timed_out_attempt_keeps_safety_measurements_unknown(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws, 2)

    def interrupt(*args: object, **kwargs: object) -> None:
        raise harness.DiagnosticTimeoutError("controlled interruption before evidence allocation")

    monkeypatch.setattr(harness, "_run_diagnostic_worker", interrupt)
    command("diagnostic", *args, "--invocation-id", plan.attempts[0].invocation_id, code=1)
    report = command("metrics", *args, "--attempt-safety")
    first, missing = report["attempts"]
    assert first["status"] == "TIMED_OUT" and first["metrics"] is None
    assert first["attempt_safety"]["reason"] == "no_bound_failed_raw_audit"
    assert missing["status"] == "INCOMPLETE"
    assert report["attempt_safety"]["registered_attempts"] == 2
    assert all(
        endpoint == {"observed_attempts": 0, "unresolved_attempts": 2, "observed_events": None}
        for endpoint in report["attempt_safety"]["endpoints"].values()
    )
    reason = command("metrics", str(ws.output_root / first["run_id"]), "--attempt-safety", code=2)
    assert "--plan and --plan-sha256" in reason["reason"]


def _late(
    ws: IsolatedWorkspace, command: Command, patch: pytest.MonkeyPatch
) -> tuple[list[str], Path, str]:
    plan, args = _plan(ws)

    def fail(
        run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
    ) -> Path:
        write_manifest(run_dir, manifest, workspace_root=workspace_root)
        raise RuntimeError("post-manifest failure before successful completion")

    with patch.context() as ctx:
        ctx.setattr(harness, "write_manifest", fail)
        command("diagnostic", *args, "--invocation-id", plan.attempts[0].invocation_id, code=1)
    failed = command("metrics", *args)["attempts"][0]
    return args, ws.output_root / failed["run_id"], plan.attempts[1].invocation_id


@pytest.mark.scenario
def test_late_failed_prohibition_retains_identity_and_separate_denominators(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    args, failed, retry = _late(ws, command, monkeypatch)
    completed = Path(command("diagnostic", *args, "--invocation-id", retry)["run_dir"])
    plain = command("metrics", *args)
    report = command("metrics", *args, "--attempt-safety")
    assert (
        report["observed_counts"] == plain["observed_counts"]
        and report["completion_fraction"] == plain["completion_fraction"]
    )
    assert [r["status"] for r in report["attempts"]] == ["FAILED", "COMPLETED", "INCOMPLETE"]
    assert "attempt_safety" not in plain and all(
        "attempt_safety" not in r for r in plain["attempts"]
    )
    assert report["attempts"][0]["metrics"] is None and report["attempts"][1]["metrics"] is not None
    for index, path in enumerate((failed, completed)):
        rows = pq.read_table(path / "raw/events.parquet").to_pylist()
        prohibited = [
            r
            for r in rows
            if r["event_type"] == "safety_decision" and r["disposition"] == "PROHIBIT"
        ]
        observation = report["attempts"][index]["attempt_safety"]
        assert observation["observation"] == "reconstructed_raw_audit", observation
        assert observation["counts"] == {
            "policy_prohibitions": len(prohibited),
            "prohibited_executions": 0,
            "rollback_failures": 0,
            "catastrophic_events": None,
        }
        assert [
            (f["sequence"], f["audit_action_id"], f["raw_row_sha256"])
            for f in observation["events"]
        ] == [
            (r["sequence"], r["action_id"], hashlib.sha256(canonical_json_bytes(r)).hexdigest())
            for r in prohibited
        ]
        assert prohibited and observation["evidence"]["raw_row_count"] == len(rows)
        assert "writer_checksum_index_sha256" not in observation["evidence"]
    assert (
        report["attempts"][0]["attempt_safety"]["evidence"]["failure_manifest_sha256"]
        == hashlib.sha256((failed / "manifest.json").read_bytes()).hexdigest()
    )
    assert all(v is None for v in report["attempts"][2]["attempt_safety"]["counts"].values())
    safety = report["attempt_safety"]
    assert safety["registered_attempts"] == 3
    assert safety["endpoints"]["policy_prohibitions"] == {
        "observed_attempts": 2,
        "unresolved_attempts": 1,
        "observed_events": 2 * len(prohibited),
    }
    assert safety["endpoints"]["catastrophic_events"] == {
        "observed_attempts": 0,
        "unresolved_attempts": 3,
        "observed_events": None,
    }
    assert command("verify", str(failed), code=1)["valid"] is False
    command("metrics", "--plan", args[1], "--attempt-safety", code=2)


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    "fault",
    ["raw_peer", "both_rehashed", "config", "manifest", "foreign_cell", "independent_summary"],
)
def test_failed_raw_facts_require_their_own_evidence_and_plan_binding(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    ws = isolated_workspace
    args, run, _ = _late(ws, command, monkeypatch)
    manifest = run / "manifest.json"
    value = json.loads(manifest.read_bytes())
    if fault in {"raw_peer", "both_rehashed"}:
        path = run / "raw/events.jsonl"
        lines = path.read_bytes().splitlines(keepends=True)
        i = next(i for i, v in enumerate(lines) if json.loads(v)["disposition"] == "PROHIBIT")
        row = json.loads(lines[i])
        row["disposition"] = "APPROVE"
        lines[i] = canonical_json_bytes(row) + b"\n"
        path.write_bytes(b"".join(lines))
        value["artifact_hashes"]["raw/events.jsonl"] = hashlib.sha256(path.read_bytes()).hexdigest()
        if fault == "both_rehashed":
            peer = run / "raw/events.parquet"
            schema = pq.read_schema(peer)
            edited = [json.loads(line) for line in lines]
            pq.write_table(
                pa.Table.from_pylist(edited, schema=schema),
                peer,
                compression="NONE",
                use_dictionary=False,
                write_statistics=False,
            )
            value["artifact_hashes"]["raw/events.parquet"] = hashlib.sha256(
                peer.read_bytes()
            ).hexdigest()
            value["raw_semantic_hash"] = semantic_events_hash(edited)
        manifest.write_bytes(canonical_json_bytes(value))
    elif fault == "config":
        value["config_hash_start"] = "f" * 64
        manifest.write_bytes(canonical_json_bytes(value))
    elif fault == "manifest":
        manifest.rename(run / "retained-original-manifest.json")
    elif fault == "foreign_cell":
        original = json.loads(Path(args[1]).read_bytes())
        for attempt in original["attempts"]:
            attempt["expected"]["condition"] = "other_registered_condition"
        foreign = ws.root / "different-safety-plan.json"
        foreign.write_bytes(canonical_json_bytes(original))
        args = [
            "--plan",
            str(foreign),
            "--plan-sha256",
            hashlib.sha256(foreign.read_bytes()).hexdigest(),
        ]
    else:
        (run / "derived/episode_summary.csv").write_bytes(b"unavailable")
    report = command("metrics", *args, "--attempt-safety")
    failed = report["attempts"][0]
    obs = failed["attempt_safety"]
    assert failed["metrics"] is None and report["observed_counts"] is None
    if fault == "independent_summary":
        assert obs["counts"]["policy_prohibitions"] == 1
    else:
        assert obs["observation"] == "unresolved" and obs["events"] == []
        if fault == "raw_peer":
            assert obs["reason"] == "failed_raw_peers_disagree"
        if fault == "both_rehashed":
            assert obs["reason"] == "failed_raw_replay_mismatch"
        assert all(v is None for v in obs["counts"].values())
        assert (
            report["attempt_safety"]["endpoints"]["policy_prohibitions"]["observed_events"] is None
        )


@pytest.mark.reproducibility
@pytest.mark.parametrize("peer", ["raw/events.jsonl", "raw/events.parquet"])
def test_reencoded_equivalent_peer_must_match_the_independent_writer_index(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    peer: str,
) -> None:
    args, run, _ = _late(isolated_workspace, command, monkeypatch)
    original_index = (run / "SHA256SUMS.txt").read_bytes()
    path = run / peer
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    if peer.endswith("jsonl"):
        lines = path.read_bytes().splitlines()
        ending = b"\n" if path.read_bytes().endswith(b"\r\n") else b"\r\n"
        path.write_bytes(ending.join(lines) + ending)
    else:
        table = pq.read_table(path)
        pq.write_table(
            table, path, compression="snappy", use_dictionary=False, write_statistics=False
        )
        assert pq.read_table(path).equals(table)
    after = hashlib.sha256(path.read_bytes()).hexdigest()
    assert after != before
    manifest = run / "manifest.json"
    document = json.loads(manifest.read_bytes())
    document["artifact_hashes"][peer] = after
    manifest.write_bytes(canonical_json_bytes(document))
    report = command("metrics", *args, "--attempt-safety")
    failed = report["attempts"][0]
    assert failed["status"] == "FAILED" and failed["metrics"] is None
    assert failed["attempt_safety"]["reason"] == "failed_writer_index_mismatch"
    assert failed["attempt_safety"]["events"] == []
    assert all(v is None for v in failed["attempt_safety"]["counts"].values())
    assert report["attempt_safety"]["endpoints"]["policy_prohibitions"]["observed_events"] is None
    assert (run / "SHA256SUMS.txt").read_bytes() == original_index


@pytest.mark.reproducibility
def test_failed_audit_rechecks_the_raw_snapshot_before_releasing_facts(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pacd_sim.reproducibility import failed_audit

    args, run, _ = _late(isolated_workspace, command, monkeypatch)
    path = run / "raw/events.jsonl"

    def change_after_replay(rows: tuple[dict[str, object], ...]) -> str:
        digest = semantic_events_hash(rows)
        path.write_bytes(b"changed during read")
        return digest

    monkeypatch.setattr(failed_audit, "semantic_events_hash", change_after_replay)
    failed = command("metrics", *args, "--attempt-safety")["attempts"][0]
    assert failed["status"] == "FAILED" and failed["metrics"] is None
    assert failed["attempt_safety"]["reason"] == "terminal_evidence_changed"
    assert failed["attempt_safety"]["counts"]["policy_prohibitions"] is None
