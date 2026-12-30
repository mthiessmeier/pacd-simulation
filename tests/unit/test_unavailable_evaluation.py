"""Only an attempted evaluation with intact inputs can observe a policy outage."""

from unittest.mock import patch

import pytest
from conftest import CONFIG_ROOT

from pacd_sim.constants import POLICY_UNAVAILABLE_FILE
from pacd_sim.environment.model import EnvironmentState
from pacd_sim.evidence.normalize import normalize_observation
from pacd_sim.execution.broker import SimulatedExecutionBroker
from pacd_sim.governance.governor import SafetyGovernor
from pacd_sim.harness.run import _build_environment, _build_policy, load_yaml_config
from pacd_sim.harness.static_review import review_queue, static_review_candidate
from pacd_sim.oversight import guarded
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.state.snapshot import create_snapshot
from pacd_sim.telemetry.generator import Observation

from .test_review_override import _scenario


def _admitted() -> tuple[guarded.GuardedReviewQueue, EnvironmentState, SimulatedExecutionBroker]:
    scenario = _scenario(POLICY_UNAVAILABLE_FILE)
    config = scenario.guarded_review
    assert config is not None
    queue = review_queue(config, lambda _: None, policy_unavailable=True)
    policy = _build_policy(load_yaml_config(CONFIG_ROOT / "policies/diagnostic_safety.yaml"))
    broker = SimulatedExecutionBroker(SafetyGovernor(policy))
    state = _build_environment(scenario, scenario.protocol_version).at_tick(2)
    observation = Observation(
        id="reading",
        event_id="event-a",
        event_kind="benign_administrative",
        sensor_id="synthetic",
        identity_id="identity-a",
        event_tick=1,
        tick=2,
        signal=0.9,
    )
    _, referral = static_review_candidate(observation, 1, scenario.protocol_version)
    assert referral is not None
    (pending,) = queue.submit(
        referral,
        broker.governor.evaluate(referral, mission_state=create_snapshot(state)),
        normalize_observation(observation, delivery_ordinal=1),
        state,
        broker,
    ).events
    assert pending.outcome == "pending"
    return queue, state, broker


def test_exactly_one_evaluation_attempt_no_stale_decision_no_dispatch() -> None:
    queue, state, broker = _admitted()
    with (
        patch.object(queue, "_request_authorization", wraps=queue._request_authorization) as gate,
        patch.object(broker.governor, "evaluate", wraps=broker.governor.evaluate) as governor,
        patch.object(broker, "execute", wraps=broker.execute) as dispatch,
    ):
        failed = queue.advance(8, state, broker)
    gate.assert_called_once()
    governor.assert_not_called()
    dispatch.assert_not_called()
    assert failed.state == state.at_tick(4)
    accepted, stopped = failed.events
    assert accepted.outcome == "approved" and stopped.outcome == "authorization_failed"
    assert stopped.payload["governor_available"] is False
    assert stopped.payload["snapshot_digest"] == canonical_sha256(create_snapshot(failed.state))
    assert stopped.payload["state_before_digest"] == stopped.payload["state_after_digest"]
    assert "policy_decision" not in stopped.payload and "execution_id" not in stopped.payload
    with pytest.raises(RuntimeError, match="suspended"):
        queue.advance(8, failed.state, broker)


@pytest.mark.parametrize(
    "fault",
    [
        "snapshot_error",
        "foreign_snapshot",
        "wrong_digest",
        "wrong_version",
        "wrong_id",
        "wrong_tick",
        "state_drift",
        "policy_drift",
        "late",
    ],
)
def test_unclassified_input_faults_cannot_publish_availability(fault: str) -> None:
    queue, state, broker = _admitted()
    before = state.at_tick(4)
    if fault == "state_drift":
        state = state.isolate_session("session-b")
    elif fault == "late":
        state = state.at_tick(5)
    elif fault == "policy_drift":
        changed = broker.governor.policy.model_copy(update={"policy_version": "other"})
        broker = SimulatedExecutionBroker(SafetyGovernor(changed))
    actual = create_snapshot(state.at_tick(max(4, state.tick)))
    replacements = {
        "foreign_snapshot": create_snapshot(before.isolate_session("session-b")),
        "wrong_digest": actual.model_copy(update={"environment_digest": "0" * 64}),
        "wrong_version": actual.model_copy(update={"configuration_version": "other"}),
        "wrong_id": actual.model_copy(update={"id": "other"}),
        "wrong_tick": actual.model_copy(update={"tick": 5}),
    }
    error = RuntimeError("no snapshot") if fault == "snapshot_error" else None
    with (
        patch.object(
            guarded,
            "create_snapshot",
            return_value=replacements.get(fault, actual),
            side_effect=error,
        ),
        patch.object(broker, "execute", wraps=broker.execute) as dispatch,
    ):
        failed = queue.advance(8, state, broker)
    dispatch.assert_not_called()
    (approved, stopped) = failed.events
    assert approved.outcome == "approved" and stopped.outcome == "authorization_failed"
    assert set(stopped.payload) == {"request_digest", "error_type"}
    assert stopped.payload["error_type"] == (
        "RuntimeError" if fault == "snapshot_error" else "ValueError"
    )
    assert failed.state == actual.environment
