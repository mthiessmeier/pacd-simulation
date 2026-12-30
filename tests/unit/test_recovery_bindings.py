"""Challenge execution and recovery records through both simulated handlers."""

from contextlib import nullcontext
from unittest.mock import patch

import pytest

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.environment.model import EnvironmentState, Identity, MissionFunction, Service, Session
from pacd_sim.execution import verification
from pacd_sim.execution.broker import ExecutionResult, SimulatedExecutionBroker
from pacd_sim.execution.verification import RollbackResult, rollback_execution, verify_execution
from pacd_sim.governance.governor import PolicyDecision, SafetyGovernor, SafetyPolicy
from pacd_sim.oversight import guarded
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import RollbackDisposition, VerificationDisposition, VerificationRecord
from pacd_sim.state.snapshot import create_snapshot

from .test_guarded_review import inputs, outcomes, queue

_IDENTITY_FAULTS = [
    {"id": "foreign-record"},
    {"execution_id": "foreign-execution"},
    {"action_id": "foreign-action"},
    {"configuration_version": "foreign-policy"},
    {"schema_version": "foreign-schema"},
    {"source": "foreign"},
    {"tick": True},  # Python equality would treat this as tick one.
]
_VERDICT_FAULTS = [
    *_IDENTITY_FAULTS,
    {"state_hashes_valid": False},
    {"expected_effect_observed": False},
    {"state_hashes_valid": 1},
    {"expected_effect_observed": 1},
]


@pytest.fixture
def state() -> EnvironmentState:
    return EnvironmentState(
        tick=1,
        identities=(Identity(id="user", role="synthetic_user"),),
        sessions=(Session(id="session", identity_id="user", service_id="service"),),
        services=(Service(id="service", mission_id="mission"),),
        mission_functions=(MissionFunction(id="mission", criticality=1.0),),
    )


@pytest.fixture
def broker() -> SimulatedExecutionBroker:
    return SimulatedExecutionBroker(
        SafetyGovernor(
            SafetyPolicy(
                allowed_action_types=("isolate_session", "switch_sensing_profile"),
                escalated_action_types=("require_human_review",),
                prohibited_action_types=(),
            )
        )
    )


@pytest.fixture(params=[None, 0.25], ids=["isolate", "sensing"])
def cost(request: pytest.FixtureRequest) -> float | None:
    value: float | None = request.param
    return value


def _dispatch(
    state: EnvironmentState, broker: SimulatedExecutionBroker, cost: float | None
) -> tuple[DefensiveAction, ExecutionResult]:
    referral, _, _ = inputs(state, broker)
    action = (
        guarded.reviewed_isolation(referral, "session", state.tick)
        if cost is None
        else guarded.reviewed_sensing_switch(referral, "session", state.tick, cost)
    )
    decision = broker.governor.evaluate(action, mission_state=create_snapshot(state))
    result = broker.execute(action, decision, state)
    assert result.executed
    return action, result


@pytest.mark.parametrize(
    "change",
    [{"id": "foreign"}, {"schema_version": "foreign"}, {"source": "foreign"}, {"tick": True}],
)
def test_valid_effect_does_not_repair_an_unbound_execution(
    state: EnvironmentState,
    broker: SimulatedExecutionBroker,
    cost: float | None,
    change: dict[str, object],
) -> None:
    action, result = _dispatch(state, broker, cost)
    altered = result.model_copy(update={"record": result.record.model_copy(update=change)})
    checked = verify_execution(action, altered, broker.governor)
    assert checked.state_hashes_valid
    assert checked.disposition is VerificationDisposition.FAILED
    assert not checked.expected_effect_observed
    recovery = rollback_execution(action, altered, broker.governor)
    assert recovery.record.disposition is RollbackDisposition.NOT_ROLLED_BACK
    assert recovery.state is result.state


def test_substituted_policy_decision_cannot_retime_failed_records(
    state: EnvironmentState, broker: SimulatedExecutionBroker, cost: float | None
) -> None:
    action, result = _dispatch(state, broker, cost)
    decision = result.record.policy_decision.model_copy(update={"tick": 99})
    record = result.record.model_copy(update={"policy_decision": decision})
    altered = result.model_copy(update={"record": record})
    checked = verify_execution(action, altered, broker.governor)
    recovery = rollback_execution(action, altered, broker.governor)
    assert checked.disposition is VerificationDisposition.FAILED
    assert recovery.record.disposition is RollbackDisposition.NOT_ROLLED_BACK
    assert checked.tick == recovery.record.tick == state.tick
    assert recovery.state is result.state


def test_copied_untyped_refusal_cannot_be_verified_as_a_clean_noop(
    state: EnvironmentState, broker: SimulatedExecutionBroker, cost: float | None
) -> None:
    action, first = _dispatch(state, broker, cost)
    refusal = broker.execute(action, first.record.policy_decision, state)
    assert not refusal.executed
    altered = refusal.model_copy(
        update={"record": refusal.record.model_copy(update={"disposition": "NOT_EXECUTED"})}
    )
    checked = verify_execution(action, altered, broker.governor)
    assert checked.disposition is VerificationDisposition.FAILED
    assert checked.state_hashes_valid


