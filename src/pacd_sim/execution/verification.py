"""Independent verification and rollback for simulated execution records."""

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.environment.model import EnvironmentState, Session
from pacd_sim.execution.broker import ExecutionRecord, ExecutionResult
from pacd_sim.governance.governor import GovernanceContext, SafetyGovernor
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import (
    ExecutionDisposition,
    PolicyDisposition,
    RollbackDisposition,
    StrictFrozenModel,
    VerificationDisposition,
)
from pacd_sim.schema import (
    RollbackRecord as RollbackRecord,
)
from pacd_sim.schema import (
    VerificationRecord as VerificationRecord,
)
from pacd_sim.state.snapshot import create_snapshot

SCHEDULED_REFUSAL_REASON = "scheduled rollback refused by the synthetic diagnostic control"


class RollbackResult(StrictFrozenModel):
    """Rollback record plus the resulting immutable state."""

    state: EnvironmentState
    record: RollbackRecord


def _valid_execution_tick(action: DefensiveAction, record: ExecutionRecord) -> bool:
    if type(record.tick) is not int:
        return False
    if record.executed:
        return record.state_before.tick <= record.tick == action.tick == record.policy_decision.tick
    # A stale presentation can be recorded later than its original authorization.
    return record.tick == max(record.state_before.tick, action.tick, record.policy_decision.tick)


def _result_tick(action: DefensiveAction, record: ExecutionRecord) -> int:
    # Preserve the recorded time even when the retained decision is untrusted.
    # A malformed execution tick can only produce failure records.
    if type(record.tick) is int and record.tick >= 0:
        return record.tick
    return max(record.state_before.tick, action.tick)


def stage_matches_execution(
    action: DefensiveAction,
    record: ExecutionRecord,
    stage: VerificationRecord | RollbackRecord,
) -> bool:
    """Bind the returned stage to the concrete execution before accepting its claims."""
    name = "verification" if isinstance(stage, VerificationRecord) else "rollback"
    return (
        stage.id == f"{name}-{record.id}"
        and stage.execution_id == record.id == f"execution-{action.id}"
        and stage.action_id == record.action_id == action.id
        and stage.source == record.source == "synthetic"
        and stage.schema_version == record.schema_version == action.schema_version
        and stage.configuration_version == record.configuration_version
        and record.configuration_version == record.policy_decision.policy_version
        and type(stage.tick) is int
        and stage.tick == record.tick
        and _valid_execution_tick(action, record)
    )


def verification_confirms_result(
    action: DefensiveAction, result: ExecutionResult, verification: VerificationRecord
) -> bool:
    """Require explicit checks for a verified transition or a clean refusal."""
    expected = (
        VerificationDisposition.VERIFIED
        if result.executed
        else VerificationDisposition.NOT_APPLICABLE
    )
    return (
        verification.disposition is expected
        and verification.state_hashes_valid is True
        and verification.expected_effect_observed is result.executed
        and stage_matches_execution(action, result.record, verification)
    )


def _binding_error(
    action: DefensiveAction,
    result: ExecutionResult,
    governor: SafetyGovernor,
) -> str | None:
    record = result.record
    decision = record.policy_decision
    expected_decision = governor.evaluate(
        action,
        mission_state=create_snapshot(record.state_before),
        context=GovernanceContext(
            tick=action.tick,
            schema_version=action.schema_version,
            configuration_version=action.configuration_version,
        ),
    )
    if record.action_id != action.id:
        return "execution record action ID does not match the candidate action"
    if record.id != f"execution-{action.id}":
        return "execution ID does not identify the candidate action"
    if record.schema_version != action.schema_version or record.source != "synthetic":
        return "execution schema or source does not match the synthetic action"
    if not record.executed and record.disposition is not ExecutionDisposition.NOT_EXECUTED:
        return "execution record lacks a typed disposition"
    if record.action_type != action.action_type:
        return "execution record action type does not match the candidate action"
    if record.target_id != action.target_id:
        return "execution record target does not match the candidate action"
    if record.authorized_action_digest != canonical_sha256(action):
        return "execution authorization digest does not match the candidate action"
    if record.action_configuration_version != action.configuration_version:
        return "execution record configuration does not match the candidate action"
    if canonical_sha256(decision) != record.policy_decision_digest:
        return "retained policy decision digest is invalid"
    if record.policy_decision_digest != canonical_sha256(expected_decision):
        return "retained policy decision is not a fresh trusted-governor authorization"
    if decision.id != record.policy_decision_id:
        return "execution record policy decision ID is invalid"
    if decision.action_id != action.id or decision.action_type != action.action_type:
        return "retained policy decision does not match the candidate action"
    if decision.target_id != action.target_id:
        return "retained policy decision target does not match the candidate action"
    if decision.action_digest != record.authorized_action_digest:
        return "retained policy decision action digest is inconsistent"
    if decision.policy_digest != record.policy_digest:
        return "execution record policy digest is inconsistent"
    if decision.state_digest != record.authorized_state_digest:
        return "execution record state authorization is inconsistent"
    if record.authorized_state_digest != record.state_before_digest:
        return "execution authorization does not bind the complete before-state"
    if (
        record.configuration_version != decision.policy_version
        or decision.configuration_version != decision.policy_version
    ):
        return "execution record policy version is inconsistent"
    if decision.schema_version != action.schema_version:
        return "policy decision schema does not match the candidate action"
    if record.executed and decision.disposition is not PolicyDisposition.APPROVE:
        return "executed transition lacks an APPROVE policy decision"
    if not _valid_execution_tick(action, record):
        return "execution tick is not bound to the action, decision, and before-state"
    states = (record.state_before, record.state_after, result.state)
    if any(state.configuration_version != action.configuration_version for state in states):
        return "execution state configuration does not match the candidate action"
    if any(state.schema_version != action.schema_version for state in states):
        return "execution state schema does not match the candidate action"
    return None


