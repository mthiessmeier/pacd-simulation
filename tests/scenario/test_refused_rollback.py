"""The pinned negative control must retain a refused rollback without completing."""

import hashlib
import json
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import (
    _refresh_integrity_closure,
    _rewrite_raw_events_with_refreshed_closure,
)

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import (
    DIAGNOSTIC_BASELINE_FILES,
    MISSION_RECOVERY_ROLLBACK_FILE,
    REFUSED_ROLLBACK_FILE,
    diagnostic_pair_supported,
)
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.receipts import receipt_path_for
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command
from .test_retry_lineage import _member_hashes

STATIC = "static_review.yaml"
OPTIONS = ("--attempt-safety", "--terminal-evidence", "--execution-outcomes")


def _plan(ws: IsolatedWorkspace) -> tuple[ComparisonPlan, list[str]]:
    commit = git_commit(ws.repo_root)
    attempts: list[dict[str, object]] = []
    for scenario in (REFUSED_ROLLBACK_FILE, MISSION_RECOVERY_ROLLBACK_FILE):
        hashes = harness.validate_diagnostic_configuration_files(
            ws.repo_root, scenario_file=scenario, defender_file=STATIC
        )
        path = ws.config_root / "scenarios" / scenario
        expected = {
            "scenario": path.stem,
            "condition": "static_signal_review_v1",
            "config_sha256": hashes["config_hash"],
            "seed_registry_sha256": hashes["seed_registry_hash"],
            "code_commit": commit,
            "events_sha256": canonical_sha256(harness.load_yaml_config(path)["events"]),
        }
        index = len(attempts) + 1
        attempt = {
            "seed": 424242,
            "comparison_mode": "controlled",
            "attempt_id": f"recovery-{index}",
            "invocation_id": f"{index:032x}",
            "cell_id": path.stem,
            "expected": expected,
        }
        attempts.append(attempt)
        if scenario == REFUSED_ROLLBACK_FILE:
            attempts.append(
                attempt
                | {
                    "attempt_id": "recovery-2",
                    "invocation_id": f"{2:032x}",
                    "retry_of": attempt["attempt_id"],
                }
            )
    plan = ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v3",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "failure_audit": "raw_prefix_v1",
            "attempts": attempts,
        }
    )
    path = ws.root / "recovery-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    return plan, ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]


def _launch(
    ws: IsolatedWorkspace, plan: ComparisonPlan, args: list[str], index: int = 0
) -> list[str]:
    attempt = plan.attempts[index]
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / f"{attempt.expected.scenario}.yaml"),
        "--baseline",
        str(ws.config_root / "defenders" / STATIC),
        *args,
        "--invocation-id",
        attempt.invocation_id,
    ]


def _failure(
    ws: IsolatedWorkspace, command: Command, plan: ComparisonPlan, args: list[str], index: int = 0
) -> Path:
    launched = command(*_launch(ws, plan, args, index), code=1)
    assert launched["status"] == "FAILED" and "rollback_failed" in launched["reason"]
    invocation = plan.attempts[index].invocation_id
    (run,) = ws.output_root.glob("*-" + invocation)
    status = json.loads((run / "status.json").read_bytes())
    assert status["completion_status"] == "FAILED" and status["error_type"] == "RuntimeError"
    assert status["raw_prefix"]["plan_sha256"] == canonical_sha256(plan)
    assert not receipt_path_for(ws.root, invocation).exists()
    assert not (run / "manifest.json").exists()
    assert not (run / "derived/episode_summary.parquet").exists()
    return run


