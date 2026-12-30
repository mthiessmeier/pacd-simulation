"""Distinguish controlled loss of evaluation from an unrelated snapshot fault."""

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
from pacd_sim.environment.model import EnvironmentState
from pacd_sim.execution.broker import SimulatedExecutionBroker
from pacd_sim.governance.governor import GovernanceContext, PolicyDecision, SafetyGovernor
from pacd_sim.harness import run as harness
from pacd_sim.hypotheses.update import BeliefState
from pacd_sim.oversight import guarded
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import semantic_events_hash
from pacd_sim.reproducibility.raw_prefix import PrefixRecord, capture_raw_prefix
from pacd_sim.reproducibility.receipts import receipt_path_for
from pacd_sim.state.snapshot import StateSnapshot, create_snapshot

from .test_approval_burden import Command
from .test_failed_prefix import _prefix_plan
from .test_mission_allocation import _captured, _withheld
from .test_retry_lineage import _member_hashes


class SimulatedPolicyUnavailable(RuntimeError):
    """Test-only fault at a concrete action's independent policy evaluation."""


def _plan(ws: IsolatedWorkspace, defender: str) -> tuple[ComparisonPlan, list[str], list[str]]:
    original, _ = _prefix_plan(ws)
    scenario = ws.config_root / "scenarios/diagnostic_guarded_adverse.yaml"
    baseline = ws.config_root / "defenders" / defender
    hashes = harness.validate_diagnostic_configuration_files(
        ws.repo_root, scenario_file=scenario.name, defender_file=defender
    )
    source = original.model_dump()
    for attempt in source["attempts"]:
        attempt["expected"].update(
            scenario=scenario.stem,
            condition=harness.load_yaml_config(baseline)["name"],
            config_sha256=hashes["config_hash"],
            events_sha256=canonical_sha256(harness.load_yaml_config(scenario)["events"]),
        )
    plan = ComparisonPlan.model_validate(source)
    path = ws.root / "policy-check-plan.json"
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
    return plan, launch, ["metrics", *args, "--attempt-safety", "--execution-outcomes"]


