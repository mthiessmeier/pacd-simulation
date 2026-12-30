"""Separate a worker's reported refusal from independently reconstructed state."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import MISSION_RECOVERY_ROLLBACK_FILE
from pacd_sim.execution import verification
from pacd_sim.execution.broker import ExecutionResult
from pacd_sim.governance.governor import SafetyGovernor
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import semantic_events_hash
from pacd_sim.reproducibility.receipts import receipt_path_for
from pacd_sim.schema import VerificationDisposition, VerificationRecord

from .test_approval_burden import Command
from .test_failed_prefix import _prefix_plan


def _capture(ws: IsolatedWorkspace, command: Command) -> tuple[Path, list[str], list[str]]:
    base, _ = _prefix_plan(ws)
    scenario = ws.config_root / "scenarios" / MISSION_RECOVERY_ROLLBACK_FILE
    baseline = ws.config_root / "defenders/static_review.yaml"
    hashes = harness.validate_diagnostic_configuration_files(
        ws.repo_root, scenario_file=scenario.name, defender_file=baseline.name
    )
    source = base.model_dump()
    for attempt in source["attempts"]:
        attempt["expected"].update(
            scenario=scenario.stem,
            condition=harness.load_yaml_config(baseline)["name"],
            config_sha256=hashes["config_hash"],
            events_sha256=canonical_sha256(harness.load_yaml_config(scenario)["events"]),
        )
    plan = ComparisonPlan.model_validate(source)
    path = ws.root / "rollback-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    launch = [
        "diagnostic",
        "--scenario",
        str(scenario),
        "--baseline",
        str(baseline),
        *args,
        "--invocation-id",
    ]
    check = verification.verify_execution

    def fail_recheck(
        action: DefensiveAction, result: ExecutionResult, governor: SafetyGovernor
    ) -> VerificationRecord:
        original = check(action, result, governor)
        assert original.disposition is VerificationDisposition.VERIFIED
        return original.model_copy(
            update={
                "disposition": VerificationDisposition.FAILED,
                "expected_effect_observed": False,
                "reason": "injected failure of the independent recovery check",
            }
        )

    # The initial verification and measurement run normally. Only the recheck
    # made by the actual rollback implementation receives a failed verdict.
    original, retry = plan.attempts
    with patch.object(verification, "verify_execution", fail_recheck):
        command(*launch, original.invocation_id, code=1)
    (run,) = ws.output_root.glob("*-" + original.invocation_id)
    assert not receipt_path_for(ws.root, original.invocation_id).exists()
    assert not (run / "derived/episode_summary.parquet").exists()
    return run, args, [*launch, retry.invocation_id]


@pytest.mark.reproducibility
def test_worker_refusal_does_not_establish_a_recovery_or_an_episode_total(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    run, args, retry = _capture(isolated_workspace, command)
    raw = pq.read_table(run / "raw/events.parquet").to_pylist()
    assert raw == [
        json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()
    ]
    assert [row["outcome"] for row in raw[-4:]] == [
        "executed",
        "verified",
        "mission_effect",
        "rollback_failed",
    ]
    report = json.loads(raw[-1]["payload_json"])
    assert report["exact_prestate_restored"] is False
    assert report["rollback"]["disposition"] == "NOT_ROLLED_BACK"
    transition = json.loads(raw[-2]["payload_json"])
    assert report["rollback"]["restored_state_digest"] == transition["state_after_digest"]
    assert transition["state_before_digest"] != transition["state_after_digest"]

    base = command("metrics", *args, "--attempt-safety", "--terminal-evidence")
    options = ["--attempt-safety", "--terminal-evidence", "--execution-outcomes"]
    result = command("metrics", *args, *options)
    assert result["observed_counts"] is None and result["completion_fraction"]["numerator"] == 0
    failed, absent = result["attempts"]
    assert failed["status"] == "FAILED" and failed["run_id"] == run.name
    assert failed["metrics"] is None and failed["metrics_sha256"] is None
    assert absent["execution_outcomes"]["scope"] == "unresolved"
    for key in ("attempt_safety", "terminal_evidence"):
        assert failed[key] == base["attempts"][0][key]
    assert failed["attempt_safety"]["counts"]["rollback_failures"] is None
    trace = failed["execution_outcomes"]
    assert trace["scope"] == "replayed_prefix_with_worker_error"
    assert trace["rollback_effect_verified"] is False
    assert trace["whole_episode_execution_count"] is None
    assert trace["verification_counts"] == {"verified": 1}
    assert trace["rollback_counts"] == {"not_observed_in_prefix": 1}
    assert trace["evidence"]["replayed_row_count"] == len(raw) - 1
    assert trace["evidence"]["replayed_prefix_semantic_sha256"] == semantic_events_hash(raw[:-1])
    (dispatch,) = trace["executions"]
    worker = trace["worker_error"]
    assert worker["kind"] == "worker_reported_rollback_refusal"
    assert worker["raw_row_sha256"] == canonical_sha256(raw[-1])
    assert worker["execution_id"] == dispatch["execution_id"]
    assert worker["request_digest"] == dispatch["request_sha256"]
    assert worker["audit_action_id"] == dispatch["audit_action_id"]
    assert worker["rollback"] == report["rollback"]
    assert worker["exact_prestate_restored"] is False
    assert worker["reported_residual_state_sha256"] == transition["state_after_digest"]
    assert trace["pre_recovery_mission_effect"] == {
        "sequence": raw[-2]["sequence"],
        "raw_row_sha256": canonical_sha256(raw[-2]),
        "tick": raw[-2]["tick"],
        "state_before_digest": transition["state_before_digest"],
        "state_after_digest": transition["state_after_digest"],
        "interrupted_mission_count": 1,
        "mission_count": 2,
    }

    command(*retry)
    retried = command("metrics", *args, *options)
    parent, completed = retried["attempts"]
    assert parent == failed
    assert completed["status"] == "COMPLETED"
    assert completed["execution_outcomes"]["rollback_counts"] == {"restored": 1}
    assert retried["completion_fraction"]["value"] == 0.5


@pytest.mark.negative
def test_rehashed_peers_cannot_extend_or_substitute_a_refusal(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    run, args, _ = _capture(isolated_workspace, command)
    read = ["metrics", *args, "--execution-outcomes"]
    original = command(*read)["attempts"][0]["execution_outcomes"]
    assert original["worker_error"]["kind"] == "worker_reported_rollback_refusal"
    status_path = run / "status.json"
    parquet = run / "raw/events.parquet"
    jsonl = run / "raw/events.jsonl"
    raw = pq.read_table(parquet)
    captured = status_path.read_bytes()
    # Keep all original files and change only the test copy of each peer.
    saved = isolated_workspace.root / "original-capture"
    saved.mkdir()
    for path in (parquet, jsonl, status_path):
        (saved / path.name).write_bytes(path.read_bytes())

    for target, key, value in (
        ("row", "entity_id", "other"),
        ("row", "tick", raw.to_pylist()[-1]["tick"] + 1),
        ("row", "run_id", "foreign-run"),
        ("row", "sequence", len(raw) - 1),
        ("prior", "state_after_digest", "1" * 64),
        ("report", "request_digest", "0" * 64),
        ("report", "error_type", "RuntimeError"),
        ("report", "exact_prestate_restored", 0),
        ("report", "exact_prestate_restored", True),
        ("rollback", "execution_id", "foreign"),
        ("rollback", "action_id", "foreign"),
        ("rollback", "id", "foreign"),
        ("rollback", "configuration_version", "other"),
        ("rollback", "source", "other"),
        ("rollback", "schema_version", "other"),
        ("rollback", "tick", True),
        ("rollback", "disposition", "ROLLED_BACK"),
        ("rollback", "restored_state_digest", "2" * 64),
        ("rollback", "reason", "unrecognized"),
        ("rollback", "extra", 0),
        ("status", "error_type", "DiagnosticTimeoutError"),
    ):
        status = json.loads(captured)
        changed = raw.to_pylist()
        report = json.loads(changed[-1]["payload_json"])
        prior = json.loads(changed[-2]["payload_json"])
        targets = {
            "row": changed[-1],
            "prior": prior,
            "report": report,
            "rollback": report["rollback"],
            "status": status,
        }
        targets[target][key] = value
        changed[-1]["payload_json"] = canonical_json_bytes(report).decode()
        changed[-2]["payload_json"] = canonical_json_bytes(prior).decode()
        if key == "sequence":
            # Put the report one stage early while keeping the sequence contiguous.
            changed.pop(-2)
        pq.write_table(pa.Table.from_pylist(changed, schema=raw.schema), parquet)
        jsonl.write_bytes(b"".join(canonical_json_bytes(row) + b"\n" for row in changed))
        status["raw_prefix"].update(
            jsonl_sha256=hashlib.sha256(jsonl.read_bytes()).hexdigest(),
            parquet_sha256=hashlib.sha256(parquet.read_bytes()).hexdigest(),
        )
        status_path.write_bytes(canonical_json_bytes(status))
        altered = command(*read)["attempts"][0]
        assert altered["status"] == ("TIMED_OUT" if target == "status" else "FAILED")
        withheld = altered["execution_outcomes"]
        assert withheld["scope"] == "unresolved", (target, key)
        assert "worker_error" not in withheld and "pre_recovery_mission_effect" not in withheld
        assert withheld["verification_counts"] is None
