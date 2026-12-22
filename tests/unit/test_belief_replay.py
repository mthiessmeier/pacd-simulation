"""Independent checks of the legacy competing beliefs and delivery bindings."""

import pytest

from pacd_sim.reproducibility.belief_replay import BeliefReplay
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.telemetry.generator import Observation


def _reading(
    event: str,
    signal: float,
    *,
    kind: str = "simulated_adversary",
    subject: str | None = "a",
    tick: int = 1,
    integrity: float = 1.0,
) -> Observation:
    return Observation(
        id=f"observation-sensor-{event}",
        sensor_id="sensor",
        event_id=event,
        event_kind=kind,
        identity_id=subject,
        tick=tick,
        event_tick=1,
        signal=signal,
        integrity=integrity,
    )


def test_competing_probabilities_preserve_subject_evidence_and_remain_neutral_for_passive() -> None:
    replay = BeliefReplay()
    first = _reading("a1", 0.8, integrity=0.5)
    item, state, initial = replay.observe(first, bind_delivery=True)
    assert item.provenance == (first.id, first.sensor_id)
    assert item.observation_ids == (first.id,)
    assert item.delivery_digest == canonical_sha256({"observation_key": 1, "observation": first})
    assert initial == pytest.approx(0.46)
    assert [h.probability for h in state.hypotheses] == pytest.approx([0.54, 0.46])
    assert state.adversary_state.active
    _, _, other = replay.observe(_reading("b1", 1, subject="b"), bind_delivery=False)
    assert other == 1
    contrary = _reading("a2", 0, tick=2, kind="benign_administrative")
    second, _, decreased = replay.observe(contrary, bind_delivery=False)
    assert decreased == pytest.approx(0.23) and second.delivery_digest is None
    late = _reading("a3", 0.05, tick=6, kind="sensor_measurement")
    neutral, state, unchanged = replay.observe(late, bind_delivery=True)
    assert neutral.confidence == 0.9 and neutral.category == "unknown_signal"
    assert neutral.delivery_digest == canonical_sha256({"observation_key": 4, "observation": late})
    assert unchanged == decreased
    assert [h.probability for h in state.hypotheses] == pytest.approx([0.77, 0.23, 0, 1])
    assert [h.tick for h in state.hypotheses] == [6, 6, 1, 1]
    assert state.hypotheses[0].evidence_ids == (item.id, second.id, neutral.id)
    missing = _reading("x", 1, tick=7, subject=None)
    _, later, unassigned = replay.observe(missing, bind_delivery=False)
    assert unassigned == 0.1 and later.hypotheses == state.hypotheses
    _, reset, prior = BeliefReplay().observe(late, bind_delivery=False)
    assert prior == 0.1 and not reset.adversary_state.active


def test_same_tick_order_is_canonical_within_each_delivered_prefix() -> None:
    high = _reading("z", 0.8)
    low = _reading("a", 0, kind="benign_administrative")
    replay = BeliefReplay()
    _, earlier, probability = replay.observe(high, bind_delivery=False)
    assert probability == pytest.approx(0.82)
    _, final, revised = replay.observe(low, bind_delivery=False)
    assert revised == pytest.approx(0.81)
    assert earlier.hypotheses[1].probability == probability
    assert final.hypotheses[1].evidence_ids == ("evidence-" + low.id, "evidence-" + high.id)
    reverse = BeliefReplay()
    assert reverse.observe(low, bind_delivery=False)[2] == 0.05
    assert reverse.observe(high, bind_delivery=False)[1:] == (final, revised)


def test_integrity_and_confidence_bound_the_update() -> None:
    def probabilities(kind: str, signal: float) -> list[float]:
        return [
            BeliefReplay().observe(
                _reading("x", signal, integrity=w, kind=kind), bind_delivery=False
            )[2]
            for w in (0.0, 0.5, 1.0)
        ]

    assert probabilities("simulated_adversary", 1) == pytest.approx([0.1, 0.55, 1.0])
    assert probabilities("benign_administrative", 0) == pytest.approx([0.1, 0.075, 0.05])
    assert probabilities("simulated_adversary", 0) == probabilities("sensor_measurement", 1)
    assert probabilities("sensor_measurement", 0) == [0.1] * 3


def test_replay_refuses_duplicate_clock_reversal_and_excess_deliveries() -> None:
    replay = BeliefReplay()
    first = _reading("0", 0.3, tick=2)
    replay.observe(first, bind_delivery=True)
    with pytest.raises(ValueError, match="Duplicate"):
        replay.observe(first, bind_delivery=True)
    with pytest.raises(ValueError, match="out-of-order"):
        replay.observe(_reading("earlier", 0.1), bind_delivery=False)
    for key in range(1, 100):
        replay.observe(_reading(str(key), 0.3, tick=2), bind_delivery=True)
    with pytest.raises(ValueError, match="bound"):
        replay.observe(_reading("100", 0.3, tick=2), bind_delivery=True)