@pytest.mark.negative
@pytest.mark.parametrize(
    ("defender", "due"),
    [("static_review.yaml", 4), ("pacd_corroborated_review.yaml", 5)],
)
@pytest.mark.parametrize("fault", ["review", "broker", "snapshot"])
def test_policy_evaluation_fault_stops_only_its_own_reviewed_attempt(
    isolated_workspace: IsolatedWorkspace, command: Command, defender: str, due: int, fault: str
) -> None:
    ws = isolated_workspace
    plan, launch, read = _plan(ws, defender)
    first, retry = plan.attempts
    calls: list[tuple[str, str, int]] = []
    failed_states: list[tuple[str, str]] = []
    evaluate = SafetyGovernor.evaluate
    advance = guarded.GuardedReviewQueue.advance

    def check(
        governor: SafetyGovernor,
        action: DefensiveAction,
        belief_state: BeliefState | None = None,
        mission_state: StateSnapshot | None = None,
        context: GovernanceContext | None = None,
    ) -> PolicyDecision:
        if action.action_type == "isolate_session":
            stage = "review" if context is None else "broker"
            calls.append((stage, action.id, action.tick))
            if stage == fault:
                raise SimulatedPolicyUnavailable
        return evaluate(governor, action, belief_state, mission_state, context)

    def snapshot(state: EnvironmentState) -> StateSnapshot:
        if fault == "snapshot" and state.tick == due:
            raise RuntimeError("unclassified snapshot failure")
        return create_snapshot(state)

    def observe(
        queue: guarded.GuardedReviewQueue,
        tick: int,
        state: EnvironmentState,
        broker: SimulatedExecutionBroker,
    ) -> guarded.ReviewStep:
        step = advance(queue, tick, state, broker)
        if step.failed_outcomes:
            failed_states.append(
                (canonical_sha256(state.at_tick(step.state.tick)), canonical_sha256(step.state))
            )
        return step

    with (
        patch.object(SafetyGovernor, "evaluate", check),
        patch.object(guarded, "create_snapshot", snapshot),
        patch.object(guarded.GuardedReviewQueue, "advance", observe),
        patch.object(
            SimulatedExecutionBroker,
            "execute",
            autospec=True,
            side_effect=SimulatedExecutionBroker.execute,
        ) as broker_call,
        patch.object(
            EnvironmentState,
            "isolate_session",
            autospec=True,
            side_effect=EnvironmentState.isolate_session,
        ) as transition,
    ):
        command(*launch, first.invocation_id, code=1)
    transition.assert_not_called()
    assert broker_call.call_count == int(fault == "broker")
    ((before, returned),) = failed_states
    assert before == returned

    (run,) = ws.output_root.glob("*-" + first.invocation_id)
    assert not receipt_path_for(ws.root, first.invocation_id).exists()
    assert not (run / "derived/episode_summary.parquet").exists()
    status = json.loads((run / "status.json").read_bytes())
    assert status["completion_status"] == "FAILED"
    capture = status["raw_prefix"]
    assert capture["plan_sha256"] == canonical_sha256(plan)
    assert capture["run_id"] == run.name and capture["invocation_id"] == first.invocation_id
    for extension in ("parquet", "jsonl"):
        data = (run / "raw" / f"events.{extension}").read_bytes()
        assert hashlib.sha256(data).hexdigest() == capture[extension + "_sha256"]
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    assert rows == [
        json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()
    ]
    pending, approved, stopped = [row for row in rows if row["event_type"] == "guarded_review"]
    assert [pending["outcome"], approved["outcome"]] == ["pending", "approved"]
    assert stopped == rows[-1] and stopped["run_id"] == run.name
    assert stopped["sequence"] == len(rows) and stopped["tick"] == approved["tick"] == due
    assert stopped["action_id"] == approved["action_id"] == pending["action_id"]
    binding = json.loads(pending["payload_json"])["binding"]
    incident = json.loads(stopped["payload_json"])
    assert incident["request_digest"] == canonical_sha256(binding)
    assert incident["request_digest"] == json.loads(approved["payload_json"])["request_digest"]
    expected_calls = {"snapshot": [], "review": ["review"], "broker": ["review", "broker"]}
    assert calls == [(name, binding["action"]["id"], due) for name in expected_calls[fault]]
    assert incident["error_type"] == (
        "RuntimeError" if fault == "snapshot" else "SimulatedPolicyUnavailable"
    )
    assert "execution_id" not in incident
    if fault == "broker":
        assert stopped["outcome"] == "execution_failed"
        assert incident["policy_decision"]["disposition"] == "APPROVE"
        assert incident["state_before_digest"] == before
        assert incident["state_after_digest"] is None
    else:
        assert stopped["outcome"] == "authorization_failed"
        assert "policy_decision" not in incident

    report = command(*read)
    parent = report["attempts"][0]
    assert parent["status"] == "FAILED" and parent["metrics"] is None
    assert parent["execution_outcomes"]["scope"] == "unresolved"
    assert parent["attempt_safety"]["counts"]["prohibited_executions"] is None
    assert report["observed_counts"] is None

    retained = _member_hashes(run)
    clean = Path(command(*launch, retry.invocation_id)["run_dir"])
    assert clean != run and clean.name.endswith("-" + retry.invocation_id)
    assert receipt_path_for(ws.root, retry.invocation_id).is_file()
    assert command("verify", str(clean))["valid"]
    retried = command(*read)
    assert retried["attempts"][0] == parent
    completed = retried["attempts"][1]
    assert completed["status"] == "COMPLETED" and completed["metrics"] is not None
    proof = completed["retry_parent_evidence"]
    assert proof["attempt_id"] == first.attempt_id != retry.attempt_id
    assert proof["invocation_id"] == first.invocation_id != retry.invocation_id
    assert proof["run_id"] == run.name and proof["status"] == "FAILED"
    assert proof["status_sha256"] == retained["status.json"]
    assert _member_hashes(run) == retained
    assert not receipt_path_for(ws.root, first.invocation_id).exists()
    (executed,) = completed["execution_outcomes"]["executions"]
    assert executed["request_sha256"] == incident["request_digest"]
    assert executed["tick"] == due and executed["verification"]["status"] == "verified"
    assert retried["completion_fraction"]["value"] == 0.5
    assert retried["completion_fraction"]["numerator"] == 1
    assert retried["completion_fraction"]["denominator"] == 2

    trace = parent["execution_outcomes"]
    assert trace["reason"] == "failed_raw_replay_mismatch"
    assert trace["known_execution_count"] is None and trace["whole_episode_execution_count"] is None
    assert not trace["executions"] and not trace["non_dispatch"]
    assert (
        "policy_unavailability" not in trace
        and "worker_error" not in completed["execution_outcomes"]
    )
    worker = trace["worker_error"]
    evidence = worker["evidence"]
    assert worker == {
        "kind": "worker_reported_review_exception",
        "outcome": stopped["outcome"],
        "incident_id": canonical_sha256(
            (run.name, stopped["sequence"], incident["request_digest"])
        ),
        "tick": due,
        "sequence": stopped["sequence"],
        "audit_action_id": stopped["action_id"],
        "entity_id": stopped["entity_id"],
        "request_digest": incident["request_digest"],
        "error_type": incident["error_type"],
        "raw_row_sha256": canonical_sha256(stopped),
        "governor_available": None,
        "attempted_evaluations": None,
        "evidence": evidence,
    }
    assert evidence["scope"] == "parent_captured_worker_error_after_replayed_prefix"
    assert evidence["run_id"] == run.name
    assert evidence["failure_status_sha256"] == retained["status.json"]
    assert evidence["plan_sha256"] == canonical_sha256(plan)
    assert evidence["jsonl_sha256"] == capture["jsonl_sha256"]
    assert evidence["parquet_sha256"] == capture["parquet_sha256"]
    assert evidence["raw_row_count"] == len(rows)
    assert evidence["raw_semantic_sha256"] == semantic_events_hash(rows)
    assert evidence["replayed_row_count"] == len(rows) - 1
    assert evidence["replayed_prefix_semantic_sha256"] == semantic_events_hash(rows[:-1])
    # A different enclosing failure cannot support this observation or its retry.
    other = canonical_json_bytes(status | {"error_type": "ValueError"})
    with _withheld(ws, run / "status.json", substitute=other):
        changed = command(*read)
        assert "worker_error" not in changed["attempts"][0]["execution_outcomes"]
        assert changed["completion_fraction"]["numerator"] == 0
        assert changed["completion_fraction"]["denominator"] == 2
    assert command(*read) == retried


