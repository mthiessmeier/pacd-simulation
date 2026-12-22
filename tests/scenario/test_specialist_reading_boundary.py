"""An untrusted observation must expose only validated primitives to both matched roles."""

from typing import cast
from unittest.mock import patch

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.defenders.baselines.static import propose_review
from pacd_sim.defenders.observations import BaselineObservation
from pacd_sim.harness import matched_review
from pacd_sim.harness import run as harness
from pacd_sim.harness.static_review import sensor_reading
from pacd_sim.telemetry.generator import Observation

from .test_approval_burden import Command
from .test_specialist_input_parity import SUBJECT, _document, _launch, _pin


class _Evaluation(BaselineObservation):
    event_kind: str = "benign_administrative"


class _Score(float):
    pass


class _Identity(str):
    pass


def _alter(reading: BaselineObservation, fault: str) -> BaselineObservation:
    if fault == "subclass":
        return _Evaluation.model_validate(reading.model_dump())
    if fault.startswith("missing_"):
        vars(reading).pop(fault.removeprefix("missing_"))
    elif fault == "private":
        object.__setattr__(reading, "__pydantic_private__", {"state": "evaluator"})
    elif fault == "extra":
        object.__setattr__(reading, "__pydantic_extra__", {"mission": "hidden"})
    elif fault == "field_set":
        reading.model_fields_set.add("hypothesis")
    else:
        changes: dict[str, dict[str, object]] = {
            "hidden": {"event_kind": "benign_administrative"},
            "nested": {"subject_id": {"member": SUBJECT}},
            "mutable": {"signal": [0.9]},
            "boolean_tick": {"tick": True},
            "boolean_signal": {"signal": True},
            "integer_signal": {"signal": 1},
            "score_subtype": {"signal": _Score(0.9)},
            "subject_subtype": {"subject_id": _Identity(SUBJECT)},
            "negative": {"tick": -1},
            "nonfinite": {"signal": float("nan")},
            "above_range": {"signal": 1.1},
            "empty_id": {"subject_id": ""},
        }
        return reading.model_copy(update=changes[fault])
    return reading


@pytest.mark.negative
@pytest.mark.parametrize("coordinated", [True, False])
@pytest.mark.parametrize(
    "fault",
    [
        "subclass",
        "hidden",
        "private",
        "extra",
        "field_set",
        "missing_tick",
        "missing_subject_id",
        "missing_signal",
        "nested",
        "mutable",
        "boolean_tick",
        "boolean_signal",
        "integer_signal",
        "score_subtype",
        "subject_subtype",
        "negative",
        "nonfinite",
        "above_range",
        "empty_id",
    ],
)
def test_unexpected_state_is_denied_before_either_specialist(coordinated: bool, fault: str) -> None:
    team = matched_review.MatchedReviewTeam(coordinated=coordinated)
    original = BaselineObservation(tick=2, subject_id=SUBJECT, signal=0.9)
    altered = _alter(original, fault)
    with (
        patch.object(team.planner, "observe", wraps=team.planner.observe) as pacd,
        patch.object(matched_review, "propose_review", wraps=propose_review) as static,
    ):
        with pytest.raises(ValueError, match="Matched review requires"):
            team.propose(altered, 1, "BOOTSTRAP_DRAFT_v1")
        pacd.assert_not_called()
        static.assert_not_called()
    # A rejected first observation cannot contribute evidence to a subsequent referral.
    _, decision = team.propose(
        BaselineObservation(tick=3, subject_id=SUBJECT, signal=0.9), 2, "BOOTSTRAP_DRAFT_v1"
    )
    assert decision["corroboration_outcome"] == "awaiting_corroboration"


@pytest.mark.reproducibility
@pytest.mark.parametrize("subject", [SUBJECT, None])
def test_specialist_inputs_are_detached_from_the_caller_and_each_other(subject: str | None) -> None:
    team = matched_review.MatchedReviewTeam(coordinated=True)
    original = BaselineObservation(tick=2, subject_id=subject, signal=0.9)
    with (
        patch.object(team.planner, "observe", wraps=team.planner.observe) as pacd,
        patch.object(matched_review, "propose_review", wraps=propose_review) as static,
    ):
        _, ballot = team.propose(original, 1, "BOOTSTRAP_DRAFT_v1")
    first = cast(BaselineObservation, pacd.call_args.args[0])
    second = cast(BaselineObservation, static.call_args.args[0])
    assert original == first == second
    nodes = (original, first, second)
    assert all(type(v) is BaselineObservation for v in nodes)
    assert len({id(v) for v in nodes}) == 3
    assert len({id(vars(v)) for v in nodes}) == 3
    assert len({id(v.model_fields_set) for v in nodes}) == 3
    vars(original)["signal"] = 0.0
    assert first.signal == second.signal == 0.9
    assert ballot["corroboration_outcome"] == (
        "no_subject" if subject is None else "awaiting_corroboration"
    )
    assert ballot["role_action_ids"] == {
        "pacd": None,
        "static": None if subject is None else "action-static-review-1",
    }


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault", ["hidden", "missing_tick", "missing_subject_id", "missing_signal"]
)
def test_invalid_adapter_output_cannot_reach_a_registered_specialist(
    isolated_workspace: IsolatedWorkspace, command: Command, fault: str
) -> None:
    ws = isolated_workspace
    doc = _document(ws, 3)
    pin = _pin(ws, doc)
    first, second = doc["attempts"]
    command(*_launch(ws, pin, first))

    def altered(observation: Observation) -> BaselineObservation:
        return _alter(sensor_reading(observation), fault)

    with (
        patch.object(harness, "sensor_reading", altered),
        patch.object(matched_review, "propose_review", wraps=propose_review) as static,
    ):
        rejected = command(*_launch(ws, pin, second), code=2)
    static.assert_not_called()
    assert "Matched review requires" in rejected["reason"]
    assert not (ws.root / "var/receipts" / (second["invocation_id"] + ".json")).exists()
    report = command("metrics", *pin, "--fairness-modes")
    valid, failed = report["attempts"]
    assert valid["status"] == "COMPLETED"
    assert failed["status"] == "FAILED" and failed["metrics"] is None
    assert report["completion_fraction"]["value"] == 0.5
    assert report["fairness_modes"]["eligible_controlled_pairs"] == 0
    assert report["paired_coordination"]["pairs"][0]["status"] == "partner_not_completed"