@pytest.mark.scenario
def test_refusal_measures_only_the_terminal_tick_and_preserves_both_failures(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    scenarios = ws.config_root / "scenarios"
    reference = harness.load_yaml_config(scenarios / MISSION_RECOVERY_ROLLBACK_FILE)
    control = harness.load_yaml_config(scenarios / REFUSED_ROLLBACK_FILE)
    assert control == reference | {"name": "diagnostic_mission_recovery_refusal"}
    assert [
        f for f in DIAGNOSTIC_BASELINE_FILES if diagnostic_pair_supported(REFUSED_ROLLBACK_FILE, f)
    ] == [STATIC]
    plan, args = _plan(ws)
    run = _failure(ws, command, plan, args)
    original = _member_hashes(run)
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    assert rows == [
        json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()
    ]
    executed, verified, effect, refused, measured = rows[-5:]
    assert [r["outcome"] for r in rows[-5:]] == [
        "executed",
        "verified",
        "mission_effect",
        "rollback_failed",
        "mission_effect",
    ]
    assert {r["tick"] for r in rows[-5:]} == {6}
    assert {r["entity_id"] for r in rows[-5:]} == {"identity-a"}
    execution = json.loads(executed["payload_json"])
    recovery = json.loads(refused["payload_json"])
    result = recovery["rollback"]
    assert recovery["exact_prestate_restored"] is False
    assert result["disposition"] == "NOT_ROLLED_BACK"
    assert result["reason"] == "scheduled rollback refused by the synthetic diagnostic control"
    assert result["execution_id"] == execution["execution_id"]
    assert result["restored_state_digest"] == execution["state_after_digest"]
    assert execution["state_before_digest"] != execution["state_after_digest"]
    residual = json.loads(measured["payload_json"])
    assert residual == json.loads(effect["payload_json"]) | {"stage": "rollback_residual"}
    assert residual["state_after_digest"] == result["restored_state_digest"]

    read = ["metrics", *args, *OPTIONS]
    report = command(*read)
    assert report["observed_counts"] is None
    first, pending, contrast = report["attempts"]
    assert pending["status"] == contrast["status"] == "INCOMPLETE"
    assert first["status"] == "FAILED" and first["run_id"] == run.name
    assert first["metrics"] is first["metrics_sha256"] is None
    assert first["terminal_evidence"]["completed_measurements_eligible"] is False
    assert first["terminal_evidence"]["raw_chain"]["terminal_marker_observed"] is False
    assert first["attempt_safety"]["counts"]["rollback_failures"] is None
    assert first["attempt_safety"]["prefix_counts"]["rollback_failures"] == 1
    (incident,) = first["attempt_safety"]["events"]
    assert incident["raw_row_sha256"] == canonical_sha256(refused)
    observed = first["execution_outcomes"]
    assert observed["scope"] == "reconstructed_prefix"
    assert observed["whole_episode_execution_count"] is None and "worker_error" not in observed
    assert observed["verification_counts"] == {"verified": 1}
    assert observed["rollback_counts"] == {"failed": 1}
    (dispatch,) = observed["executions"]
    assert dispatch["execution_id"] == execution["execution_id"]
    assert dispatch["verification"]["raw_row_sha256"] == canonical_sha256(verified)
    assert dispatch["rollback"]["raw_row_sha256"] == canonical_sha256(refused)
    assert observed["rollback_residual"] == {
        "sequence": measured["sequence"],
        "tick": 6,
        "raw_row_sha256": canonical_sha256(measured),
        "request_sha256": dispatch["request_sha256"],
        "execution_id": dispatch["execution_id"],
        "dispatch_prestate_sha256": execution["state_before_digest"],
        "residual_state_sha256": execution["state_after_digest"],
        "mission_count": 2,
        "interrupted_mission_count": 1,
        "service_count": 2,
        "unavailable_service_count": 1,
    }
    retry = _failure(ws, command, plan, args, 1)
    assert retry != run
    completed = command(*_launch(ws, plan, args, 2))
    assert command("verify", completed["run_dir"])["valid"]
    final = command(*read)
    first_again, second, ordinary = final["attempts"]
    assert first_again == first and second["status"] == "FAILED"
    assert second["retry_parent_evidence"]["run_id"] == run.name
    assert (
        second["execution_outcomes"]["evidence"]["raw_semantic_sha256"]
        == observed["evidence"]["raw_semantic_sha256"]
    )
    assert ordinary["execution_outcomes"]["rollback_counts"] == {"restored": 1}
    assert "rollback_residual" not in ordinary["execution_outcomes"]
    assert final["completion_fraction"]["value"] == 1 / 3
    assert _member_hashes(run) == original


@pytest.mark.negative
def test_refusal_requires_static_review_and_predeclared_failure_custody(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    launch = _launch(ws, plan, args)
    no_plan = command(*launch[:5], code=2)
    assert "raw_prefix_v1" in no_plan["reason"]
    bad = plan.model_dump(exclude={"failure_audit"})
    path = ws.root / "no-capture.json"
    path.write_bytes(canonical_json_bytes(bad))
    invalid = _launch(ws, plan, ["--plan", str(path), "--plan-sha256", canonical_sha256(bad)])
    assert "raw_prefix_v1" in command(*invalid, code=2)["reason"]
    wrong_pin = _launch(ws, plan, [*args[:-1], "0" * 64])
    command(*wrong_pin, code=2)
    scenario = Path(launch[2])
    alias = shutil.copyfile(scenario, scenario.with_name("other.yaml"))
    alternate = ws.config_root / "defenders/pacd_corroborated_review.yaml"
    policy = ws.config_root / "policies/diagnostic_safety.yaml"
    duplicate = shutil.copyfile(policy, policy.with_name("alias.yaml"))
    for substitute in (
        [*launch[:2], str(alias), *launch[3:]],
        [*launch[:4], str(alternate), *launch[5:]],
        [*launch, "--policy", str(duplicate)],
    ):
        assert "Rollback refusal" in command(*substitute, code=2)["reason"]
    assert not (ws.root / "var/invocations").exists()
    assert not (ws.root / "var/receipts").exists()
    assert not list(ws.output_root.iterdir())


@pytest.mark.negative
def test_control_refuses_changed_scenario_and_policy_before_allocation(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    launch = _launch(ws, plan, args)
    scenario = Path(launch[2])
    policy = ws.config_root / "policies/diagnostic_safety.yaml"
    originals = {path: path.read_bytes() for path in (scenario, policy)}
    for path, old, new in (
        (scenario, b"rollback: true", b"rollback: false"),
        (scenario, b"response: approve", b"response: deny"),
        (scenario, b"delay_ticks: 4", b"delay_ticks: 3"),
        (scenario, b"diagnostic_mission_recovery_refusal", b"other-control"),
        (policy, b"  - isolate_session", b"  - other_action"),
    ):
        assert old in originals[path]
        path.write_bytes(originals[path].replace(old, new))
        rejected = command(*launch, code=2)
        assert "Rollback refusal" in rejected["reason"]
        path.write_bytes(originals[path])
    assert not (ws.root / "var/invocations").exists()
    assert not (ws.root / "var/receipts").exists()
    assert not list(ws.output_root.iterdir())


@pytest.mark.negative
def test_refreshed_completion_cannot_claim_the_refusal_control(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    completed = Path(command(*_launch(ws, plan, args, 2))["run_dir"])
    assert command("verify", str(completed))["valid"]
    copied = ws.root / "var/tmp/false-completion" / completed.name
    shutil.copytree(completed, copied)
    config = json.loads((copied / "canonical_config.json").read_bytes())
    config["scenario"] = harness.load_yaml_config(
        ws.config_root / "scenarios" / REFUSED_ROLLBACK_FILE
    )
    digest = canonical_sha256(config)
    assert digest == plan.attempts[0].expected.config_sha256
    (copied / "canonical_config.json").write_bytes(canonical_json_bytes(config))
    manifest = json.loads((copied / "manifest.json").read_bytes())
    manifest["config_hash_start"] = manifest["config_hash_end"] = digest
    manifest["configuration_hashes"].update(
        aggregate=digest, scenario=canonical_sha256(config["scenario"])
    )
    (copied / "manifest.json").write_bytes(canonical_json_bytes(manifest))
    table = pq.read_table(copied / "raw/events.parquet")
    rows = table.to_pylist()
    for row in rows:
        row["config_hash"] = digest
    _rewrite_raw_events_with_refreshed_closure(copied, rows, schema=table.schema)
    _refresh_integrity_closure(copied, ("canonical_config.json",))
    rejected = command("verify", str(copied), code=1)
    assert not rejected["semantic_content_valid"]
    assert any(
        "Rollback refusal cannot produce a completed episode" in e for e in rejected["errors"]
    )


@pytest.mark.negative
def test_refusal_needs_both_peers_and_the_exact_final_measurement(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    run = _failure(ws, command, plan, args)
    read = ["metrics", *args, *OPTIONS]
    first = command(*read)["attempts"][0]
    assert "rollback_residual" in first["execution_outcomes"]
    status = run / "status.json"
    jsonl = run / "raw/events.jsonl"
    parquet = run / "raw/events.parquet"
    table = pq.read_table(parquet)
    saved = ws.root / "original-refusal"
    shutil.copytree(run, saved)
    for peer in (jsonl, parquet):
        withheld = peer.with_suffix(".withheld")
        peer.rename(withheld)
        try:
            attempt = command(*read)["attempts"][0]
            assert "rollback_residual" not in attempt["execution_outcomes"]
            assert attempt["metrics"] is None
        finally:
            withheld.rename(peer)

    for target, key, value in (
        ("residual", "tick", 7),
        ("residual", "entity_id", "identity-b"),
        ("residual", "action_id", "foreign"),
        ("residual", "run_id", "foreign"),
        ("measurement", "stage", "execution"),
        ("measurement", "request_digest", "0" * 64),
        ("measurement", "state_before_digest", "1" * 64),
        ("measurement", "state_after_digest", "2" * 64),
        ("availability", "available_service_count", 2),
        ("availability", "operational_mission_count", 2),
        ("continuity", "interrupted_mission_count", True),
        ("rollback", "restored_state_digest", "2" * 64),
        ("rollback", "reason", "rollback requires a matching executed reversible action"),
        ("rollback", "disposition", "ROLLED_BACK"),
        ("rollback", "execution_id", "foreign"),
        ("rollback", "action_id", "foreign"),
        ("rollback", "tick", 7),
        ("refusal", "exact_prestate_restored", 0),
        ("refusal", "exact_prestate_restored", True),
        ("prior", "state_after_digest", "2" * 64),
        ("verification", "expected_effect_observed", False),
        ("status", "error_type", "DiagnosticTimeoutError"),
        ("status", "error_type", "ValueError"),
        ("stream", "omit_residual", None),
        ("stream", "append_execution", None),
        ("stream", "exception_only", None),
        ("stream", "peers_disagree", None),
    ):
        rows = table.to_pylist()
        terminal = json.loads((saved / "status.json").read_bytes())
        measurement, refusal, prior, verification = [
            json.loads(row["payload_json"]) for row in rows[-1:-5:-1]
        ]
        targets = {
            "residual": rows[-1],
            "measurement": measurement,
            "availability": measurement["availability_after"],
            "continuity": measurement["mission_continuity"],
            "rollback": refusal["rollback"],
            "refusal": refusal,
            "prior": prior,
            "verification": verification["verification"],
            "status": terminal,
        }
        if target != "stream":
            targets[target][key] = value
        if key == "exception_only":
            refusal = {
                "request_digest": refusal["request_digest"],
                "execution_id": refusal["rollback"]["execution_id"],
                "error_type": "RuntimeError",
                "exact_prestate_restored": False,
            }
        for row, data in zip(
            rows[-1:-5:-1], (measurement, refusal, prior, verification), strict=True
        ):
            row["payload_json"] = canonical_json_bytes(data).decode()
        if key in ("omit_residual", "exception_only"):
            rows.pop()
        elif key == "append_execution":
            rows.append(rows[-5] | {"sequence": len(rows) + 1})
        pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), parquet)
        if key == "peers_disagree":
            rows[-1]["tick"] = 7
        jsonl.write_bytes(b"".join(canonical_json_bytes(row) + b"\n" for row in rows))
        terminal["raw_prefix"].update(
            jsonl_sha256=hashlib.sha256(jsonl.read_bytes()).hexdigest(),
            parquet_sha256=hashlib.sha256(parquet.read_bytes()).hexdigest(),
        )
        status.write_bytes(canonical_json_bytes(terminal))
        changed = command(*read)["attempts"][0]
        assert changed["status"] == ("TIMED_OUT" if value == "DiagnosticTimeoutError" else "FAILED")
        assert changed["metrics"] is None
        assert changed["execution_outcomes"]["scope"] == "unresolved", (target, key)
        assert "rollback_residual" not in changed["execution_outcomes"]
        assert changed["attempt_safety"]["counts"]["rollback_failures"] is None
    # Leave the allocated failure as captured even after the adverse reads.
    for path in (jsonl, parquet, status):
        path.write_bytes((saved / path.relative_to(run)).read_bytes())
    assert command(*read)["attempts"][0] == first
