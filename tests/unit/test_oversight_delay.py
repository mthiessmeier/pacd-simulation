"""Rebuild the matched controls independently from their source YAML."""

import hashlib
import json
from typing import Any

import pytest
import yaml
from conftest import CONFIG_ROOT

from pacd_sim.constants import (
    DIAGNOSTIC_BASELINE_FILES,
    DIAGNOSTIC_SCENARIO_FILES,
    OVERSIGHT_FILES,
    diagnostic_pair_supported,
)
from pacd_sim.harness.oversight_delay import OVERSIGHT_CASES, oversight_delay_plan


def _load(name: str) -> dict[str, Any]:
    content = yaml.safe_load((CONFIG_ROOT / name).read_bytes())
    assert isinstance(content, dict)
    return content


def _sha(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def test_only_declared_oversight_and_script_name_change() -> None:
    seed_file = _load("seeds/diagnostic_seeds.json")
    policy = _load("policies/diagnostic_safety.yaml")
    defender = _load("defenders/pacd_corroborated_review.yaml")
    metric = _load("metrics/diagnostic_episode_mission.yaml")
    assert policy["execution_adapter"] == "simulated_only" and policy["network_enabled"] is False
    assert policy["allowed_action_types"] == ["isolate_session"]
    assert defender["name"] == "pacd_corroborated_review_v1"
    assert defender["observations"] == "synthetic_only"
    assert defender["actions"] == "require_human_review"
    assert metric["raw_event_format"] == "episode_mission_v1"
    ids = [f"{i:032x}" for i in range(1, 6)]
    plan = oversight_delay_plan("b" * 40, ids)
    assert plan.failure_audit == "raw_prefix_v1"
    assert [a.invocation_id for a in plan.attempts] == ids
    assert len({a.cell_id for a in plan.attempts}) == 5
    assert [a.expected.scenario + ".yaml" for a in plan.attempts] == list(OVERSIGHT_FILES)
    assert len({a.expected.events_sha256 for a in plan.attempts}) == 1
    assert len({a.oversight_sha256 for a in OVERSIGHT_CASES.values()}) == 5
    template = _load("scenarios/diagnostic_oversight_approve_zero.yaml")
    prior = _load("scenarios/diagnostic_review_burden.yaml")
    assert {k: v for k, v in template.items() if k not in ("events", "name", "guarded_review")} == {
        k: v for k, v in prior.items() if k not in ("events", "name", "guarded_review")
    }
    assert template["actions"] == []
    assert template["telemetry"] == {"noise_standard_deviation": 0.0, "delay_ticks": 1}
    assert [(e["tick"], e["identity_id"]) for e in template["events"]] == [
        (1, "identity-a"),
        (2, "identity-a"),
        (2, "identity-b"),
        (3, "identity-b"),
    ]
    assert {e["kind"] for e in template["events"]} == {"benign_administrative"}
    for slot, delay, response in zip(
        plan.attempts, (0, 2, 6, 0, 2), ("approve",) * 3 + ("deny",) * 2, strict=True
    ):
        timing = {0: "zero", 2: "normal", 6: "long"}[delay]
        name = f"diagnostic_oversight_{response}_{timing}"
        filename = name + ".yaml"
        assert DIAGNOSTIC_SCENARIO_FILES.count(filename) == 1
        assert {
            role for role in DIAGNOSTIC_BASELINE_FILES if diagnostic_pair_supported(filename, role)
        } == {"pacd_corroborated_review.yaml"}
        oversight = {
            "capacity": 2,
            "delay_ticks": delay,
            "validity_ticks": 4,
            "end_tick": 8,
            "response": response,
            "rollback": False,
            "matched_signal_mean": 0.9,
            "decision_brief": "operator-preview-v1",
        }
        script = _load("scenarios/" + filename)
        assert script == template | {"name": name, "guarded_review": oversight}
        case = OVERSIGHT_CASES[name]
        assert case.oversight_sha256 == _sha(oversight) and case.scenario_sha256 == _sha(script)
        assert case.config_sha256 == _sha(
            {
                "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
                "schema_version": "1.0",
                "protocol_version": "BOOTSTRAP_DRAFT_v1",
                "scenario": script,
                "safety_policy": policy,
                "baseline_definition": defender,
                "metric_definition": metric,
            }
        )
        assert slot.seed == 424242 and slot.seed in seed_file["seeds"]
        assert slot.comparison_mode == "controlled"
        assert slot.expected.model_dump() == {
            "scenario": name,
            "condition": defender["name"],
            "events_sha256": _sha(script["events"]),
            "config_sha256": case.config_sha256,
            "seed_registry_sha256": _sha(seed_file),
            "code_commit": "b" * 40,
        }


@pytest.mark.negative
def test_invalid_invocation_sets() -> None:
    ids = [f"{i:032x}" for i in range(1, 6)]
    for keys in (ids[:-1], ids + ["e" * 32], ids[:-1] + [ids[0]], ids[:-1] + ["bad"]):
        with pytest.raises(ValueError):
            oversight_delay_plan("b" * 40, keys)
