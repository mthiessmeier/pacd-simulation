"""Three consecutive elevated deliveries from the same synthetic subject."""

from typing import Final, Literal, NamedTuple

from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal

PLAYBOOK_VERSION: Final = "fixed_playbook_v1"
_ELEVATED: Final = 0.75
_REQUIRED: Final = 3


class PlaybookStep(NamedTuple):
    outcome: Literal["no_subject", "below_threshold", "same_tick", "building_streak", "proposed"]
    consecutive_ticks: int
    proposal: ReviewProposal | None


class FixedPlaybook:
    """Keep only the last elevated tick and capped streak for each observed subject."""

    def __init__(self) -> None:
        self._last_tick = -1
        self._streaks: dict[str, tuple[int, int]] = {}

    def observe(self, reading: BaselineObservation) -> PlaybookStep:
        if reading.tick < self._last_tick:
            raise ValueError("Playbook deliveries must be in nondecreasing tick order")
        self._last_tick = reading.tick
        subject = reading.subject_id
        if subject is None or subject == "synthetic-unknown":
            return PlaybookStep("no_subject", 0, None)
        if reading.signal < _ELEVATED:
            self._streaks.pop(subject, None)
            return PlaybookStep("below_threshold", 0, None)

        previous, count = self._streaks.get(subject, (-1, 0))
        if previous == reading.tick:
            return PlaybookStep("same_tick", count, None)
        count = min(count + 1, _REQUIRED) if previous + 1 == reading.tick else 1
        self._streaks[subject] = reading.tick, count
        if count < _REQUIRED:
            return PlaybookStep("building_streak", count, None)
        return PlaybookStep("proposed", count, ReviewProposal(target_id=subject))
