"""Independent checks of the prospective script registry and all role assignments."""

from typing import Any

import pytest
import yaml
from conftest import CONFIG_ROOT

from pacd_sim.constants import (
    DEFAULT_SEED_FILE,
    DIAGNOSTIC_BASELINE_FILES,
    DIAGNOSTIC_SCENARIO_FILES,
    MISSION_METRIC_FILE,
    SINGLE_REVIEW_FILES,
    diagnostic_pair_supported,
)
from pacd_sim.harness.single_review import REVIEW_CASES, REVIEW_ROLES, single_review_plan
from pacd_sim.reproducibility.canonical import canonical_sha256


def _load(name: str) -> dict[str, Any]:
    result = yaml.safe_load((CONFIG_ROOT / name).read_bytes())
    assert isinstance(result, dict)
    return result


def test_registry_pins_allocation_opportunity_authority_and_measurement() -> None:
    policy = _load("policies/diagnostic_safety.yaml")
    metric = _load(f"metrics/{MISSION_METRIC_FILE}")
    registry = _load(f"seeds/{DEFAULT_SEED_FILE}")
    assert metric["raw_event_format"] == "episode_mission_v1"
    assert policy["execution_adapter"] == "simulated_only" and policy["network_enabled"] is False
    assert policy["allowed_action_types"] == ["isolate_session"]
    assert list(REVIEW_ROLES.items()) == [
        ("static_review.yaml", "static_signal_review_v1"),
        ("pacd_corroborated_review.yaml", "pacd_corroborated_review_v1"),
    ]
    assert [name + ".yaml" for name in REVIEW_CASES] == list(SINGLE_REVIEW_FILES)
    assert all(DIAGNOSTIC_SCENARIO_FILES.count(name) == 1 for name in SINGLE_REVIEW_FILES)
    commit = "f" * 40
    ids = [f"{i:032x}" for i in range(1, 5)]
    plan = single_review_plan(commit, ids)
    assert plan.failure_audit == "raw_prefix_v1"
    assert [a.invocation_id for a in plan.attempts] == ids
    assert len({a.cell_id for a in plan.attempts}) == 4
    scripts = []
    for i, (label, kind) in enumerate(
        (("adverse", "simulated_adversary"), ("benign", "benign_administrative"))
    ):
        name = f"diagnostic_single_{label}"
        script = _load(f"scenarios/{name}.yaml")
        old = _load(f"scenarios/diagnostic_guarded_{label}.yaml")
        assert len(old["events"]) == 4
        assert script == old | {"name": name, "events": old["events"][:1]}
        assert script["events"] == [
            {
                "id": "event-guarded-first",
                "tick": 1,
                "kind": kind,
                "identity_id": "identity-guarded-user",
            }
        ]
        assert script["telemetry"] == {"noise_standard_deviation": 0.0, "delay_ticks": 1}
        assert script["guarded_review"] == {
            "capacity": 1,
            "delay_ticks": 2,
            "validity_ticks": 4,
            "end_tick": 8,
            "response": "approve",
            "rollback": False,
            "matched_signal_mean": 0.9,
        }
        assert script["missions"] == [{"id": "mission-guarded-core", "criticality": 0.8}]
        assert script["actions"] == []
        assert canonical_sha256(script) == REVIEW_CASES[name].scenario_sha256
        assert canonical_sha256(script["events"]) == REVIEW_CASES[name].events_sha256
        assert {
            role
            for role in DIAGNOSTIC_BASELINE_FILES
            if diagnostic_pair_supported(name + ".yaml", role)
        } == set(REVIEW_ROLES)
        for j, (filename, role) in enumerate(REVIEW_ROLES.items()):
            defender = _load("defenders/" + filename)
            assert defender["name"] == role
            assert defender["observations"] == "synthetic_only"
            assert defender["actions"] == "require_human_review"
            bundle = {
                "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
                "schema_version": "1.0",
                "protocol_version": "BOOTSTRAP_DRAFT_v1",
                "scenario": script,
                "safety_policy": policy,
                "baseline_definition": defender,
                "metric_definition": metric,
            }
            slot = plan.attempts[2 * i + j]
            assert slot.seed == 424242 and slot.seed in registry["seeds"]
            assert slot.comparison_mode == "controlled"
            assert slot.expected.model_dump() == {
                "scenario": name,
                "condition": role,
                "events_sha256": canonical_sha256(script["events"]),
                "config_sha256": canonical_sha256(bundle),
                "seed_registry_sha256": canonical_sha256(registry),
                "code_commit": commit,
            }
        scripts.append(script)
    assert {k: v for k, v in scripts[0].items() if k not in ("name", "events")} == {
        k: v for k, v in scripts[1].items() if k not in ("name", "events")
    }
    assert len({a.expected.events_sha256 for a in plan.attempts}) == 2
    assert len({a.expected.config_sha256 for a in plan.attempts}) == 4


@pytest.mark.negative
def test_missing_duplicate_or_surplus_invocation_keys_fail_before_plan_use() -> None:
    ids = [f"{i:032x}" for i in range(1, 5)]
    for invalid in (ids[:-1], ids + ["e" * 32], [*ids[:3], ids[0]], [*ids[:3], "bad"]):
        with pytest.raises(ValueError):
            single_review_plan("a" * 40, invalid)
