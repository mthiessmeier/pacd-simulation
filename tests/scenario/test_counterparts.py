"""Link native review rules across modes without repurposing a specialist pair."""

import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import DICTIONARY_METRIC_FILE
from pacd_sim.harness import run as harness
from pacd_sim.metrics import registered
from pacd_sim.metrics.counterparts import Deliveries, controlled_counterparts
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.verify import verify_run_with_summary

from .test_approval_burden import Command
from .test_comparison_plan import example
from .test_mission_allocation import CORROBORATED, STATIC, _inventory, _withheld
from .test_resource_audit import _args, _pin, _slot

FLAG = "--controlled-counterparts"
GUARDED = "diagnostic_guarded_adverse"


def _four(ws: IsolatedWorkspace) -> list[dict[str, Any]]:
    # Reverse the controlled order so a positional join cannot pass.
    slots = [
        _slot(ws, i, GUARDED, rule)
        for i, rule in enumerate((STATIC, CORROBORATED, CORROBORATED, STATIC), 1)
    ]
    for slot in slots[2:]:
        slot["comparison_mode"] = "controlled"
    return slots


def _read(ws: IsolatedWorkspace, command: Command, pin: list[str], name: str) -> dict[str, Any]:
    report = command("metrics", *pin, FLAG)
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    with (ws.root / f"counterparts-{name}.json").open("xb") as output:
        output.write(canonical_json_bytes(report))
    return report


