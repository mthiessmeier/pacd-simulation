"""Validated safety facts for interrupted, parent-retained raw prefixes."""

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from pydantic import ValidationError

from pacd_sim.audit.writer import AuditWriter
from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import ATTRIBUTED_METRIC_FILE, PROVENANCE_METRIC_FILE
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import write_manifest

from .test_approval_burden import Command
from .test_retry_lineage import _plan


def _prefix_plan(
    ws: IsolatedWorkspace, metric_file: str | None = None
) -> tuple[ComparisonPlan, list[str]]:
    plan, _ = _plan(ws, 2)
    data = plan.model_dump() | {"failure_audit": "raw_prefix_v1"}
    if metric_file:
        inputs = harness.validate_diagnostic_configuration_files(
            ws.repo_root, metric_file=metric_file
        )
        for attempt in data["attempts"]:
            attempt["expected"]["config_sha256"] = inputs["config_hash"]
    plan = ComparisonPlan.model_validate(data)
    path = ws.root / "declared-prefix.json"
    path.write_bytes(canonical_json_bytes(plan))
    return plan, ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]


def _interrupt(
    ws: IsolatedWorkspace, command: Command, metric_file: str | None = None
) -> tuple[ComparisonPlan, list[str], Path]:
    plan, args = _prefix_plan(ws, metric_file)
    metrics_args = (
        ["--metrics", str(ws.config_root / "metrics" / metric_file)] if metric_file else []
    )
    original = AuditWriter.emit

    def stop(writer: AuditWriter, event_type: str, **kwargs: Any) -> dict[str, object]:
        emitted = original(writer, event_type, **kwargs)
        if event_type == "safety_decision" and emitted["disposition"] == "PROHIBIT":
            raise RuntimeError("controlled interruption immediately after the observed prohibition")
        return emitted

    with patch.object(AuditWriter, "emit", stop):
        command(
            "diagnostic",
            *args,
            *metrics_args,
            "--invocation-id",
            plan.attempts[0].invocation_id,
            code=1,
        )
    row = command("metrics", *args)["attempts"][0]
    assert row["status"] == "FAILED" and row["metrics"] is None, row
    return plan, args, ws.output_root / row["run_id"]


@pytest.mark.scenario
def test_genuine_interrupted_prohibition_uses_a_prefix_denominator(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    plan, args, run = _interrupt(isolated_workspace, command)
    status_bytes = (run / "status.json").read_bytes()
    prefix = json.loads(status_bytes)["raw_prefix"]
    assert prefix["state"] == "captured" and not (run / "manifest.json").exists()
    raw = pq.read_table(run / "raw/events.parquet").to_pylist()
    assert raw[-1]["event_type"] == "safety_decision" and raw[-1]["disposition"] == "PROHIBIT"
    assert (
        prefix["jsonl_sha256"]
        == hashlib.sha256((run / "raw/events.jsonl").read_bytes()).hexdigest()
    )
    assert (
        prefix["parquet_sha256"]
        == hashlib.sha256((run / "raw/events.parquet").read_bytes()).hexdigest()
    )
    report = command("metrics", *args, "--attempt-safety")
    source = report["attempts"][0]["attempt_safety"]
    assert source["observation"] == "reconstructed_raw_prefix", source
    assert all(v is None for v in source["counts"].values())
    assert source["prefix_counts"] == {
        "policy_prohibitions": 1,
        "prohibited_executions": 0,
        "rollback_failures": 0,
        "catastrophic_events": None,
    }
    assert source["events"][0]["raw_row_sha256"] == canonical_sha256(raw[-1])
    assert source["events"][0]["audit_action_id"] == raw[-1]["action_id"]
    assert source["evidence"]["raw_row_count"] == len(raw)
    assert report["observed_counts"] is None
    assert report["attempt_safety"]["endpoints"]["policy_prohibitions"] == {
        "observed_attempts": 0,
        "unresolved_attempts": 2,
        "observed_events": None,
        "prefix_attempts": 1,
        "events_in_verified_prefixes": 1,
        "known_event_lower_bound": 1,
    }
    command("diagnostic", *args, "--invocation-id", plan.attempts[1].invocation_id)
    after = command("metrics", *args, "--attempt-safety")
    assert [r["status"] for r in after["attempts"]] == ["FAILED", "COMPLETED"]
    assert (
        after["attempts"][1]["retry_parent_evidence"]["status_sha256"]
        == hashlib.sha256(status_bytes).hexdigest()
    )
    assert (
        after["attempt_safety"]["endpoints"]["policy_prohibitions"]["known_event_lower_bound"] == 2
    )
    assert after["completion_fraction"]["value"] == 0.5
    changed = json.loads(status_bytes)
    changed["raw_prefix"]["jsonl_sha256"] = "f" * 64
    (run / "status.json").write_bytes(canonical_json_bytes(changed))
    damaged = command("metrics", *args, "--attempt-safety")
    assert (
        damaged["attempts"][1]["status"] == "INVALID"
        and damaged["attempts"][1]["reason"] == "retry_parent_binding_mismatch"
    )
    assert (
        damaged["attempt_safety"]["endpoints"]["policy_prohibitions"]["known_event_lower_bound"]
        is None
    )


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    "fault", ["missing_peer", "foreign_binding", "altered_record", "sealed_bad_payload"]
)
def test_inadequate_prefix_withholds_even_a_recorded_positive(
    isolated_workspace: IsolatedWorkspace, command: Command, fault: str
) -> None:
    plan, args, run = _interrupt(isolated_workspace, command)
    assert plan.failure_audit
    path = run / "status.json"
    status = json.loads(path.read_bytes())
    if fault == "missing_peer":
        (run / "raw/events.parquet").rename(run / "raw/previous.parquet")
    elif fault == "foreign_binding":
        status["raw_prefix"]["ownership_sha256"] = "a" * 64
        path.write_bytes(canonical_json_bytes(status))
    else:
        jp = run / "raw/events.jsonl"
        records = [json.loads(line) for line in jp.read_bytes().splitlines()]
        records[-1]["disposition"] = "APPROVE"
        jp.write_bytes(b"".join(canonical_json_bytes(row) + b"\n" for row in records))
        if fault == "sealed_bad_payload":
            status["raw_prefix"]["jsonl_sha256"] = hashlib.sha256(jp.read_bytes()).hexdigest()
            path.write_bytes(canonical_json_bytes(status))
    result = command("metrics", *args, "--attempt-safety")["attempts"][0]
    assert result["attempt_safety"]["observation"] == "unresolved"
    assert result["attempt_safety"]["events"] == [] and result["metrics"] is None


