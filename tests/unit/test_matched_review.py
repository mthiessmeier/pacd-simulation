"""Role, ordering, opportunity and authority boundaries for matched referrals."""

from collections.abc import Iterable
from typing import Any

import pytest

from pacd_sim.defenders.base import DefenderDecision
from pacd_sim.defenders.observations import BaselineObservation
from pacd_sim.harness.matched_review import MatchedReviewTeam, admit_matched_referrals
from pacd_sim.harness.static_review import ReviewEpisodeGate
from pacd_sim.orchestration.coordinator import CoordinationResult, ProposalCoordinator


def reading(tick: int, subject: str | None = "a", signal: float = 0.85) -> BaselineObservation:
    return BaselineObservation(tick=tick, subject_id=subject, signal=signal)


@pytest.mark.parametrize(
    "observations,roles",
    [
        ([reading(1), reading(1), reading(2)], ["pacd", "static"]),
        ([reading(1), reading(1), reading(1)], ["static"]),
        ([reading(1), reading(2), reading(6)], ["static"]),
        ([reading(1), reading(2), reading(3, "b")], ["static"]),
        ([reading(1), reading(2, signal=0.1), reading(3)], ["static"]),
        ([reading(1), reading(2), reading(3, signal=0.1)], []),
        ([reading(1), reading(2), reading(3, None)], []),
    ],
)
@pytest.mark.parametrize("coordinated", [False, True])
def test_matched_roles_on_delivered_prefix(
    observations: list[BaselineObservation], roles: list[str], coordinated: bool
) -> None:
    team = MatchedReviewTeam(coordinated=coordinated)
    gate = ReviewEpisodeGate()
    for ordinal, item in enumerate(observations, 1):
        offers, ballot = team.propose(item, ordinal, "v1")
        admitted, withheld = admit_matched_referrals(
            gate,
            item,
            offers,
            ordinal,
            "v1",
            prefix=observations[: ordinal - 1],
            ballot=ballot,
            coordinated=coordinated,
        )
        ids = [f"action-{role}-review-3" for role in roles] if ordinal == 3 else []
        assert ballot["offered_action_ids"] == ids
        assert [a.id for a in offers] == (ids[:1] if coordinated else ids)
        assert (admitted.id if admitted else None) == (ids[0] if ids else None)
        assert withheld == ([] if coordinated else ids[1:])


@pytest.mark.parametrize("mutate", [False, True])
def test_arbitration_order_and_changed_action(
    monkeypatch: pytest.MonkeyPatch, mutate: bool
) -> None:
    original = ProposalCoordinator.coordinate

    def alter(
        self: ProposalCoordinator, decisions: Iterable[DefenderDecision]
    ) -> CoordinationResult:
        result = original(self, reversed(tuple(decisions)))
        if mutate:
            changed = result.action_sequence[0].model_copy(update={"target_id": "unoffered"})
            return result.model_copy(update={"action_sequence": (changed,)})
        return result

    monkeypatch.setattr(ProposalCoordinator, "coordinate", alter)
    team = MatchedReviewTeam(coordinated=True)
    team.propose(reading(1), 1, "v1")
    team.propose(reading(1), 2, "v1")
    if mutate:
        with pytest.raises(ValueError, match="offered"):
            team.propose(reading(2), 3, "v1")
    else:
        offers, _ = team.propose(reading(2), 3, "v1")
        assert [a.id for a in offers] == ["action-pacd-review-3"]


@pytest.mark.parametrize(
    "changes",
    [
        {"target_id": "other"},
        {"action_type": "isolate_session"},
        {"requested_authority": "automatic"},
        {"tick": 99},
    ],
)
def test_episode_boundary_rejects_changed_or_mistimed_referral(changes: dict[str, Any]) -> None:
    team = MatchedReviewTeam(coordinated=False)
    offers, ballot = team.propose(reading(2), 3, "v1")
    with pytest.raises(ValueError, match="eligible role sequence"):
        admit_matched_referrals(
            ReviewEpisodeGate(),
            reading(2),
            (offers[0].model_copy(update=changes),),
            3,
            "v1",
            prefix=[reading(1, "other"), reading(1, "other")],
            ballot=ballot,
            coordinated=False,
        )
    with pytest.raises(ValueError, match="opportunity"):
        admit_matched_referrals(
            ReviewEpisodeGate(),
            reading(2),
            offers,
            2,
            "v1",
            prefix=[reading(1)],
            ballot=ballot,
            coordinated=False,
        )


def test_eligible_shape_still_requires_actual_ballot() -> None:
    readings = [reading(1), reading(1), reading(2)]
    team = MatchedReviewTeam(coordinated=True)
    for ordinal, item in enumerate(readings, 1):
        offers, ballot = team.propose(item, ordinal, "v1")
    ballot["role_action_ids"] = {"static": "action-static-review-3", "pacd": None}
    ballot["offered_action_ids"] = ["action-static-review-3"]
    with pytest.raises(ValueError, match="Ballot does not bind"):
        admit_matched_referrals(
            ReviewEpisodeGate(),
            readings[-1],
            offers,
            3,
            "v1",
            prefix=readings[:2],
            ballot=ballot,
            coordinated=True,
        )


@pytest.mark.parametrize("at_coordinator", [True, False])
def test_integer_cannot_stand_in_for_reversibility(
    monkeypatch: pytest.MonkeyPatch, at_coordinator: bool
) -> None:
    team = MatchedReviewTeam(coordinated=at_coordinator)
    prefix = [reading(1), reading(1)]
    for ordinal, item in enumerate(prefix, 1):
        team.propose(item, ordinal, "v1")
    original = ProposalCoordinator.coordinate

    def corrupt(
        self: ProposalCoordinator, decisions: Iterable[DefenderDecision]
    ) -> CoordinationResult:
        result = original(self, decisions)
        wrong = result.action_sequence[0].model_copy(update={"reversible": 1})
        return result.model_copy(update={"action_sequence": (wrong,)})

    monkeypatch.setattr(ProposalCoordinator, "coordinate", corrupt)
    with pytest.raises(ValueError, match="reversible"):
        offers, ballot = team.propose(reading(2), 3, "v1")
        changed = (offers[0].model_copy(update={"reversible": 1}), *offers[1:])
        admit_matched_referrals(
            ReviewEpisodeGate(),
            reading(2),
            changed,
            3,
            "v1",
            prefix=prefix,
            coordinated=False,
            ballot=ballot,
        )
