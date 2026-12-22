"""Reconstruct the original diagnostic belief contract from delivered observations."""

from pacd_sim.evidence.context import MAX_READINGS
from pacd_sim.evidence.normalize import EvidenceCategory, EvidenceItem
from pacd_sim.hypotheses.update import AdversaryState, BeliefState, ThreatHypothesis
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.telemetry.generator import Observation


def _evidence(reading: Observation, ordinal: int | None) -> EvidenceItem:
    # Passive deliveries have the neutral sensor_measurement kind. Never consult
    # the evaluator's event script or calibration label for the underlying event.
    category: EvidenceCategory
    if reading.event_kind == "simulated_adversary":
        category, confidence = "adversary_indicator", reading.signal
    elif reading.event_kind == "benign_administrative":
        category, confidence = "benign_context", 1.0 - reading.signal
    else:
        category, confidence = "unknown_signal", abs(2.0 * reading.signal - 1.0)
    return EvidenceItem(
        id=f"evidence-{reading.id}",
        tick=reading.tick,
        configuration_version=reading.configuration_version,
        subject_id=reading.identity_id or reading.target_id,
        observation_ids=(reading.id,),
        provenance=tuple(sorted((reading.sensor_id, reading.id))),
        category=category,
        confidence=confidence,
        integrity=reading.integrity,
        delivery_digest=(
            canonical_sha256({"observation_key": ordinal, "observation": reading})
            if ordinal is not None
            else None
        ),
    )


class BeliefReplay:
    """Episode-local reconstruction, independent of producer normalization and updates."""

    def __init__(self) -> None:
        self._seen: set[str] = set()
        self._clock = 0
        self._active = False
        self._history: dict[str, list[EvidenceItem]] = {}
        self._pairs: dict[str, tuple[ThreatHypothesis, ThreatHypothesis]] = {}

    def observe(
        self, reading: Observation, *, bind_delivery: bool
    ) -> tuple[EvidenceItem, BeliefState, float]:
        """Derive the current evidence, competing state and emitted probability together."""
        if len(self._seen) >= MAX_READINGS:
            raise ValueError("Belief reconstruction exceeds the governed delivery bound")
        if reading.id in self._seen or reading.tick < self._clock:
            raise ValueError("Duplicate or out-of-order delivery in belief reconstruction")
        item = _evidence(reading, len(self._seen) + 1 if bind_delivery else None)
        self._seen.add(reading.id)
        self._clock = reading.tick
        self._active |= item.category == "adversary_indicator"
        probability = 0.1
        subject = item.subject_id
        if subject is not None:
            # Only this subject changes. Newly delivered ties may sort before
            # earlier members of the same tick, even within one subject.
            history = self._history.setdefault(subject, [])
            history.append(item)
            history.sort(key=lambda entry: (entry.tick, entry.id))
            for entry in history:
                weight = entry.integrity * entry.confidence
                if entry.category == "benign_context":
                    probability *= 1.0 - weight / 2.0
                elif entry.category == "adversary_indicator":
                    probability += (1.0 - probability) * weight
            ids = tuple(entry.id for entry in history)
            self._pairs[subject] = (
                ThreatHypothesis(
                    id=f"hypothesis-{subject}-benign",
                    tick=self._clock,
                    label="benign",
                    subject_id=subject,
                    probability=1.0 - probability,
                    evidence_ids=ids,
                ),
                ThreatHypothesis(
                    id=f"hypothesis-{subject}-compromise",
                    tick=self._clock,
                    label="compromise",
                    subject_id=subject,
                    probability=probability,
                    evidence_ids=ids,
                ),
            )
        state = BeliefState(
            tick=self._clock,
            hypotheses=tuple(h for pair in self._pairs.values() for h in pair),
            adversary_state=AdversaryState(
                tick=self._clock,
                active=self._active,
                stage="synthetic_observed" if self._active else "inactive",
            ),
        )
        return item, state, probability