@pytest.mark.scenario
@pytest.mark.parametrize("metric_file", [PROVENANCE_METRIC_FILE, ATTRIBUTED_METRIC_FILE])
def test_timestamped_raw_prefix_is_bounded_by_its_parent_capture(
    isolated_workspace: IsolatedWorkspace, command: Command, metric_file: str
) -> None:
    _, args, run = _interrupt(isolated_workspace, command, metric_file)
    prefix = json.loads((run / "status.json").read_bytes())["raw_prefix"]
    last = json.loads((run / "raw/events.jsonl").read_bytes().splitlines()[-1])
    result = command("metrics", *args, "--attempt-safety")["attempts"][0]["attempt_safety"]
    assert result["observation"] == "reconstructed_raw_prefix", result
    assert datetime.fromisoformat(last["created_at"]) <= datetime.fromisoformat(
        prefix["captured_at"]
    )
    assert result["events"][0]["raw_row_sha256"] == canonical_sha256(last)


@pytest.mark.scenario
@pytest.mark.parametrize(
    "conflict",
    ["physical_digest", "capture_before_completion", "capture_after_rows", "unavailable"],
)
def test_declared_prefix_also_authenticates_a_late_failed_manifest(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    conflict: str,
) -> None:
    ws = isolated_workspace
    plan, args = _prefix_plan(ws, PROVENANCE_METRIC_FILE)

    def interrupt(
        run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
    ) -> Path:
        write_manifest(run_dir, manifest, workspace_root=workspace_root)
        raise RuntimeError("interruption after finalized raw peers and manifest")

    with monkeypatch.context() as context:
        context.setattr(harness, "write_manifest", interrupt)
        command(
            "diagnostic",
            *args,
            "--metrics",
            str(ws.config_root / "metrics" / PROVENANCE_METRIC_FILE),
            "--invocation-id",
            plan.attempts[0].invocation_id,
            code=1,
        )
    report = command("metrics", *args, "--attempt-safety")
    parent = report["attempts"][0]
    assert parent["status"] == "FAILED" and parent["metrics"] is None
    assert parent["attempt_safety"]["counts"]["policy_prohibitions"] == 1
    assert parent["attempt_safety"]["observation"] == "reconstructed_raw_audit"
    assert (
        parent["attempt_safety"]["evidence"]["writer_checksum_index_sha256"]
        == hashlib.sha256(
            (ws.output_root / parent["run_id"] / "SHA256SUMS.txt").read_bytes()
        ).hexdigest()
    )
    assert report["attempt_safety"]["endpoints"]["policy_prohibitions"]["prefix_attempts"] == 0
    path = ws.output_root / parent["run_id"] / "status.json"
    status = json.loads(path.read_bytes())
    record = status["raw_prefix"]
    if conflict == "physical_digest":
        record["parquet_sha256"] = "a" * 64
    elif conflict == "capture_before_completion":
        manifest = json.loads((path.parent / "manifest.json").read_bytes())
        record["captured_at"] = manifest["started_at"]
    elif conflict == "capture_after_rows":
        last = json.loads((path.parent / "raw/events.jsonl").read_bytes().splitlines()[-1])
        last_row = datetime.fromisoformat(last["created_at"])
        end = datetime.fromisoformat(
            json.loads((path.parent / "manifest.json").read_bytes())["ended_at"]
        )
        between = last_row + (end - last_row) / 2
        assert last_row < between < end
        record["captured_at"] = between.isoformat(timespec="microseconds")
    else:
        for field in ("config_sha256", "registry_sha256", "jsonl_sha256", "parquet_sha256"):
            del record[field]
        record.update(state="unavailable", reason="missing_input_or_raw_peer")
    path.write_bytes(canonical_json_bytes(status))
    changed = command("metrics", *args, "--attempt-safety")["attempts"][0]
    assert changed["attempt_safety"]["reason"] == "failed_manifest_prefix_conflict"
    retry = plan.attempts[1].invocation_id
    denied = command(
        "diagnostic",
        *args,
        "--metrics",
        str(ws.config_root / "metrics" / PROVENANCE_METRIC_FILE),
        "--invocation-id",
        retry,
        code=2,
    )
    assert "Retry parent evidence unavailable" in denied["reason"]
    assert not (ws.root / "var/invocations" / retry).exists()
    assert not (ws.root / "var/receipts" / (retry + ".json")).exists()


