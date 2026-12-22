"""Distinguish controlled loss of evaluation from an unrelated snapshot fault."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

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
from pacd_sim.reproducibility.receipts import receipt_path_for
from pacd_sim.state.snapshot import StateSnapshot, create_snapshot

from .test_approval_burden import Command
from .test_failed_prefix import _prefix_plan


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

    clean = Path(command(*launch, retry.invocation_id)["run_dir"])
    assert command("verify", str(clean))["valid"]
    retried = command(*read)
    assert retried["attempts"][0] == parent
    completed = retried["attempts"][1]
    assert completed["status"] == "COMPLETED"
    (executed,) = completed["execution_outcomes"]["executions"]
    assert executed["request_sha256"] == incident["request_digest"]
    assert executed["tick"] == due and executed["verification"]["status"] == "verified"
    assert retried["completion_fraction"]["value"] == 0.5