@pytest.mark.parametrize("change", _VERDICT_FAULTS)
def test_rollback_requires_the_complete_bound_verdict(
    state: EnvironmentState,
    broker: SimulatedExecutionBroker,
    cost: float | None,
    change: dict[str, object],
) -> None:
    action, result = _dispatch(state, broker, cost)
    actual = verify_execution(action, result, broker.governor)
    assert actual.disposition is VerificationDisposition.VERIFIED
    with patch.object(
        verification, "verify_execution", return_value=actual.model_copy(update=change)
    ):
        recovery = rollback_execution(action, result, broker.governor)
    assert recovery.record.disposition is RollbackDisposition.NOT_ROLLED_BACK
    assert recovery.state is result.state
    assert recovery.record.restored_state_digest == canonical_sha256(result.state)


def _two_pending(
    state: EnvironmentState, broker: SimulatedExecutionBroker, cost: float | None
) -> guarded.GuardedReviewQueue:
    review = queue(delay=0, rollback=True, capacity=2)
    for suffix in ("a", "b"):
        submitted = review.submit(*inputs(state, broker, suffix), state, broker, sensing_cost=cost)
        assert outcomes(submitted) == ["pending"]
    return review


@pytest.mark.parametrize("change", [{"id": "other"}, {"disposition": "EXECUTED"}])
def test_unbound_execution_preserves_actual_residual_and_suspends_dispatch(
    state: EnvironmentState,
    broker: SimulatedExecutionBroker,
    cost: float | None,
    change: dict[str, object],
) -> None:
    review = _two_pending(state, broker, cost)
    execute = broker.execute

    def changed_record(
        action: DefensiveAction, decision: PolicyDecision, before: EnvironmentState
    ) -> ExecutionResult:
        result = execute(action, decision, before)
        return result.model_copy(update={"record": result.record.model_copy(update=change)})

    with patch.object(broker, "execute", changed_record):
        step = review.advance(9, state, broker)
    attempted = "executed" if "id" in change else "execution_failed"
    assert outcomes(step) == ["approved", attempted, "verification_failed", "rollback_failed"]
    assert all(event.action_id == "review-a" for event in step.events)
    actual = canonical_sha256(step.state)
    assert actual != canonical_sha256(state)
    assert step.events[1].payload["state_after_digest"] == actual
    record = step.events[-1].payload["rollback"]
    assert isinstance(record, dict) and record["restored_state_digest"] == actual
    assert step.events[-1].payload["exact_prestate_restored"] is False
    with pytest.raises(RuntimeError, match="suspended"):
        review.advance(9, step.state, broker)


@pytest.mark.parametrize(
    ("stage", "change"),
    [("verification", fault) for fault in _VERDICT_FAULTS]
    + [("rollback", fault) for fault in _IDENTITY_FAULTS],
)
def test_foreign_stage_or_contradictory_checks_cannot_release_success(
    state: EnvironmentState,
    broker: SimulatedExecutionBroker,
    cost: float | None,
    stage: str,
    change: dict[str, object],
) -> None:
    review = _two_pending(state, broker, cost)

    def bad_verdict(
        action: DefensiveAction, result: ExecutionResult, governor: SafetyGovernor
    ) -> VerificationRecord:
        return verify_execution(action, result, governor).model_copy(update=change)

    def bad_recovery(
        action: DefensiveAction, result: ExecutionResult, governor: SafetyGovernor
    ) -> RollbackResult:
        recovery = rollback_execution(action, result, governor)
        return recovery.model_copy(update={"record": recovery.record.model_copy(update=change)})

    injected = (
        patch.object(guarded, "verify_execution", bad_verdict)
        if stage == "verification"
        else patch.object(guarded, "rollback_execution", bad_recovery)
    )
    # The serializer warns about integer replacements of boolean checks.
    invalid_type = any(type(v) is int for v in change.values())
    warning = (
        pytest.warns(UserWarning, match="Pydantic serializer") if invalid_type else nullcontext()
    )
    with injected, warning:
        step = review.advance(9, state, broker)
    assert all(event.action_id == "review-a" and event.tick == 1 for event in step.events)
    failed = next(event for event in step.events if event.outcome == stage + "_failed")
    retained = failed.payload[stage]
    assert isinstance(retained, dict)
    assert canonical_sha256({key: retained[key] for key in change}) == canonical_sha256(change)
    if stage == "verification":
        # The real recovery independently rechecks the execution despite the bad first verdict.
        assert outcomes(step) == ["approved", "executed", "verification_failed", "rolled_back"]
    else:
        assert outcomes(step) == [
            "approved",
            "executed",
            "verified",
            "mission_effect",
            "rollback_failed",
        ]
        assert step.events[-1].payload["exact_prestate_restored"] is False
    assert canonical_sha256(step.state) == canonical_sha256(state)
    with pytest.raises(RuntimeError, match="suspended"):
        review.advance(9, step.state, broker)