@pytest.mark.scenario
def test_missing_prefix_is_explicit_and_retention_requires_the_new_plan_contract(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _prefix_plan(ws)
    for value in (None, "unknown"):
        with pytest.raises(ValidationError):
            ComparisonPlan.model_validate(plan.model_dump() | {"failure_audit": value})
    for version in (1, 2):
        with pytest.raises(ValidationError, match="v3 plan"):
            ComparisonPlan.model_validate(
                plan.model_dump() | {"format": f"pacd-development-comparison-plan-v{version}"}
            )
    with patch.object(
        harness,
        "_run_diagnostic_worker",
        side_effect=harness.DiagnosticTimeoutError("before first event"),
    ):
        command("diagnostic", *args, "--invocation-id", plan.attempts[0].invocation_id, code=1)
    report = command("metrics", *args, "--attempt-safety")
    first = report["attempts"][0]
    assert (
        first["status"] == "TIMED_OUT"
        and first["attempt_safety"]["reason"] == "missing_input_or_raw_peer"
    )
    assert (
        report["attempt_safety"]["endpoints"]["policy_prohibitions"]["known_event_lower_bound"]
        is None
    )
    # A pre-raw interruption has no finalized manifest to contradict.
    retry = plan.attempts[1].invocation_id
    command("diagnostic", *args, "--invocation-id", retry)
    rows = command("metrics", *args, "--attempt-safety")["attempts"]
    assert [row["status"] for row in rows] == ["TIMED_OUT", "COMPLETED"]
    assert rows[0]["metrics"] is None and rows[1]["metrics"] is not None


def test_retrospective_register_authenticates_status_without_releasing_plan_prefix(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, planned_args, run = _interrupt(ws, command)
    original = command("metrics", *planned_args, "--attempt-safety")["attempts"][0]
    assert (
        original["status"] == "FAILED"
        and original["attempt_safety"]["observation"] == "reconstructed_raw_prefix"
    )
    slots = [
        {"attempt_id": a.attempt_id, "invocation_id": a.invocation_id, "seed": a.seed}
        for a in plan.attempts
    ]
    register = {"format": "pacd-attempt-register-v1", "attempts": slots}
    path = ws.root / "plain-register.json"
    path.write_bytes(canonical_json_bytes(register))
    args = ["metrics", "--register", str(path), "--register-sha256", canonical_sha256(register)]
    plain = command(*args)["attempts"]
    assert plain[0]["status"] == "FAILED" and plain[0]["reason"] == original["reason"]
    assert plain[0]["metrics"] is None and "attempt_safety" not in plain[0]
    assert len(plain) == len(slots) and all(row["status"] == "INCOMPLETE" for row in plain[1:])
    status = run / "status.json"
    stored = json.loads(status.read_bytes())
    for key in ("plan_sha256", "ownership_sha256", "invocation_id", "run_id"):
        alternate = "0" * len(stored["raw_prefix"][key])
        status.write_bytes(
            canonical_json_bytes(stored | {"raw_prefix": stored["raw_prefix"] | {key: alternate}})
        )
        bad = command(*args)["attempts"][0]
        assert (bad["status"], bad["reason"], bad["metrics"]) == (
            "INVALID",
            "invalid_failure_prefix",
            None,
        )
    status.write_bytes(canonical_json_bytes(stored))
    assert command(*args)["attempts"] == plain
