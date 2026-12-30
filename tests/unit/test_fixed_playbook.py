"""Independent oracles for the fixed review rule and matched synthetic controls."""

import hashlib
import json
from itertools import product
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from conftest import CONFIG_ROOT

from pacd_sim.configuration import BaselineConfig, FixedPlaybookConfig
from pacd_sim.constants import (
    DIAGNOSTIC_BASELINE_FILES,
    DIAGNOSTIC_SCENARIO_FILES,
    PLAYBOOK_BASELINE_FILE,
    PLAYBOOK_FILES,
    diagnostic_pair_supported,
)
from pacd_sim.defenders.baselines.playbook import FixedPlaybook, PlaybookStep
from pacd_sim.defenders.baselines.static import propose_review
from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal
from pacd_sim.defenders.pacd.corroboration import CorroboratedReviewPlanner
from pacd_sim.harness import playbook as controls
from pacd_sim.harness.playbook import (
    PLAYBOOK_CASES,
    PLAYBOOK_ROLES,
    playbook_candidate,
    playbook_plan,
)
from pacd_sim.reproducibility.playbook import replay_playbook


def _reading(tick: int, subject: str | None = "a", signal: float = 0.75) -> BaselineObservation:
    return BaselineObservation(tick=tick, subject_id=subject, signal=signal)


def test_three_adjacent_ticks_distinguish_both_existing_rules() -> None:
    rule = FixedPlaybook()
    planner = CorroboratedReviewPlanner(suppress_repeats=False)
    readings = [_reading(t) for t in (0, 0, 1, 2, 2, 3, 5)]
    steps = [rule.observe(r) for r in readings]
    assert [s.consecutive_ticks for s in steps] == [1, 1, 2, 3, 3, 3, 1]
    assert [s.outcome for s in steps] == [
        "building_streak",
        "same_tick",
        "building_streak",
        "proposed",
        "same_tick",
        "proposed",
        "building_streak",
    ]
    assert [i for i, s in enumerate(steps) if s.proposal] == [3, 5]
    assert [i for i, r in enumerate(readings) if propose_review(r)] == list(range(7))
    assert [i for i, r in enumerate(readings) if planner.observe(r).proposal] == [2, 3, 4, 5, 6]
    assert FixedPlaybook().observe(readings[-1]).consecutive_ticks == 1


def test_subjects_ties_resets_and_backwards_time() -> None:
    rule = FixedPlaybook()
    for tick in (0, 1):
        assert rule.observe(_reading(tick, "a")).proposal is None
        assert rule.observe(_reading(tick, "b")).proposal is None
    with pytest.raises(ValueError, match="nondecreasing"):
        rule.observe(_reading(0, "a", 0.0))
    for invalid in ([], [_reading(1), _reading(0)]):
        with pytest.raises(ValueError, match="ordered delivery prefix"):
            replay_playbook(invalid)
    assert rule.observe(_reading(1, "b", 0.74999)) == ("below_threshold", 0, None)
    for subject in (None, "synthetic-unknown"):
        assert rule.observe(_reading(2, subject)) == ("no_subject", 0, None)
        assert replay_playbook([_reading(2, subject)]) == ("no_subject", 0, None)
    assert rule.observe(_reading(2, "b")) == ("building_streak", 1, None)
    assert rule.observe(_reading(2, "a")) == ("proposed", 3, ReviewProposal(target_id="a"))
    assert rule.observe(_reading(3, "b")) == ("building_streak", 2, None)
    assert rule.observe(_reading(4, "b")) == ("proposed", 3, ReviewProposal(target_id="b"))


def test_reconstruction_matches_every_prefix_of_short_mixed_sequences() -> None:
    for ticks in ((0, 1, 2, 3, 4), (0, 1, 1, 2, 3), (0, 1, 3, 4, 5)):
        for observations in product(("a", "b", "low"), repeat=len(ticks)):
            rule = FixedPlaybook()
            prefix: list[BaselineObservation] = []
            for tick, signal in zip(ticks, observations, strict=True):
                row = _reading(tick, "a", 0.0) if signal == "low" else _reading(tick, signal)
                prefix.append(row)
                assert replay_playbook(prefix) == rule.observe(row)


def _load(path: str) -> dict[str, Any]:
    result = yaml.safe_load((CONFIG_ROOT / path).read_bytes())
    assert isinstance(result, dict)
    return result


