"""Reconstruct the matched role proposals, arbitration and evaluator admission from readings."""

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal
from pacd_sim.harness.static_review import review_action
from pacd_sim.reproducibility.guarded_review import ExpectedReviewQueue


class ExpectedMatchedReview:
    def __init__(self) -> None:
        self.history: dict[str, tuple[int, bool]] = {}

    def decision(
        self,
        queue: ExpectedReviewQueue,
        reading: BaselineObservation,
        ordinal: int,
        protocol: str,
        *,
        coordinated: bool,
    ) -> tuple[DefensiveAction | None, dict[str, object], str]:
        subject = reading.subject_id
        prior = self.history.get(subject) if subject is not None else None
        if prior is not None and reading.tick - prior[0] > 3:
            prior = None
        elevated = subject is not None and reading.signal >= 0.75
        confirmed = elevated and prior is not None and (prior[0] < reading.tick or prior[1])
        if subject is None:
            corroboration = "no_subject"
        elif not elevated:
            self.history.pop(subject, None)
            corroboration = "below_threshold"
        else:
            corroboration = "proposed" if confirmed else "awaiting_corroboration"
            self.history[subject] = (reading.tick, confirmed)

        static_id = f"action-static-review-{ordinal}" if elevated else None
        pacd_id = f"action-pacd-review-{ordinal}" if confirmed else None
        ids = [i for i in (pacd_id, static_id) if i is not None] if ordinal == 3 else []
        # All offers here share a target, review type, tick and zero price. The
        # existing coordinator's final tie breaks on the lexically earlier ID.
        forwarded = ids[:1] if coordinated else ids
        admitted = None
        withheld = []
        if not forwarded:
            queue.suppresses(reading, False)
        for action_id in forwarded:
            if queue.suppresses(reading, True):
                withheld.append(action_id)
            elif subject is not None:
                admitted = review_action(
                    reading, ReviewProposal(target_id=subject), action_id, protocol
                )
        outcome = "proposed" if admitted else ("duplicate_suppressed" if withheld else "abstained")
        return (
            admitted,
            {
                "specialist_review": {
                    "opportunity": ordinal == 3,
                    "selection_rule": "minimum_cost_then_stable_order_per_type_and_target"
                    if coordinated
                    else "forward_all_in_stable_order",
                    "role_action_ids": {"static": static_id, "pacd": pacd_id},
                    "corroboration_outcome": corroboration,
                    "previous_elevated_tick": prior[0] if prior else None,
                    "offered_action_ids": ids,
                    "forwarded_action_ids": forwarded,
                    "arbitration_suppressed_ids": ids[len(forwarded) :],
                    "episode_suppressed_ids": withheld,
                }
            },
            outcome,
        )