def _hashes_valid(result: ExecutionResult) -> bool:
    record = result.record
    return (
        canonical_sha256(record.state_before) == record.state_before_digest
        and canonical_sha256(record.state_after) == record.state_after_digest
        and canonical_sha256(result.state) == record.state_after_digest
    )


def _active_target(before: EnvironmentState, target_id: str, tick: int) -> Session:
    target = before.get_session(target_id)
    if target is None or not target.active or target.isolated:
        raise ValueError("expected transition requires an active, unisolated session")
    if type(tick) is not int or tick < before.tick:
        raise ValueError("expected transition requires a nondecreasing simulation tick")
    return target


def _expected_state(before: EnvironmentState, replacement: Session, tick: int) -> EnvironmentState:
    sessions = tuple(
        replacement if session.id == replacement.id else session for session in before.sessions
    )
    return before.model_copy(update={"tick": tick, "sessions": sessions})


def expected_isolation(before: EnvironmentState, target_id: str, tick: int) -> EnvironmentState:
    """Project the isolation contract without calling the broker's transition primitives."""
    target = _active_target(before, target_id, tick)
    return _expected_state(
        before, target.model_copy(update={"active": False, "isolated": True}), tick
    )


def expected_sensing_profile(
    before: EnvironmentState, target_id: str, tick: int
) -> EnvironmentState:
    """Independently project a default-to-alternate switch with all other fields preserved."""
    target = _active_target(before, target_id, tick)
    if target.sensing_profile != "default":
        raise ValueError("expected sensing switch requires the default profile")
    return _expected_state(before, target.model_copy(update={"sensing_profile": "alternate"}), tick)


def verify_execution(
    action: DefensiveAction,
    result: ExecutionResult,
    governor: SafetyGovernor,
) -> VerificationRecord:
    """Verify hashes and expected effects without trusting the proposing defender."""

    record = result.record
    hashes_valid = _hashes_valid(result)
    binding_error = _binding_error(action, result, governor)
    if binding_error is not None:
        disposition = VerificationDisposition.FAILED
        effect_observed = False
        reason = binding_error
    elif not hashes_valid:
        disposition = VerificationDisposition.FAILED
        effect_observed = False
        reason = "execution before/after state hashes did not validate"
    elif not record.executed:
        # Both retained states and the returned state already matched their canonical digests.
        unchanged = record.state_before_digest == record.state_after_digest
        if unchanged:
            disposition = VerificationDisposition.NOT_APPLICABLE
            effect_observed = False
            reason = "matching action was not executed and state remained unchanged"
        else:
            disposition = VerificationDisposition.FAILED
            effect_observed = False
            reason = "nonexecuted record contains an unauthorized state transition"
    elif action.action_type in {"isolate_session", "switch_sensing_profile"}:
        if action.action_type == "isolate_session":
            project = expected_isolation
            effect = "isolation"
        else:
            project = expected_sensing_profile
            effect = "sensing profile"
        try:
            expected_after = project(record.state_before, action.target_id, record.tick)
        except ValueError:
            effect_observed = False
        else:
            effect_observed = record.state_after_digest == canonical_sha256(expected_after)
        disposition = (
            VerificationDisposition.VERIFIED
            if hashes_valid and effect_observed
            else VerificationDisposition.FAILED
        )
        reason = (
            f"expected synthetic {effect} transition observed"
            if disposition is VerificationDisposition.VERIFIED
            else f"synthetic {effect} transition or state hashes did not verify"
        )
    else:
        disposition = VerificationDisposition.FAILED
        effect_observed = False
        reason = "verification rule is unavailable for this action type"
    return VerificationRecord(
        id=f"verification-{record.id}",
        tick=_result_tick(action, record),
        configuration_version=record.configuration_version,
        execution_id=record.id,
        action_id=action.id,
        disposition=disposition,
        state_hashes_valid=hashes_valid,
        expected_effect_observed=effect_observed,
        reason=reason,
    )


def rollback_execution(
    action: DefensiveAction,
    result: ExecutionResult,
    governor: SafetyGovernor,
    *,
    refusal_control: bool = False,
) -> RollbackResult:
    """Restore the exact retained prior state only for an executed reversible action."""

    record = result.record
    verification = verify_execution(action, result, governor)
    can_restore = (
        record.executed
        and action.reversible
        and verification_confirms_result(action, result, verification)
    )
    # The diagnostic can only withhold an independently eligible restoration.
    # Ineligible records keep the ordinary refusal and never acquire this reason.
    if can_restore and refusal_control is True and action.action_type == "isolate_session":
        state = result.state
        disposition = RollbackDisposition.NOT_ROLLED_BACK
        reason = SCHEDULED_REFUSAL_REASON
    elif can_restore:
        state = record.state_before
        disposition = RollbackDisposition.ROLLED_BACK
        reason = "restored exact prior immutable synthetic state"
    else:
        state = result.state
        disposition = RollbackDisposition.NOT_ROLLED_BACK
        reason = "rollback requires a matching executed reversible action"
    rollback = RollbackRecord(
        id=f"rollback-{record.id}",
        tick=_result_tick(action, record),
        configuration_version=record.configuration_version,
        execution_id=record.id,
        action_id=action.id,
        disposition=disposition,
        restored_state_digest=canonical_sha256(state),
        reason=reason,
    )
    return RollbackResult(state=state, record=rollback)