@pytest.mark.reproducibility
def test_same_review_rules_across_modes_keep_real_deliveries_and_unmeasured_limits(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    slots = _four(ws)
    specialists = ["review_coordinated", "review_independent"]
    for rule in specialists:
        slots.append(_slot(ws, len(slots) + 1, GUARDED, rule))
        slots[-1].update(
            comparison_mode="controlled",
            coordination_pair={
                "pair_id": "specialists",
                "coordinated_config_sha256": slots[4]["expected"]["config_sha256"],
            },
        )
    # The same sensor values on another script or seed must not supply a partner.
    slots.append(_slot(ws, 7, "diagnostic_guarded_benign", STATIC))
    slots[-1].update(comparison_mode="controlled")
    slots.append(_slot(ws, 8, GUARDED, STATIC))
    slots[-1].update(comparison_mode="controlled", seed=424243)
    pin = _pin(ws, slots)
    before = _read(ws, command, pin, "unlaunched")["controlled_counterparts"]
    assert before["declared_system_pairs"] == 1
    assert before["matched_system_pairs"] == 0
    assert all(row["deliveries"] is None for row in before["attempts"])
    runs = {}
    rules = [STATIC, CORROBORATED, CORROBORATED, STATIC, *specialists, STATIC, STATIC]
    for i in (1, 0, 4, 5, 6, 7, 2):
        slot = slots[i]
        runs[i] = Path(
            command(*_args(ws, pin, slot, rules[i]), "--seed", str(slot["seed"]))["run_dir"]
        )
    partial = _read(ws, command, pin, "partial")
    assert partial["paired_coordination"]["pairs"][0]["status"] == "matched"
    view = partial["controlled_counterparts"]
    assert view["matched_system_pairs"] == 0
    assert view["system_pairs"][0]["reason"] == "missing_control_for_condition"
    assert view["system_pairs"][0]["controlled_attempts"] is None
    static = view["attempts"][0]
    assert static["corresponding_controls"] == []
    assert static["excluded_controls"] == {
        "arm-3": "different_condition",
        "arm-4": "attempt_not_completed",
        "arm-5": "different_condition",
        "arm-6": "different_condition",
        "arm-7": "different_scenario",
        "arm-8": "different_seed",
    }
    runs[3] = Path(command(*_args(ws, pin, slots[3], STATIC))["run_dir"])
    inventory = _inventory(ws.output_root)
    full = _read(ws, command, pin, "verified")
    assert command("metrics", *pin, FLAG) == full
    plain = command("metrics", *pin, "--resource-audit")
    assert {
        k: v for k, v in full.items() if k not in {"controlled_counterparts", "report_sha256"}
    } == {k: v for k, v in plain.items() if k != "report_sha256"}
    view = full["controlled_counterparts"]
    assert view["plan_sha256"] == pin[-1]
    assert view["matched_system_pairs"] == 1
    (pair,) = view["system_pairs"]
    assert pair["system_attempts"] == ["arm-1", "arm-2"]
    assert pair["controlled_attempts"] == {"arm-1": ["arm-4"], "arm-2": ["arm-3"]}
    assert pair["budget_review"]["capacity_parity"] is None
    assert set(pair["budget_review"]["unknown_fields"]) >= {
        "hardware_allocation",
        "memory_quota_bytes",
        "decision_cpu_quota_ns",
        "submission_opportunities_per_episode",
        "allocated_worker_policy_sha256",
    }
    assert pair["budget_review"]["differing_fields"] == []
    assert pair["differing_access"] == []
    expected = [
        {"tick": tick, "subject_id": "identity-guarded-user", "signal": 0.9}
        for tick in (2, 2, 3, 5)
    ]
    audit = full["resource_audit"]["attempts"]
    for i, member in enumerate(view["attempts"]):
        assert member["deliveries"] == {"count": 4, "sha256": canonical_sha256(expected)}
        assert member["attempt_id"] == audit[i]["attempt_id"] == slots[i]["attempt_id"]
        observation = audit[i]["observed"]
        for suffix in ("jsonl", "parquet"):
            raw = runs[i] / f"raw/events.{suffix}"
            assert (
                observation[f"raw_{suffix}_sha256"] == hashlib.sha256(raw.read_bytes()).hexdigest()
            )
        decisions = [
            json.loads(line) for line in (runs[i] / "raw/events.jsonl").read_bytes().splitlines()
        ]
        assert [
            json.loads(row["payload_json"])["observation_sha256"]
            for row in decisions
            if row["event_type"] in ("baseline_decision", "defender_decision")
        ] == [canonical_sha256(reading) for reading in expected]
    assert [row["observed"]["proposals"]["offered_proposals"] for row in audit[:4]] == [4, 2, 2, 4]
    # A physically different occurrence of the same static condition cannot replace a peer.
    with _withheld(
        ws, runs[3] / "raw/events.parquet", substitute=(runs[0] / "raw/events.parquet").read_bytes()
    ):
        bad = _read(ws, command, pin, "foreign-peer")
        assert bad["status_counts"]["INVALID"] == 1
        assert bad["resource_audit"]["attempts"][3]["observed"] is None
        assert bad["controlled_counterparts"]["matched_system_pairs"] == 0
    assert _inventory(ws.output_root) == inventory
    assert command("metrics", *pin, FLAG) == full
    _challenge_projections(Path(pin[1]), deepcopy(full))


def _challenge_projections(path: Path, report: dict[str, Any]) -> None:
    """Challenge the downstream join on copies, keeping the verified records untouched."""
    plan = ComparisonPlan.model_validate_json(path.read_bytes())
    resources = {r["attempt_id"]: r["observed"] for r in report["resource_audit"]["attempts"]}
    readings = {
        r["attempt_id"]: Deliveries(**r["deliveries"])
        for r in report["controlled_counterparts"]["attempts"]
    }

    def project() -> dict[str, Any]:
        return controlled_counterparts(
            plan, report["plan_sha256"], report["attempts"], resources, readings, mixed=False
        )

    # Neither a missing field nor three agreeing runtimes conceal the fourth.
    resources["arm-2"]["runtime"]["python_version"] = "UNAVAILABLE"
    resources["arm-4"]["runtime"]["python_version"] = "different"
    budget = project()["system_pairs"][0]["budget_review"]
    assert budget["capacity_parity"] is None
    assert budget["differing_fields"] == ["python_version"]
    assert "python_version" in budget["unknown_fields"]
    # Equal deliveries on each side within a condition cannot hide a between-rule change.
    original = readings["arm-1"]
    readings["arm-1"] = readings["arm-4"] = replace(original, sha256="a" * 64)
    mismatch = project()["system_pairs"][0]
    assert mismatch["reason"] == "different_system_deliveries"
    assert mismatch["controlled_attempts"] is None
    readings["arm-1"] = readings["arm-4"] = original
    resources["arm-4"]["proposals"]["decision_rows_by_source"] = {"defenders.pacd.corroboration": 4}
    assert project()["attempts"][0]["excluded_controls"]["arm-4"] == "unverified_decision_coverage"
    report["attempts"][0]["mode_binding"]["mode"] = "controlled"
    changed = project()
    assert changed["attempts"][0]["exclusion"] == "missing_or_inconsistent_condition_evidence"
    assert changed["system_pairs"][0]["reason"] == "system_condition_ineligible"


@pytest.mark.negative
def test_retry_cannot_repair_original_or_hide_inconsistent_readings(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    slots = _four(ws)
    slots.append(_slot(ws, 5, GUARDED, STATIC))
    slots[4].update(cell_id="cell-1", retry_of="arm-1")
    slots.append(_slot(ws, 6, GUARDED, STATIC))
    slots[5].update(comparison_mode="controlled")
    pin = _pin(ws, slots, failure_audit="raw_prefix_v1")
    with patch.object(harness, "summarize_raw_events", side_effect=RuntimeError("after raw")):
        command(*_args(ws, pin, slots[0], STATIC), code=1)
    for i in (1, 2, 3, 4, 5):
        rule = CORROBORATED if i in (1, 2) else STATIC
        command(*_args(ws, pin, slots[i], rule))
    full = _read(ws, command, pin, "retry")
    view = full["controlled_counterparts"]
    assert full["attempts"][0]["status"] == "FAILED"
    assert full["attempts"][4]["retry_of"] == "arm-1"
    assert view["attempts"][0]["deliveries"] is None
    assert view["matched_system_pairs"] == 1 and view["declared_system_pairs"] == 2
    original, retry = view["system_pairs"]
    assert original["reason"] == "system_attempt_not_completed"
    assert original["controlled_attempts"] is None
    assert retry["controlled_attempts"] == {"arm-2": ["arm-3"], "arm-5": ["arm-4", "arm-6"]}

    def changed(*args: Any, **kwargs: Any) -> Any:
        result, summary = verify_run_with_summary(*args, **kwargs)
        binding = result.mode_binding
        if (
            summary is not None
            and binding is not None
            and binding.mode == "controlled"
            and binding.contract.condition == "static_signal_review_v1"
        ):
            observations = summary.observations
            replacement = observations[0].model_copy(update={"signal": 0.8})
            summary = replace(summary, observations=(replacement, *observations[1:]))
        return result, summary

    with patch.object(registered, "verify_run_with_summary", changed):
        challenged = command("metrics", *pin, FLAG)["controlled_counterparts"]
    assert challenged["matched_system_pairs"] == 0
    assert challenged["attempts"][4]["excluded_controls"]["arm-4"] == "different_deliveries"
    # A fresh allocation with the same roles and inputs cannot cite these receipts.
    substituted = deepcopy(slots)
    substituted[2]["cell_id"] = "elsewhere"
    other = _pin(ws, substituted, failure_audit="raw_prefix_v1")
    invalid = _read(ws, command, other, "foreign-plan")
    assert invalid["status_counts"]["INVALID"] == 6
    assert invalid["controlled_counterparts"]["declared_system_pairs"] == 2
    assert all(m["deliveries"] is None for m in invalid["controlled_counterparts"]["attempts"])
    assert command("metrics", *pin, FLAG) == full


@pytest.mark.negative
def test_access_asymmetry_and_mixed_or_legacy_inputs_never_imply_equalization(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    rules = ["diagnostic_baseline", STATIC, STATIC, "diagnostic_baseline"]
    slots = [_slot(ws, i, "diagnostic_identity_smoke", rule) for i, rule in enumerate(rules, 1)]
    for slot in slots[2:]:
        slot["comparison_mode"] = "controlled"
    slots.append(_slot(ws, 5, GUARDED, STATIC))
    slots.append(
        _slot(ws, 6, "diagnostic_identity_smoke", "diagnostic_baseline", DICTIONARY_METRIC_FILE)
    )
    pin = _pin(ws, slots)
    for i, rule in enumerate(rules):
        command(*_args(ws, pin, slots[i], rule))
    result = _read(ws, command, pin, "unequal-actions")
    view = result["controlled_counterparts"]
    (pair,) = view["system_pairs"]
    assert pair["reason"] == "different_access"
    assert pair["differing_access"] == ["actions"]
    assert pair["controlled_attempts"] is None
    assert view["attempts"][4]["unpaired_reason"] == "no_distinct_condition_in_context"
    assert view["attempts"][5]["unpaired_reason"] == "no_native_contract"
    assert [
        m["observed"]["proposals"]["offered_proposals"]
        for m in result["resource_audit"]["attempts"][:2]
    ] == [None, 1]
    run = command(*_args(ws, pin, slots[-1], "diagnostic_baseline", DICTIONARY_METRIC_FILE))
    mixed = _read(ws, command, pin, "mixed")["controlled_counterparts"]
    assert mixed["system_pairs"][0]["reason"] == "incompatible_metric_definitions"
    assert mixed["matched_system_pairs"] == 0
    assert mixed["declared_system_pairs"] == 1
    command("metrics", run["run_dir"], FLAG, code=2)


def test_counterparts_are_opt_in_and_pin_required(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    legacy = example(ws)
    legacy["attempts"][0].update(comparison_mode="system_level", cell_id="legacy")
    path = ws.root / "legacy.json"
    path.write_bytes(canonical_json_bytes(legacy))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(legacy)]
    command("metrics", *args[:2], FLAG, code=2)
    command("metrics", *args[:-1], "0" * 64, FLAG, code=2)
    command("metrics", "--register", str(path), FLAG, code=2)
    with pytest.raises(ValueError, match="pinned comparison plan"):
        registered.registered_metrics(
            path, ws.root, ws.repo_root, None, include_controlled_counterparts=True
        )
    plain = command("metrics", *args)
    assert "controlled_counterparts" not in plain and "resource_audit" not in plain
    view = command("metrics", *args, FLAG)["controlled_counterparts"]
    assert view["matched_system_pairs"] == view["declared_system_pairs"] == 0
    assert view["attempts"][0]["unpaired_reason"] == "no_native_contract"
    assert command("metrics", *args) == plain


@pytest.mark.negative
def test_same_named_rule_with_a_changed_definition_is_refused_before_allocation(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    slots = _four(ws)
    # The common context deliberately excludes the condition definition.
    # Its own pin must survive the cross-mode comparison.
    slots[3]["expected"]["condition_contract"]["definition_sha256"] = "0" * 64
    slots[2]["expected"]["seed_registry_sha256"] = "1" * 64
    pin = _pin(ws, slots)
    before = command("metrics", *pin, FLAG)["controlled_counterparts"]
    first, second = before["attempts"][:2]
    assert first["excluded_controls"]["arm-4"] == "different_condition_inputs"
    assert second["excluded_controls"]["arm-3"] == "different_seed_registry_sha256"
    command(*_args(ws, pin, slots[3], STATIC), code=2)
    command(*_args(ws, pin, slots[2], CORROBORATED), code=2)
    assert not (ws.root / "var/invocations").exists()
    assert command("metrics", *pin, FLAG)["controlled_counterparts"] == before