def _sha(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def test_catalogue_and_pinned_members_match_the_exact_source_inputs() -> None:
    inputs = _load("scenarios/diagnostic_guarded_benign.yaml")
    policy = _load("policies/diagnostic_safety.yaml")
    metrics = _load("metrics/diagnostic_episode_mission.yaml")
    seeds = _load("seeds/diagnostic_seeds.json")
    assert [name + ".yaml" for name in PLAYBOOK_CASES] == list(PLAYBOOK_FILES)
    assert DIAGNOSTIC_BASELINE_FILES.count(PLAYBOOK_BASELINE_FILE) == 1
    assert [
        name
        for name in DIAGNOSTIC_SCENARIO_FILES
        if diagnostic_pair_supported(name, PLAYBOOK_BASELINE_FILE)
    ] == ["diagnostic_guarded_benign.yaml", *PLAYBOOK_FILES]
    assert policy["execution_adapter"] == "simulated_only" and policy["network_enabled"] is False
    assert policy["allowed_action_types"] == ["isolate_session"]
    assert metrics["raw_event_format"] == "episode_mission_v1"

    plan = playbook_plan("a" * 40, [f"{i:032x}" for i in range(12)])
    assert plan.failure_audit == "raw_prefix_v1"
    assert len({a.invocation_id for a in plan.attempts}) == len(plan.attempts) == 12
    assert len({a.cell_id for a in plan.attempts}) == 6
    for filename in PLAYBOOK_FILES:
        assert DIAGNOSTIC_SCENARIO_FILES.count(filename) == 1
        assert [d for d in DIAGNOSTIC_BASELINE_FILES if diagnostic_pair_supported(filename, d)] == [
            "static_review.yaml",
            "fixed_playbook.yaml",
        ]
        script = _load("scenarios/" + filename)
        label = script["name"]
        assert filename == label + ".yaml"
        events = script["events"]
        assert [e["tick"] for e in events] == (
            [1, 1, 2, 4, 5] if label.endswith("_gap") else [1, 1, 2, 3, 4]
        )
        assert {e["kind"] for e in events} == {"benign_administrative"}
        assert {e["identity_id"] for e in events} == {"identity-guarded-user"}
        oversight = inputs["guarded_review"] | {
            "response": "deny" if label.endswith("_denied") else "approve"
        }
        assert script == inputs | {"events": events, "name": label, "guarded_review": oversight}
        assert _sha(script) == PLAYBOOK_CASES[label].scenario_sha256
        for role, condition in PLAYBOOK_ROLES.items():
            baseline = _load("defenders/" + role)
            assert baseline["name"] == condition
            assert baseline["observations"] == "synthetic_only"
            assert baseline["actions"] == "require_human_review"
            config = {
                "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
                "schema_version": "1.0",
                "protocol_version": "BOOTSTRAP_DRAFT_v1",
                "scenario": script,
                "safety_policy": policy,
                "baseline_definition": baseline,
                "metric_definition": metrics,
            }
            first, repeat = [
                a
                for a in plan.attempts
                if a.expected.scenario == label and a.expected.condition == condition
            ]
            assert first.cell_id == repeat.cell_id and first.expected == repeat.expected
            assert first.comparison_mode == repeat.comparison_mode == "controlled"
            assert first.retry_of is repeat.retry_of is None
            assert first.seed == repeat.seed == 424242 and first.seed in seeds["seeds"]
            assert first.expected.model_dump() == {
                "scenario": label,
                "condition": condition,
                "code_commit": "a" * 40,
                "config_sha256": _sha(config),
                "events_sha256": _sha(events),
                "seed_registry_sha256": _sha(seeds),
            }


@pytest.mark.negative
@pytest.mark.parametrize("playbook", [True, False])
def test_both_roles_have_the_same_closed_action_contract(playbook: bool) -> None:
    rule = FixedPlaybook() if playbook else None
    for change in (
        {"target_id": "b"},
        {"action_type": "isolate_session"},
        {"requested_authority": "automatic"},
        {"approval": True},
    ):
        altered = ReviewProposal(target_id="a").model_copy(update=change)
        with (
            patch.object(controls, "propose_review", return_value=altered),
            patch.object(
                FixedPlaybook, "observe", return_value=PlaybookStep("proposed", 3, altered)
            ),
            pytest.raises(ValueError, match="observed subject"),
        ):
            playbook_candidate(_reading(2), 3, "BOOTSTRAP_DRAFT_v1", rule)


@pytest.mark.negative
def test_no_null_role_alias_extra_privileges_or_reused_occurrences() -> None:
    definition = _load("defenders/fixed_playbook.yaml")
    with pytest.raises(ValueError, match="human-review action"):
        BaselineConfig.model_validate(definition | {"actions": "none"})
    for change in ({"actions": "isolate_session"}, {"mission_id": "unknown"}, {"approve": True}):
        with pytest.raises(ValueError):
            FixedPlaybookConfig.model_validate(definition | change)
    ids = [f"{i:032x}" for i in range(12)]
    for invalid in (ids[:-1], ids + ["f" * 32], ids[:-1] + ids[:1]):
        with pytest.raises(ValueError):
            playbook_plan("b" * 40, invalid)
