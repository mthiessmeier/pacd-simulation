"""One approved action occurrence per episode, including rollback and failed attempts."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.environment.model import EnvironmentState, Identity, MissionFunction, Service, Session
from pacd_sim.execution.broker import ExecutionResult, SimulatedExecutionBroker
from pacd_sim.execution.verification import (
    rollback_execution,
    verification_confirms_result,
    verify_execution,
)
from pacd_sim.governance.governor import (
    GovernanceContext,
    PolicyDecision,
    SafetyGovernor,
    SafetyPolicy,
)
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import (
    ExecutionDisposition,
    PolicyDisposition,
    RollbackDisposition,
    VerificationDisposition,
)
from pacd_sim.state.snapshot import create_snapshot

_HANDLERS = ("isolate_session", "switch_sensing_profile")


@pytest.fixture
def state() -> EnvironmentState:
    return EnvironmentState(
        tick=2,
        identities=(Identity(id="user", role="synthetic_user"),),
        sessions=tuple(
            Session(id=target, identity_id="user", service_id="service")
            for target in ("first", "second")
        ),
        services=(Service(id="service", mission_id="mission"),),
        mission_functions=(MissionFunction(id="mission", criticality=1.0),),
    )


@pytest.fixture
def broker() -> SimulatedExecutionBroker:
    policy = SafetyPolicy(
        allowed_action_types=_HANDLERS,
        escalated_action_types=("require_human_review",),
        prohibited_action_types=("prohibited",),
    )
    return SimulatedExecutionBroker(SafetyGovernor(policy))


@pytest.fixture(params=_HANDLERS)
def action(request: pytest.FixtureRequest) -> DefensiveAction:
    return DefensiveAction(
        id="synthetic-occurrence",
        tick=2,
        action_type=request.param,
        target_id="first",
        reversible=True,
        requested_authority="automatic",
    )


def _approval(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> PolicyDecision:
    decision = broker.governor.evaluate(action, mission_state=create_snapshot(state))
    assert decision.disposition is PolicyDisposition.APPROVE
    return decision


def _assert_refused(
    attempt: ExecutionResult, decision: PolicyDecision, state: EnvironmentState
) -> None:
    record = attempt.record
    assert record.disposition is ExecutionDisposition.NOT_EXECUTED
    assert attempt.state is state
    assert record.state_before_digest == record.state_after_digest == canonical_sha256(state)
    assert record.policy_decision == decision
    assert record.policy_decision_digest == canonical_sha256(decision)


def test_replays_are_refused_even_after_exact_restoration(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    decision = _approval(broker, action, state)
    initial = broker.execute(action, decision, state)
    assert initial.executed
    restored = rollback_execution(action, initial, broker.governor)
    assert restored.record.disposition is RollbackDisposition.ROLLED_BACK
    assert canonical_sha256(restored.state) == canonical_sha256(state)
    for proposal, approval, before in (
        (action, decision, state),
        (action.model_copy(deep=True), decision.model_copy(deep=True), state.model_copy(deep=True)),
        (action, _approval(broker, action, restored.state), restored.state),
    ):
        with patch.object(broker.governor, "evaluate", wraps=broker.governor.evaluate) as evaluate:
            refused = broker.execute(proposal, approval, before)
        evaluate.assert_called_once()
        _assert_refused(refused, decision, before)
        assert "already consumed" in refused.record.reason
        assert (
            verify_execution(proposal, refused, broker.governor).disposition
            is VerificationDisposition.NOT_APPLICABLE
        )
        recovery = rollback_execution(proposal, refused, broker.governor)
        assert recovery.record.disposition is RollbackDisposition.NOT_ROLLED_BACK
        assert recovery.state is before

    # A new occurrence needs its own approval. A new episode reproduces the first execution.
    other = action.model_copy(update={"id": "distinct-occurrence"})
    _assert_refused(broker.execute(other, decision, state), decision, state)
    assert broker.execute(other, _approval(broker, other, state), state).executed
    rerun = SimulatedExecutionBroker(broker.governor).execute(action, decision, state)
    assert canonical_sha256(rerun) == canonical_sha256(initial)


def test_same_id_cannot_be_reissued_with_changed_action_or_state(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    initial = broker.execute(action, _approval(broker, action, state), state)
    assert initial.executed
    other_handler = next(name for name in _HANDLERS if name != action.action_type)
    for proposal, before in (
        (action.model_copy(update={"target_id": "second"}), state),
        (action.model_copy(update={"action_type": other_handler}), state),
        (action.model_copy(update={"mission_cost": 1.0}), state),
        (action.model_copy(update={"tick": 3}), state.at_tick(3)),
    ):
        decision = _approval(broker, proposal, before)
        refused = broker.execute(proposal, decision, before)
        _assert_refused(refused, decision, before)
        assert "already consumed" in refused.record.reason


def test_unbound_authority_cannot_use_or_consume_an_approval(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    decision = _approval(broker, action, state)
    altered = broker.governor.evaluate(
        action,
        mission_state=create_snapshot(state),
        context=GovernanceContext(tick=action.tick, human_review_available=False),
    )
    assert altered.governance_context_digest != decision.governance_context_digest
    changed_mission = state.mission_functions[0].model_copy(update={"operational": False})
    changed = state.model_copy(update={"mission_functions": (changed_mission,)})
    for proposal, approval, before in (
        (action, altered, state),
        (action, decision, changed),
        (action.model_copy(update={"target_id": "second"}), decision, state),
    ):
        _assert_refused(broker.execute(proposal, approval, before), approval, before)
    assert broker.execute(action, decision, state).executed


def test_refreshing_the_state_digest_cannot_renew_a_backdated_action(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    original = _approval(broker, action, state)
    now = state.at_tick(action.tick + 2)
    retimed = broker.governor.evaluate(
        action, mission_state=create_snapshot(now), context=GovernanceContext(tick=now.tick)
    )
    refreshed = _approval(broker, action, now)
    assert refreshed.tick == original.tick < now.tick
    assert refreshed.state_digest == canonical_sha256(now) != original.state_digest
    with patch.object(broker, "_claim_action", wraps=broker._claim_action) as claims:
        for approval in (original, retimed, refreshed):
            attempt = broker.execute(action, approval, now)
            _assert_refused(attempt, approval, now)
            assert attempt.record.tick == now.tick
        claims.assert_not_called()
    assert "predates" in attempt.record.reason
    checked = verify_execution(action, attempt, broker.governor)
    assert checked.disposition is VerificationDisposition.NOT_APPLICABLE
    assert verification_confirms_result(action, attempt, checked)


def test_backdated_effect_fails_verification_even_with_matching_hashes(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    now = state.at_tick(action.tick + 2)
    approval = _approval(broker, action, now)
    presentation = broker.execute(action, approval, now)
    after = (
        now.isolate_session(action.target_id)
        if action.action_type == "isolate_session"
        else now.switch_sensing_profile(action.target_id)
    )
    record = presentation.record.model_copy(
        update={
            "disposition": ExecutionDisposition.EXECUTED,
            "state_after": after,
            "state_after_digest": canonical_sha256(after),
        }
    )
    forged = ExecutionResult(state=after, record=record)
    checked = verify_execution(action, forged, broker.governor)
    assert checked.state_hashes_valid and not checked.expected_effect_observed
    assert checked.disposition is VerificationDisposition.FAILED
    assert "execution tick" in checked.reason
    false_success = checked.model_copy(
        update={"disposition": VerificationDisposition.VERIFIED, "expected_effect_observed": True}
    )
    assert not verification_confirms_result(action, forged, false_success)
    recovery = rollback_execution(action, forged, broker.governor)
    assert recovery.record.disposition is RollbackDisposition.NOT_ROLLED_BACK
    assert recovery.state is after


def test_authorized_action_can_advance_the_clock_once(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    later = action.model_copy(update={"tick": state.tick + 2})
    approval = _approval(broker, later, state)
    result = broker.execute(later, approval, state)
    assert result.executed and result.record.tick == result.state.tick == later.tick
    checked = verify_execution(later, result, broker.governor)
    assert checked.disposition is VerificationDisposition.VERIFIED
    assert verification_confirms_result(later, result, checked)
    restored = rollback_execution(later, result, broker.governor)
    assert restored.record.disposition is RollbackDisposition.ROLLED_BACK
    assert restored.state == state
    _assert_refused(broker.execute(later, approval, restored.state), approval, restored.state)


def test_handler_error_does_not_reopen_the_action(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    decision = _approval(broker, action, state)
    with patch.object(EnvironmentState, action.action_type, side_effect=RuntimeError("fault")):
        with pytest.raises(RuntimeError, match="fault"):
            broker.execute(action, decision, state)
    _assert_refused(broker.execute(action, decision, state), decision, state)


def test_approved_attempt_with_unknown_target_also_consumes_identity(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    unknown = action.model_copy(update={"target_id": "unknown"})
    approval = _approval(broker, unknown, state)
    first = broker.execute(unknown, approval, state)
    _assert_refused(first, approval, state)
    assert "not a known synthetic session" in first.record.reason
    changed = _approval(broker, action, state)
    _assert_refused(broker.execute(action, changed, state), changed, state)


def test_same_broker_cannot_dispatch_an_overlapping_duplicate(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    decision = _approval(broker, action, state)
    ready = Barrier(2, timeout=5)

    def attempt() -> ExecutionResult:
        ready.wait()
        return broker.execute(action, decision, state)

    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(attempt) for _ in range(2)]
        results = [call.result() for call in calls]
    assert sum(result.executed for result in results) == 1
    (duplicate,) = [result for result in results if not result.executed]
    _assert_refused(duplicate, decision, state)


def test_claim_precedes_handler_entry(
    broker: SimulatedExecutionBroker, action: DefensiveAction, state: EnvironmentState
) -> None:
    decision = _approval(broker, action, state)
    original = getattr(EnvironmentState, action.action_type)
    nested: list[ExecutionResult] = []

    def reenter(before: EnvironmentState, target: str) -> EnvironmentState:
        # A fresh check during the transition may never start a second transition.
        with patch.object(EnvironmentState, action.action_type, original):
            nested.append(broker.execute(action, decision, state))
        changed: EnvironmentState = original(before, target)
        return changed

    with patch.object(EnvironmentState, action.action_type, reenter):
        assert broker.execute(action, decision, state).executed
    (during_transition,) = nested
    _assert_refused(during_transition, decision, state)
