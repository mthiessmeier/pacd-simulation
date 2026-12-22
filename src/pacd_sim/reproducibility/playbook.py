"""Reconstruct a fixed playbook offer from the visible prefix, without invoking the policy."""

from collections.abc import Sequence
from itertools import pairwise

from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal


def replay_playbook(
    prefix: Sequence[BaselineObservation],
) -> tuple[str, int, ReviewProposal | None]:
    """Count the distinct consecutive ticks since the last low for this subject."""
    if not prefix or any(a.tick > b.tick for a, b in pairwise(prefix)):
        raise ValueError("Playbook replay requires a nonempty ordered delivery prefix")
    current = prefix[-1]
    subject = current.subject_id
    if subject is None or subject == "synthetic-unknown":
        return "no_subject", 0, None
    if current.signal < 0.75:
        return "below_threshold", 0, None

    previous: set[int] = set()
    for reading in reversed(prefix[:-1]):
        if reading.subject_id != subject:
            continue
        if reading.signal < 0.75 or reading.tick < current.tick - 2:
            break
        previous.add(reading.tick)
    count = 1
    while count < 3 and current.tick - count in previous:
        count += 1
    if current.tick in previous:
        return "same_tick", count, None
    if count < 3:
        return "building_streak", count, None
    return "proposed", count, ReviewProposal(target_id=subject)
