"""Offer matched sensor-only specialist decisions to the governed referral gate."""

from collections.abc import Mapping, Sequence
from typing import Final

from pacd_sim.actions.models import DefensiveAction, action_sort_key
from pacd_sim.constants import MATCHED_SUBMISSION_ORDINAL
from pacd_sim.defenders.base import DefenderDecision
from pacd_sim.defenders.baselines.static import propose_review
from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal
from pacd_sim.defenders.pacd.corroboration import CorroboratedReviewPlanner
from pacd_sim.harness.static_review import ReviewEpisodeGate, review_action
from pacd_sim.orchestration.coordinator import ProposalCoordinator
from pacd_sim.reproducibility.canonical import canonical_json_bytes

SUBMISSION_ORDINAL: Final = MATCHED_SUBMISSION_ORDINAL


def _bound_action_bytes(action: DefensiveAction) -> bytes:
    # model_copy(update=...) can carry unvalidated data in a frozen model.
    # Validate the raw fields before comparing their exact wire types.
    fields = vars(action)
    DefensiveAction.model_validate(fields, strict=True)
    return canonical_json_bytes(fields)


class MatchedReviewTeam:
    """Two sensor-only roles sharing one evaluator-defined submission opportunity."""

    def __init__(self, *, coordinated: bool) -> None:
        self.planner = CorroboratedReviewPlanner(suppress_repeats=False)
        self.coordinator = ProposalCoordinator() if coordinated else None

    def propose(
        self, reading: BaselineObservation, ordinal: int, protocol: str
    ) -> tuple[tuple[DefensiveAction, ...], dict[str, object]]:
        step = self.planner.observe(reading)
        roles = (("static", propose_review(reading)), ("pacd", step.proposal))
        decisions = []
        role_ids: dict[str, str | None] = {}
        for role, proposal in roles:
            if proposal is not None and proposal.target_id != reading.subject_id:
                raise ValueError("Specialist referral is outside the observed subject")
            action = review_action(reading, proposal, f"action-{role}-review-{ordinal}", protocol)
            role_ids[role] = action.id if action else None
            decisions.append(
                DefenderDecision(
                    id=f"decision-{role}-{ordinal}",
                    defender_id=role,
                    tick=reading.tick,
                    configuration_version=protocol,
                    proposed_actions=(action,) if action else (),
                    rationale="static signal threshold" if role == "static" else step.outcome,
                )
            )
        offered = (
            tuple(
                sorted(
                    (a for decision in decisions for a in decision.proposed_actions),
                    key=action_sort_key,
                )
            )
            if ordinal == SUBMISSION_ORDINAL
            else ()
        )
        suppressed: tuple[str, ...] = ()
        forwarded = offered
        if offered and self.coordinator is not None:
            result = self.coordinator.coordinate(decisions)
            forwarded = result.action_sequence
            suppressed = result.suppressed_action_ids
            if (
                len(forwarded) != 1
                or _bound_action_bytes(forwarded[0])
                not in {canonical_json_bytes(a) for a in offered}
                or sorted([forwarded[0].id, *suppressed]) != sorted(a.id for a in offered)
            ):
                raise ValueError(
                    "Arbitration must preserve and partition the offered review actions"
                )
        return forwarded, {
            "opportunity": ordinal == SUBMISSION_ORDINAL,
            "selection_rule": "minimum_cost_then_stable_order_per_type_and_target"
            if self.coordinator is not None
            else "forward_all_in_stable_order",
            "role_action_ids": role_ids,
            "corroboration_outcome": step.outcome,
            "previous_elevated_tick": step.previous_elevated_tick,
            "offered_action_ids": [a.id for a in offered],
            "forwarded_action_ids": [a.id for a in forwarded],
            "arbitration_suppressed_ids": list(suppressed),
        }


def _has_corroboration(reading: BaselineObservation, prefix: Sequence[BaselineObservation]) -> bool:
    """Look back across tied deliveries for a distinct elevated tick for the same subject."""
    for prior in reversed(prefix):
        if prior.subject_id != reading.subject_id:
            continue
        if prior.signal < 0.75 or reading.tick - prior.tick > 3:
            break
        if prior.tick < reading.tick:
            return True
    return False


def admit_matched_referrals(
    gate: ReviewEpisodeGate,
    reading: BaselineObservation,
    offers: tuple[DefensiveAction, ...],
    ordinal: int,
    protocol: str,
    *,
    prefix: Sequence[BaselineObservation],
    ballot: Mapping[str, object],
    coordinated: bool,
) -> tuple[DefensiveAction | None, list[str]]:
    admitted = None
    withheld = []
    # The evaluator owns the two prior deliveries and the condition. Derive the
    # complete eligible sequence without trusting the team's ballot or winner.
    allowed = []
    if ordinal == SUBMISSION_ORDINAL:
        if len(prefix) != SUBMISSION_ORDINAL - 1:
            raise ValueError("Matched opportunity requires the complete observed prefix")
        roles = []
        if reading.subject_id is not None and reading.signal >= 0.75:
            roles = ["static"]
            if _has_corroboration(reading, prefix):
                roles.insert(0, "pacd")
            for role in roles[:1] if coordinated else roles:
                allowed.append(
                    review_action(
                        reading,
                        ReviewProposal(target_id=reading.subject_id),
                        f"action-{role}-review-{ordinal}",
                        protocol,
                    )
                )
        role_ids = {
            role: f"action-{role}-review-{ordinal}" if role in roles else None
            for role in ("static", "pacd")
        }
        if (
            ballot.get("role_action_ids") != role_ids
            or ballot.get("offered_action_ids") != [role_ids[role] for role in roles]
            or ballot.get("forwarded_action_ids") != [action.id for action in offers]
        ):
            raise ValueError("Ballot does not bind the eligible role sequence")
    elif offers:
        raise ValueError("Referral is outside the matched review opportunity")
    if [_bound_action_bytes(a) for a in offers] != [canonical_json_bytes(a) for a in allowed]:
        raise ValueError("Expected the bound eligible role sequence for this matched opportunity")
    if not offers:
        gate.suppress(reading, None)
    for action in offers:
        if gate.suppress(reading, action):
            withheld.append(action.id)
        elif admitted is None:
            admitted = action
        else:
            raise ValueError("Episode gate admitted multiple referrals for one subject")
    return admitted, withheld