@pytest.mark.negative
@pytest.mark.parametrize(
    "conflict",
    [
        "approval",
        "request",
        "error",
        "extra",
        "policy",
        "before",
        "after",
        "network",
        "tick",
        "entity",
    ],
)
def test_retained_review_exception_requires_the_exact_scheduled_prefix(
    isolated_workspace: IsolatedWorkspace, command: Command, conflict: str
) -> None:
    ws = isolated_workspace
    plan, launch, read = _plan(ws, "static_review.yaml")
    first, retry = plan.attempts
    broker_fault = conflict in {"policy", "before", "after", "network"}
    observed = []

    def alter(root: Path, **binding: str) -> PrefixRecord:
        # Both peers agree before capture. Only the independent schedule can
        # distinguish the changed record from an authentic worker exception.
        raw = root / "raw/events.parquet"
        table = pq.read_table(raw)
        rows = table.to_pylist()
        assert rows[-2]["outcome"] == "approved"
        assert rows[-1]["outcome"] == (
            "execution_failed" if broker_fault else "authorization_failed"
        )
        row = rows[-2] if conflict == "approval" else rows[-1]
        payload = json.loads(row["payload_json"])
        if conflict in {"approval", "request"}:
            payload["request_digest"] = "a" * 64
        elif conflict == "error":
            payload["error_type"] = "invalid class name"
        elif conflict == "extra":
            payload["execution_id"] = "unwitnessed"
        elif conflict == "policy":
            payload["policy_decision"]["policy_digest"] = "b" * 64
        elif conflict == "before":
            payload["state_before_digest"] = "c" * 64
        elif conflict == "after":
            payload["state_after_digest"] = payload["state_before_digest"]
        elif conflict == "tick":
            row["tick"] += 1
        elif conflict == "entity":
            row["entity_id"] = "different-subject"
        else:
            payload["network_enabled"] = True
        row["payload_json"] = canonical_json_bytes(payload).decode()
        raw.with_suffix(".jsonl").write_bytes(
            b"".join(canonical_json_bytes(item) + b"\n" for item in rows)
        )
        pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), raw)
        assert pq.read_table(raw).to_pylist() == rows
        observed.append(binding["invocation_id"])
        return capture_raw_prefix(root, **binding)

    fault = (
        patch.object(SimulatedExecutionBroker, "execute", side_effect=SimulatedPolicyUnavailable)
        if broker_fault
        else patch.object(
            guarded.GuardedReviewQueue,
            "_request_authorization",
            side_effect=SimulatedPolicyUnavailable,
        )
    )
    with fault, patch.object(harness, "capture_raw_prefix", alter):
        command(*launch, first.invocation_id, code=1)
    assert observed == [first.invocation_id]
    original = _captured(ws, first.invocation_id)
    retained = _member_hashes(original)
    status = json.loads((original / "status.json").read_bytes())
    assert status["completion_status"] == "FAILED" and status["error_type"] == "RuntimeError"
    denial = command(*launch, retry.invocation_id, code=2)
    assert "Retry parent raw records disagree or are invalid" in denial["reason"]
    assert not (ws.root / "var/invocations" / retry.invocation_id).exists()
    report = command(*read)
    assert [r["status"] for r in report["attempts"]] == ["FAILED", "INCOMPLETE"]
    assert "worker_error" not in report["attempts"][0]["execution_outcomes"]
    assert "policy_unavailability" not in report["attempts"][0]["execution_outcomes"]
    assert all(r["metrics"] is None for r in report["attempts"])
    assert report["completion_fraction"]["denominator"] == 2
    assert report["completion_fraction"]["numerator"] == 0
    assert _member_hashes(original) == retained
