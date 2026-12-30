"""A controlled refusal cannot replace verification or resume suspended dispatch."""

import pytest
from conftest import CONFIG_ROOT

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.constants import REFUSED_ROLLBACK_FILE
from pacd_sim.evidence.normalize import normalize_observation
from pacd_sim.execution.broker import SimulatedExecutionBroker
from pacd_sim.execution.verification import rollback_execution, verify_execution
from pacd_sim.governance.governor import SafetyGovernor
from pacd_sim.harness.run import _build_environment, _build_policy, load_yaml_config
from pacd_sim.harness.static_review import review_queue, static_review_candidate
from pacd_sim.oversight.guarded import ReviewEvent
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.schema import RollbackDisposition, VerificationDisposition
from pacd_sim.state.snapshot import create_snapshot
from pacd_sim.telemetry.generator import Observation

from .test_review_override import _admit, _scenario


def test_schedule_never_substitutes_for_the_independent_recheck() -> None:
    _, broker, state, admission = _admit(REFUSED_ROLLBACK_FILE)
    binding = admission.payload["binding"]
    assert isinstance(binding, dict)
    action = DefensiveAction.model_validate_json(canonical_json_bytes(binding["action"]))
    before = state.at_tick(action.tick)
    decision = broker.governor.evaluate(action, mission_state=create_snapshot(before))
    result = broker.execute(action, decision, before)
    assert result.executed
    restored = rollback_execution(action, result, broker.governor)
    assert (
        restored.state == before and restored.record.disposition is RollbackDisposition.ROLLED_BACK
    )
    refused = rollback_execution(action, result, broker.governor, refusal_control=True)
    assert refused.state == result.state and refused.state != before
    assert refused.record.disposition is RollbackDisposition.NOT_ROLLED_BACK

    # This executed record has matching state hashes but the wrong execution identity.
    foreign = result.model_copy(
        update={"record": result.record.model_copy(update={"id": "foreign"})}
    )
    checked = verify_execution(action, foreign, broker.governor)
    assert checked.state_hashes_valid and checked.disposition is VerificationDisposition.FAILED
    denied = rollback_execution(action, foreign, broker.governor, refusal_control=True)
    assert denied == rollback_execution(action, foreign, broker.governor)
    assert denied.record.reason != refused.record.reason and denied.state == result.state


def test_failed_step_retains_the_actual_isolation_and_suspends_the_queue() -> None:
    scenario = _scenario(REFUSED_ROLLBACK_FILE)
    config = scenario.guarded_review
    assert config is not None
    events: list[ReviewEvent] = []
    queue = review_queue(config, events.append, refusal_control=True)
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
    queue.submit(
        referral,
        broker.governor.evaluate(referral, mission_state=create_snapshot(state)),
        normalize_observation(reading, delivery_ordinal=1),
        state,
        broker,
        delivery=(1, reading),
    )
    failed = queue.advance(config.end_tick, state, broker)
    assert failed.failed_outcomes == ("rollback_failed",)
    assert failed.state.tick == 6 < config.end_tick
    target = failed.state.get_session("session-a")
    assert target is not None and target.isolated and not target.active
    assert failed.state.get_session("session-b") == state.get_session("session-b")
    assert events[-1].payload["state_after_digest"] == canonical_sha256(failed.state)
    assert events[-1].payload["state_before_digest"] == canonical_sha256(state.at_tick(6))
    assert events[-1].payload["stage"] == "rollback_residual"
    with pytest.raises(RuntimeError, match="suspended"):
        queue.advance(config.end_tick, failed.state, broker)
    with pytest.raises(ValueError, match="requires scheduled recovery"):
        review_queue(
            config.model_copy(update={"rollback": False}), events.append, refusal_control=True
        )
