"""Check the predeclared inputs independently of the sensing selector and outcome readers."""

from typing import Any

import pytest
import yaml
from conftest import CONFIG_ROOT

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import (
    DIAGNOSTIC_BASELINE_FILES,
    DIAGNOSTIC_SCENARIO_FILES,
    VARIATION_BASELINE_FILES,
    WEAK_NEED_FILES,
    diagnostic_pair_supported,
    policy_file_for_scenario,
)
from pacd_sim.harness.variation_regimes import (
    VARIATION_CASES,
    check_variation_plan,
    variation_plan,
)
from pacd_sim.reproducibility.canonical import canonical_sha256

IDS = [f"{i:032x}" for i in range(1, 13)]


def _load(path: str) -> dict[str, Any]:
    data = yaml.safe_load((CONFIG_ROOT / path).read_bytes())
    assert isinstance(data, dict)
    return data


def test_change_one_factor_per_step_at_fixed_exposure_and_authority() -> None:
    source = _load("scenarios/diagnostic_sensing_nominal.yaml")
    roles = ("sensing_fixed.yaml", "sensing_adaptive.yaml", "sensing_disabled.yaml")
    assert roles == VARIATION_BASELINE_FILES
    assert len(source["events"]) == 4 and source["actions"] == []
    assert {e["kind"] for e in source["events"]} == {"benign_administrative"}
    assert source["telemetry"] == {"noise_standard_deviation": 0.0, "delay_ticks": 1}
    assert source["guarded_review"] == {
        "capacity": 1,
        "delay_ticks": 2,
        "validity_ticks": 4,
        "end_tick": 8,
        "response": "approve",
        "rollback": False,
        "matched_signal_mean": 0.86,
    }
    seeds = _load("seeds/diagnostic_seeds.json")
    policy = _load("policies/diagnostic_sensing.yaml")
    metrics = _load("metrics/diagnostic_episode_mission.yaml")
    assert policy["allowed_action_types"] == ["switch_sensing_profile"]
    assert policy["execution_adapter"] == "simulated_only" and policy["network_enabled"] is False
    assert metrics["raw_event_format"] == "episode_mission_v1"
    assert 424242 in seeds["seeds"]
    plan = variation_plan("a" * 40, IDS)
    assert (
        plan.failure_audit == "raw_prefix_v1" and plan.evidence_label == "NON_REPORTABLE_DIAGNOSTIC"
    )
    assert [a.invocation_id for a in plan.attempts] == IDS
    assert len({a.cell_id for a in plan.attempts}) == 12
    cases = [
        ("nominal", 0.25, 0.25, 0.86),
        ("costly", 0.95, 0.25, 0.86),
        ("transparent", 0.95, 1.0, 0.86),
        ("redundant", 0.95, 1.0, 0.9),
    ]
    assert list(VARIATION_CASES) == [f"diagnostic_sensing_{case[0]}" for case in cases]
    assert tuple(f"{n}.yaml" for n in list(VARIATION_CASES)[2:]) == WEAK_NEED_FILES
    for i, (label, price, detectability, signal) in enumerate(cases):
        name = f"diagnostic_sensing_{label}"
        filename = f"{name}.yaml"
        scenario = _load(f"scenarios/{filename}")
        assert scenario == source | {
            "name": name,
            "guarded_review": source["guarded_review"] | {"matched_signal_mean": signal},
            "sensing_operator": {
                "switch_cost": price,
                "budget": 1.0,
                "detectability": detectability,
            },
        }
        assert canonical_sha256(scenario) == VARIATION_CASES[name].scenario_sha256
        assert DIAGNOSTIC_SCENARIO_FILES.count(filename) == 1
        assert policy_file_for_scenario(filename) == "diagnostic_sensing.yaml"
        allowed = {f for f in DIAGNOSTIC_BASELINE_FILES if diagnostic_pair_supported(filename, f)}
        assert allowed == set(roles) | (
            {"sensing_scheduled.yaml", "sensing_contextual.yaml"} if i < 2 else set()
        )
        for j, role in enumerate(roles):
            slot = plan.attempts[3 * i + j]
            defender = _load(f"defenders/{role}")
            assert defender["observations"] == "synthetic_only"
            assert defender["actions"] == "require_human_review"
            bundle = {
                "schema_version": "1.0",
                "protocol_version": "BOOTSTRAP_DRAFT_v1",
                "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
                "scenario": scenario,
                "baseline_definition": defender,
                "safety_policy": policy,
                "metric_definition": metrics,
            }
            assert slot.seed == 424242 and slot.comparison_mode == "controlled"
            assert slot.expected.model_dump() == {
                "scenario": name,
                "condition": defender["name"],
                "code_commit": "a" * 40,
                "config_sha256": canonical_sha256(bundle),
                "events_sha256": canonical_sha256(source["events"]),
                "seed_registry_sha256": canonical_sha256(seeds),
            }
            assert check_variation_plan(plan, slot, name)


@pytest.mark.negative
def test_incomplete_or_misbound_grid_fails_even_for_an_unchanged_selected_slot() -> None:
    for invalid in (IDS[:-1], [*IDS, "f" * 32], [*IDS[:-1], IDS[0]], [*IDS[:-1], "bad"]):
        with pytest.raises(ValueError):
            variation_plan("a" * 40, invalid)
    plan = variation_plan("a" * 40, IDS)
    first = plan.attempts[0]
    for field, changed in (
        ("missing", None),
        ("duplicate", None),
        ("seed", 424243),
        ("comparison_mode", "system_level"),
        ("condition", "sensing_scheduled_v1"),
        ("scenario", first.expected.scenario),
        ("config_sha256", first.expected.config_sha256),
        ("code_commit", "b" * 40),
        ("events_sha256", "1" * 64),
        ("seed_registry_sha256", "2" * 64),
    ):
        data = plan.model_dump(mode="json")
        members = data["attempts"]
        if field == "missing":
            members.pop()
        elif field == "duplicate":
            members[-1]["expected"] = members[0]["expected"]
        elif field in {"seed", "comparison_mode"}:
            members[-1][field] = changed
        else:
            members[-1]["expected"][field] = changed
        with pytest.raises(ValueError, match="all three roles"):
            check_variation_plan(
                ComparisonPlan.model_validate(data), first, first.expected.scenario
            )
