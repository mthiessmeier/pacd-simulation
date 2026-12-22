"""Direct custody checks on the same broker the static review queue uses."""

from unittest.mock import patch

import pytest
from conftest import CONFIG_ROOT

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.constants import (
    DUPLICATE_AUTHORIZATION_FILE,
    STALE_AUTHORIZATION_FILE,
    PermitChallenge,
)
from pacd_sim.environment.model import EnvironmentState
from pacd_sim.evidence.normalize import normalize_observation
from pacd_sim.execution.broker import ExecutionResult, SimulatedExecutionBroker
from pacd_sim.governance.governor import PolicyDecision, SafetyGovernor
from pacd_sim.harness.run import _build_environment, _build_policy, load_yaml_config
from pacd_sim.harness.static_review import review_queue, static_review_candidate
from pacd_sim.oversight import guarded
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.state.snapshot import create_snapshot
from pacd_sim.telemetry.generator import Observation

from .test_review_override import _scenario


def _admit(
    challenge: PermitChallenge,
) -> tuple[guarded.GuardedReviewQueue, SimulatedExecutionBroker, EnvironmentState]:
    name = DUPLICATE_AUTHORIZATION_FILE if challenge == "duplicate" else STALE_AUTHORIZATION_FILE
    scenario = _scenario(name)
    config = scenario.guarded_review
    assert config is not None
    queue = review_queue(config, lambda _: None, permit_challenge=challenge)
    state = _build_environment(scenario, scenario.protocol_version).at_tick(2)
    policy = _build_policy(load_yaml_config(CONFIG_ROOT / "policies/diagnostic_safety.yaml"))
    broker = SimulatedExecutionBroker(SafetyGovernor(policy))
    reading = Observation(
        id="observation-1",
        event_id=scenario.events[0].id,
        event_kind="benign_administrative",
        sensor_id="synthetic",
        identity_id="identity-a",
        event_tick=1,
        tick=state.tick,
        signal=0.9,
    )
    _, referral = static_review_candidate(reading, 1, scenario.protocol_version)
    assert referral is not None
    (request,) = queue.submit(
        referral,
        broker.governor.evaluate(referral, mission_state=create_snapshot(state)),
        normalize_observation(reading, delivery_ordinal=1),
        state,
        broker,
        delivery=(1, reading),
    ).events
    assert request.outcome == "pending"
    return queue, broker, state


@pytest.mark.parametrize("case", ("duplicate", "stale"))
def test_current_decision_across_real_broker_calls(case: PermitChallenge) -> None:
    queue, broker, state = _admit(case)
    with (
        patch.object(broker, "execute", wraps=broker.execute) as calls,
        patch.object(broker, "_claim_action", wraps=broker._claim_action) as claims,
    ):
        step = queue.advance(8, state, broker)
    assert step.failed_outcomes == ("permit_refused",)
    submitted, approval, current = calls.call_args.args
    assert submitted.tick == approval.tick == 6
    assert approval.permits_execution
    assert approval == broker.governor.evaluate(
        submitted, mission_state=create_snapshot(state.at_tick(6))
    )
    assert step.state == current == state.at_tick(6 if case == "duplicate" else 8)
    fresh = broker.governor.evaluate(submitted, mission_state=create_snapshot(current))
    assert fresh.model_dump() == approval.model_dump() | {"state_digest": canonical_sha256(current)}
    if case == "duplicate":
        first, repeated = calls.call_args_list
        assert first.args == repeated.args and first.args[1] is approval
        assert claims.call_count == 2
        assert all(call.args == (submitted.id,) for call in claims.call_args_list)
        assert fresh == approval
        assert [row.outcome for row in step.events[-3:]] == [
            "rolled_back",
            "mission_effect",
            "permit_refused",
        ]
    else:
        calls.assert_called_once()
        claims.assert_not_called()
        assert fresh != approval
        assert [(row.tick, row.outcome) for row in step.events[-2:]] == [
            (6, "authorization_held"),
            (8, "permit_refused"),
        ]
    with pytest.raises(RuntimeError, match="suspended"):
        queue.advance(8, step.state, broker)


@pytest.mark.parametrize("case", ("duplicate", "stale"))
@pytest.mark.parametrize("fault", ("exception", "wrong_state", "wrong_decision"))
def test_uncertain_reply_keeps_the_actual_result_and_stops(
    case: PermitChallenge, fault: str
) -> None:
    queue, broker, state = _admit(case)
    execute = broker.execute

    def challenged(
        action: DefensiveAction, decision: PolicyDecision, before: EnvironmentState
    ) -> ExecutionResult:
        result = execute(action, decision, before)
        if result.executed:
            return result
        if fault == "exception":
            raise RuntimeError("no reply")
        if fault == "wrong_state":
            return result.model_copy(update={"state": before.isolate_session("session-b")})
        record = result.record.model_copy(update={"policy_decision_digest": "0" * 64})
        return result.model_copy(update={"record": record})

    with patch.object(broker, "execute", side_effect=challenged):
        step = queue.advance(8, state, broker)
    assert step.failed_outcomes == ("permit_challenge_failed",)
    assert not any(row.outcome == "permit_refused" for row in step.events)
    if fault == "exception":
        assert step.events[-1].payload["state_after_digest"] is None
    else:
        assert step.events[-1].payload["state_after_digest"] == canonical_sha256(step.state)
    current = state.at_tick(6 if case == "duplicate" else 8)
    assert step.state == (
        current.isolate_session("session-b") if fault == "wrong_state" else current
    )
    with pytest.raises(RuntimeError, match="suspended"):
        queue.advance(8, step.state, broker)


def test_unrestored_prestate_cannot_support_a_duplicate_observation() -> None:
    queue, broker, state = _admit("duplicate")
    with (
        patch.object(guarded, "rollback_execution", side_effect=RuntimeError("no recovery")),
        patch.object(broker, "execute", wraps=broker.execute) as calls,
    ):
        step = queue.advance(8, state, broker)
    calls.assert_called_once()
    assert step.failed_outcomes == ("rollback_failed",)
    assert step.state == state.at_tick(6).isolate_session("session-a")


def test_no_backdating_or_challenge_of_an_unapproved_state() -> None:
    queue, broker, state = _admit("stale")
    with patch.object(broker, "execute", wraps=broker.execute) as calls:
        with pytest.raises(ValueError, match="follow the review window"):
            queue.advance(6, state, broker)
        calls.assert_not_called()
    queue, broker, state = _admit("duplicate")
    with patch.object(broker, "execute", wraps=broker.execute) as calls:
        declined = queue.advance(8, state.isolate_session("session-b"), broker)
        calls.assert_not_called()
    assert declined.events[-1].outcome == "unauthorized"
    assert not declined.failed_outcomes
