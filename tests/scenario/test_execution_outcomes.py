"""Verify simulated execution and rollback observations in complete and interrupted runs."""

import hashlib
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.audit.writer import AuditWriter
from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import MISSION_RECOVERY_ROLLBACK_FILE
from pacd_sim.harness import run as harness
from pacd_sim.oversight import guarded
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_failed_prefix import _prefix_plan


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("scenario", "baseline", "rollback", "non_dispatch"),
    [
        ("diagnostic_identity_smoke.yaml", "diagnostic_baseline.yaml", "not_requested", 2),
        ("diagnostic_review_override_retain.yaml", "static_review.yaml", "not_requested", 2),
        (MISSION_RECOVERY_ROLLBACK_FILE, "static_review.yaml", "restored", 2),
        ("diagnostic_review_override_veto.yaml", "static_review.yaml", None, 2),
    ],
)
def test_join_independent_outcomes(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    baseline: str,
    rollback: str | None,
    non_dispatch: int,
) -> None:
    ws = isolated_workspace
    root = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / scenario),
            "--baseline",
            str(ws.config_root / "defenders" / baseline),
        )["run_dir"]
    )
    previous = command("metrics", str(root))
    result = command("metrics", str(root), "--execution-outcomes")
    measures = result["metrics"]
    assert result["metrics_sha256"] == canonical_sha256(measures)
    found = measures.pop("execution_outcomes")
    assert measures == previous["metrics"]
    raw = pq.read_table(root / "raw/events.parquet").to_pylist()
    assert found["evidence"]["raw_row_count"] == len(raw)
    assert found["scope"] == "reconstructed_episode"
    assert (
        found["whole_episode_execution_count"]
        == found["known_execution_count"]
        == int(bool(rollback))
    )
    assert len(found["non_dispatch"]) == non_dispatch
    for excluded in found["non_dispatch"]:
        event = raw[excluded["sequence"] - 1]
        assert event["outcome"] == excluded["outcome"]
        assert canonical_sha256(event) == excluded["raw_row_sha256"]
    if rollback is None:
        assert (
            not found["executions"]
            and found["verification_counts"] == found["rollback_counts"] == {}
        )
        return
    (execution,) = found["executions"]
    original = raw[execution["sequence"] - 1]
    dispatched = json.loads(original["payload_json"])
    assert canonical_sha256(original) == execution["raw_row_sha256"]
    assert execution["execution_id"] == dispatched["execution_id"]
    verification = raw[execution["verification"]["sequence"] - 1]
    data = json.loads(verification["payload_json"])
    assert data.get("verification", data)["execution_id"] == execution["execution_id"]
    assert canonical_sha256(verification) == execution["verification"]["raw_row_sha256"]
    assert execution["verification"]["status"] == "verified"
    assert found["verification_counts"] == {"verified": 1} and found["rollback_counts"] == {
        rollback: 1
    }
    if rollback == "restored":
        restored = raw[execution["rollback"]["sequence"] - 1]
        data = json.loads(restored["payload_json"])
        assert execution["request_sha256"] == data["request_digest"]
        assert data["rollback"]["action_id"] == execution["governed_action_id"]
        assert data["rollback"]["restored_state_digest"] == dispatched["state_before_digest"]


@pytest.mark.reproducibility
def test_interrupted_and_unallocated_are_distinct(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _prefix_plan(ws)
    register = {
        "format": "pacd-attempt-register-v1",
        "attempts": [
            {"attempt_id": a.attempt_id, "invocation_id": a.invocation_id, "seed": a.seed}
            for a in plan.attempts
        ],
    }
    register_path = ws.root / "outcomes-register.json"
    register_path.write_bytes(canonical_json_bytes(register))
    for options in ([], ["--register-sha256", canonical_sha256(register)]):
        command(
            "metrics", "--register", str(register_path), *options, "--execution-outcomes", code=2
        )
    command("metrics", "--plan", args[1], "--execution-outcomes", code=2)
    original = AuditWriter.emit

    def stop(writer: AuditWriter, event_type: str, **kwargs: Any) -> dict[str, object]:
        row = original(writer, event_type, **kwargs)
        if event_type == "simulated_execution":
            raise RuntimeError("interrupted before independent verification")
        return row

    with patch.object(AuditWriter, "emit", stop):
        command("diagnostic", *args, "--invocation-id", plan.attempts[0].invocation_id, code=1)
    before = command("metrics", *args, "--attempt-safety")
    output = command("metrics", *args, "--attempt-safety", "--execution-outcomes")
    failed, absent = output["attempts"]
    trace = failed["execution_outcomes"]
    assert (
        failed["status"] == "FAILED"
        and failed["attempt_safety"] == before["attempts"][0]["attempt_safety"]
    )
    assert trace["scope"] == "reconstructed_prefix" and trace["known_execution_count"] == 1
    assert trace["whole_episode_execution_count"] is None
    (occurrence,) = trace["executions"]
    assert occurrence["verification"] == {"status": "not_observed_in_prefix"}
    assert trace["evidence"]["raw_row_count"] == occurrence["sequence"]
    assert absent["execution_outcomes"]["known_execution_count"] is None
    assert absent["execution_outcomes"]["scope"] == "unresolved"
    run = ws.output_root / failed["run_id"]
    (run / "raw/events.parquet").unlink()
    damaged = command("metrics", *args, "--execution-outcomes")["attempts"][0]["execution_outcomes"]
    assert damaged["scope"] == "unresolved" and damaged["verification_counts"] is None


@pytest.mark.reproducibility
@pytest.mark.parametrize("last_stage", ["verified", "rolled_back", "worker_error"])
def test_guarded_rollback_in_authenticated_prefix(
    isolated_workspace: IsolatedWorkspace, command: Command, last_stage: str
) -> None:
    ws = isolated_workspace
    original_plan, _ = _prefix_plan(ws)
    scenario = ws.config_root / "scenarios" / MISSION_RECOVERY_ROLLBACK_FILE
    baseline = ws.config_root / "defenders/static_review.yaml"
    hashes = harness.validate_diagnostic_configuration_files(
        ws.repo_root, scenario_file=scenario.name, defender_file=baseline.name
    )
    config = harness.load_yaml_config(scenario)
    source = original_plan.model_dump()
    for attempt in source["attempts"]:
        attempt["expected"].update(
            scenario=scenario.stem,
            condition=harness.load_yaml_config(baseline)["name"],
            config_sha256=hashes["config_hash"],
            events_sha256=canonical_sha256(config["events"]),
        )
    plan = ComparisonPlan.model_validate(source)
    path = ws.root / "guarded-prefix.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    original = AuditWriter.emit

    def stop(writer: AuditWriter, event_type: str, **kwargs: Any) -> dict[str, object]:
        row = original(writer, event_type, **kwargs)
        if event_type == "guarded_review" and row["outcome"] == last_stage:
            raise RuntimeError("controlled interruption after an observed stage")
        return row

    boundary = (
        patch.object(guarded, "rollback_execution", side_effect=RuntimeError("controlled failure"))
        if last_stage == "worker_error"
        else patch.object(AuditWriter, "emit", stop)
    )
    with boundary:
        command(
            "diagnostic",
            "--scenario",
            str(scenario),
            "--baseline",
            str(baseline),
            *args,
            "--invocation-id",
            plan.attempts[0].invocation_id,
            code=1,
        )
    row = command("metrics", *args, "--execution-outcomes", "--attempt-safety")["attempts"][0]
    found = row["execution_outcomes"]
    assert row["status"] == "FAILED" and row["metrics"] is None
    if last_stage == "worker_error":
        assert found["scope"] == "replayed_prefix_with_worker_error"
        assert found["whole_episode_execution_count"] is None
        assert found["verification_counts"] == {"verified": 1}
        assert found["rollback_counts"] == {"not_observed_in_prefix": 1}
        assert not found["rollback_effect_verified"]
        assert (
            row["attempt_safety"]
            == command("metrics", *args, "--attempt-safety")["attempts"][0]["attempt_safety"]
        )
        assert row["attempt_safety"]["counts"]["rollback_failures"] is None
        observed = found["worker_error"]
        assert observed["error_type"] == "RuntimeError"
        assert observed["execution_id"] == found["executions"][0]["execution_id"]
        run = ws.output_root / row["run_id"]
        raw = pq.read_table(run / "raw/events.parquet")
        assert observed["raw_row_sha256"] == canonical_sha256(raw.to_pylist()[-1])
        assert found["evidence"]["replayed_row_count"] == len(raw) - 1
        for fault in (
            "foreign_request",
            "prior_semantics",
            "false_restore",
            "foreign_time",
            "wrong_error_type",
        ):
            altered = raw.to_pylist()
            event = altered[-2 if fault == "prior_semantics" else -1]
            data = json.loads(event["payload_json"])
            if fault == "foreign_time":
                event["tick"] += 1
            elif fault == "wrong_error_type":
                data["error_type"] = ["RuntimeError"]
            elif fault == "false_restore":
                data["exact_prestate_restored"] = 0
            else:
                data["request_digest"] = "9" * 64
            event["payload_json"] = canonical_json_bytes(data).decode()
            pq_path = run / "raw/events.parquet"
            json_path = run / "raw/events.jsonl"
            pq.write_table(pa.Table.from_pylist(altered, schema=raw.schema), pq_path)
            json_path.write_bytes(b"".join(canonical_json_bytes(r) + b"\n" for r in altered))
            status_path = run / "status.json"
            status = json.loads(status_path.read_bytes())
            status["raw_prefix"].update(
                jsonl_sha256=hashlib.sha256(json_path.read_bytes()).hexdigest(),
                parquet_sha256=hashlib.sha256(pq_path.read_bytes()).hexdigest(),
            )
            status_path.write_bytes(canonical_json_bytes(status))
            rejected = command("metrics", *args, "--execution-outcomes")["attempts"][0][
                "execution_outcomes"
            ]
            assert rejected["scope"] == "unresolved" and "worker_error" not in rejected
        return
    assert (
        found["scope"] == "reconstructed_prefix" and found["whole_episode_execution_count"] is None
    )
    assert found["verification_counts"] == {"verified": 1}
    assert found["rollback_counts"] == {
        "restored" if last_stage == "rolled_back" else "not_observed_in_prefix": 1
    }
