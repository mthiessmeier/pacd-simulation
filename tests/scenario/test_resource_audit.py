"""Pinned per-attempt resource records across asymmetric diagnostic conditions."""

import hashlib
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import (
    DEFAULT_METRIC_FILE,
    DICTIONARY_METRIC_FILE,
    MODE_METRIC_FILE,
    PROCESS_METRIC_FILE,
    RESOURCE_METRIC_FILE,
)
from pacd_sim.harness import run as harness
from pacd_sim.harness.run import load_yaml_config, validate_diagnostic_configuration_files
from pacd_sim.metrics.registered import registered_metrics
from pacd_sim.metrics.resource_audit import resource_audit, verified_resource_observation
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command
from .test_paired_coordination import launch, paired_plan


def _slot(
    ws: IsolatedWorkspace, i: int, scenario: str, defender: str, metric: str = MODE_METRIC_FILE
) -> dict[str, Any]:
    facts = validate_diagnostic_configuration_files(
        ws.repo_root,
        scenario_file=scenario + ".yaml",
        defender_file=defender + ".yaml",
        metric_file=metric,
    )
    script = load_yaml_config(ws.config_root / "scenarios" / f"{scenario}.yaml")
    baseline = load_yaml_config(ws.config_root / "defenders" / f"{defender}.yaml")
    inputs: dict[str, object] = {
        "scenario": script["name"],
        "condition": baseline["name"],
        "code_commit": git_commit(ws.repo_root),
        "config_sha256": facts["config_hash"],
        "events_sha256": canonical_sha256(script["events"]),
        "seed_registry_sha256": facts["seed_registry_hash"],
    }
    if metric == MODE_METRIC_FILE:
        inputs["condition_contract"] = {
            "condition": baseline["name"],
            "definition_sha256": facts["baseline_definition_hash"],
            "comparison_context_sha256": facts["comparison_context_sha256"],
            "observations": baseline["observations"],
            "actions": baseline["actions"],
        }
    if metric == DICTIONARY_METRIC_FILE:
        inputs["metric_dictionary_sha256"] = facts["metric_dictionary_sha256"]
    return {
        "attempt_id": f"arm-{i}",
        "invocation_id": f"{i:032x}",
        "cell_id": f"cell-{i}",
        "comparison_mode": "system_level",
        "seed": 424242,
        "expected": inputs,
    }


def _pin(ws: IsolatedWorkspace, slots: list[dict[str, Any]], **extra: object) -> list[str]:
    plan = ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v3",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "attempts": slots,
            **extra,
        }
    )
    digest = canonical_sha256(plan)
    path = ws.root / f"resources-{digest[:12]}.json"
    path.write_bytes(canonical_json_bytes(plan))
    return ["--plan", str(path), "--plan-sha256", digest]


def _args(
    ws: IsolatedWorkspace,
    pin: list[str],
    slot: dict[str, Any],
    defender: str,
    metric: str = MODE_METRIC_FILE,
) -> list[str]:
    return [
        "diagnostic",
        *pin,
        "--invocation-id",
        slot["invocation_id"],
        "--scenario",
        str(ws.config_root / "scenarios" / (slot["expected"]["scenario"] + ".yaml")),
        "--baseline",
        str(ws.config_root / "defenders" / f"{defender}.yaml"),
        "--metrics",
        str(ws.config_root / "metrics" / metric),
    ]


@pytest.mark.reproducibility
def test_native_resource_observations_preserve_unlike_conditions(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    choices = [
        ("diagnostic_identity_smoke", "diagnostic_baseline"),
        ("diagnostic_identity_smoke", "static_review"),
        ("diagnostic_guarded_adverse", "static_review"),
        ("diagnostic_guarded_adverse", "pacd_corroborated_review"),
        ("diagnostic_sensing_nominal", "sensing_contextual"),
    ]
    slots = [_slot(ws, i, *pair) for i, pair in enumerate(choices, 1)]
    pin = _pin(ws, slots)
    runs = [
        Path(command(*_args(ws, pin, slot, defender))["run_dir"])
        for slot, (_, defender) in zip(slots, choices, strict=True)
    ]
    plain = command("metrics", *pin, "--fairness-modes")
    assert "resource_audit" not in plain
    command("metrics", *pin, "--paired-resources", code=2)
    result = command("metrics", *pin, "--fairness-modes", "--resource-audit")
    assert result["attempts"] == plain["attempts"]
    assert result["fairness_modes"] == plain["fairness_modes"]
    audit = result["resource_audit"]
    assert audit["plan_sha256"] == pin[-1]
    assert audit["controlled_pairs"] == []
    assert len(audit["attempts"]) == 5
    for attempt, run in zip(audit["attempts"], runs, strict=True):
        assert attempt["mode"] == "system_level" and attempt["run_id"] == run.name
        assert attempt["status"] == "COMPLETED"
        assert attempt["verified_mode_basis"] == "verified_manifest"
        observed = attempt["observed"]
        manifest = run / "manifest.json"
        document = json.loads(manifest.read_bytes())
        assert observed["manifest_sha256"] == hashlib.sha256(manifest.read_bytes()).hexdigest()
        assert (
            observed["access"] == attempt["declared_access"] == document["mode_binding"]["contract"]
        )
        assert observed["raw_semantic_sha256"] == document["raw_semantic_hash"]
        for suffix in ("jsonl", "parquet"):
            raw = run / "raw" / f"events.{suffix}"
            assert observed[f"raw_{suffix}_sha256"] == hashlib.sha256(raw.read_bytes()).hexdigest()
        assert observed["runtime"]["cpu_worker_count"] == document["cpu_worker_count"] == 1
        assert observed["measurements"]["episode_cpu_ns"] is None
        assert observed["measurements"]["cpu_unit"] is None
        assert observed["measurements"]["episode_cpu_status"] == "no_resource_profile"
        assert observed["measurements"]["decision_cpu_total_ns"] is None
        assert observed["measurements"]["peak_status"] == "no_resource_profile"
        assert observed["measurements"]["peak_resident_bytes"] is None
        assert observed["planning_budget"]["decision_cpu_quota_ns"] is None
        assert observed["hardware_allocation"] is None
    proposals = [r["observed"]["proposals"] for r in audit["attempts"]]
    assert [p["decision_rows_by_source"] for p in proposals] == [
        {},
        {"defenders.baselines.static": 2},
        {"defenders.baselines.static": 4},
        {"defenders.pacd.corroboration": 4},
        {"polymorphism.selection": 4},
    ]
    assert proposals[0]["candidate_rows_by_proposer"] == {
        "defender-pacd-diagnostic": 1,
        "diagnostic-safety-probe": 2,
    }
    assert [
        (p["offered_proposals"], p["duplicate_suppressed"], p["submitted_proposals"])
        for p in proposals
    ] == [(None, None, None), (1, 0, 1), (4, 3, 1), (2, 1, 1), (1, 0, 1)]
    assert proposals[-1]["observed_sensing_opportunities"] == 1
    assert proposals[-1]["observed_submission_opportunities"] is None
    assert audit["attempts"][-1]["observed"]["modeled_switch_budget"] == 1.0
    assert [(g["attempt_ids"], g["differing_access"]) for g in audit["system_level_contexts"]] == [
        (["arm-1", "arm-2"], ["actions"]),
        (["arm-3", "arm-4"], []),
    ]
    assert result["report_sha256"] == canonical_sha256(
        {k: v for k, v in result.items() if k != "report_sha256"}
    )
    assert result == command("metrics", *pin, "--fairness-modes", "--resource-audit")
    # Simulate a runtime mismatch and a missing field on data copies only.
    plan = ComparisonPlan.model_validate_json(Path(pin[1]).read_bytes())
    data = {a["attempt_id"]: a["observed"] for a in audit["attempts"]}
    data["arm-3"]["runtime"].update(lockfile_sha256="UNAVAILABLE", python_version="different")
    projected: Any = resource_audit(plan, pin[-1], result["attempts"], data, [], mixed=False)
    runtime = projected["system_level_contexts"][1]
    assert runtime["differing_runtime_fields"] == ["python_version"]
    assert runtime["unavailable_runtime_fields"] == ["lockfile_sha256"]


def test_sensing_opportunity_and_zero_delivery_counts(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    choices = [
        ("diagnostic_sensing_nominal", f"sensing_{variant}")
        for variant in ("fixed", "adaptive", "disabled", "scheduled", "contextual")
    ]
    choices.append(("diagnostic_sensor_blackout", "static_review"))
    slots = [_slot(ws, i, *pair) for i, pair in enumerate(choices, 1)]
    pin = _pin(ws, slots)
    for slot, (_, defender) in zip(slots, choices, strict=True):
        command(*_args(ws, pin, slot, defender))
    audit = command("metrics", *pin, "--resource-audit")["resource_audit"]
    assert [context["attempt_ids"] for context in audit["system_level_contexts"]] == [
        [slot["attempt_id"] for slot in slots[:-1]]
    ]
    for arm in audit["attempts"][:-1]:
        observation = arm["observed"]
        assert observation["planning_budget"]["submission_opportunities_per_episode"] is None
        assert observation["proposals"]["observed_sensing_opportunities"] == 1
        assert observation["measurements"]["episode_cpu_status"] == "no_resource_profile"
    empty = audit["attempts"][-1]["observed"]["proposals"]
    assert empty["basis"] == "review_decisions"
    assert (
        empty["decision_count"] == empty["offered_proposals"] == empty["submitted_proposals"] == 0
    )
    assert empty["candidate_rows_by_proposer"] == {}


def test_missing_allocations_retries_and_mode_substitution(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    slots = [_slot(ws, i, "diagnostic_sensing_nominal", "sensing_disabled") for i in (1, 2)]
    slots[1].update(cell_id="cell-1", retry_of="arm-1")
    policy = {
        "profile": "dedicated_spawn_v1",
        "wall_seconds": 90,
        "start_method": "spawn",
        "terminate_grace_seconds": 5,
        "kill_grace_seconds": 5,
    }
    declared = _pin(ws, slots, worker_policy=policy)
    initial = command("metrics", *declared, "--resource-audit")["resource_audit"]
    assert initial["declared_worker_policy"] == policy
    assert all(
        a["allocated_worker_policy_sha256"] is None and a["observed"] is None
        for a in initial["attempts"]
    )
    pin = _pin(ws, slots)
    with patch.object(harness, "_run_diagnostic_worker", side_effect=RuntimeError("synthetic")):
        command(*_args(ws, pin, slots[0], "sensing_disabled"), code=1)
    result = command(*_args(ws, pin, slots[1], "sensing_disabled"))
    first, second = command("metrics", *pin, "--resource-audit")["resource_audit"]["attempts"]
    assert first["status"] == "FAILED" and first["observed"] is None
    assert second["retry_of"] == first["attempt_id"] and second["status"] == "COMPLETED"
    zero = second["observed"]["proposals"]
    assert zero["offered_proposals"] == zero["submitted_proposals"] == 0
    assert zero["observed_sensing_opportunities"] == 1
    assert zero["observed_submission_opportunities"] is None
    for args in ([str(result["run_dir"])], ["--register", pin[1]], pin[:2], [*pin[:-1], "0" * 64]):
        assert "resource_audit" not in command("metrics", *args, "--resource-audit", code=2)
    with pytest.raises(ValueError, match="pinned comparison plan"):
        registered_metrics(
            Path(pin[1]), ws.root, ws.repo_root, pin[-1], include_resource_audit=True
        )
    for slot in slots:
        slot["comparison_mode"] = "controlled"
    substituted = command("metrics", *_pin(ws, slots), "--resource-audit")
    assert all(a["metrics"] is None for a in substituted["attempts"])
    for a in substituted["resource_audit"]["attempts"]:
        assert a["status"] == "INVALID" and a["reason"] == "plan_binding_mismatch"
        assert a["verified_mode_basis"] is a["metrics_sha256"] is a["observed"] is None


def test_legacy_calculation_identities_never_pool(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    metrics = [DEFAULT_METRIC_FILE, DICTIONARY_METRIC_FILE]
    slots = [
        _slot(ws, i, "diagnostic_identity_smoke", "diagnostic_baseline", metric)
        for i, metric in enumerate(metrics, 1)
    ]
    pin = _pin(ws, slots)
    for slot, metric in zip(slots, metrics, strict=True):
        command(*_args(ws, pin, slot, "diagnostic_baseline", metric))
    result = command("metrics", *pin, "--resource-audit")
    audit = result["resource_audit"]
    assert audit["context_status"] == "withheld_incompatible_definitions"
    assert audit["controlled_pairs"] is audit["system_level_contexts"] is None
    for slot in audit["attempts"]:
        assert slot["declared_access"] is None and slot["verified_mode_basis"] == "pinned_ownership"
        assert slot["observed"]["access"]["condition"] == slot["condition"]
        assert slot["observed"]["measurements"]["scope"] is None


@pytest.mark.reproducibility
@pytest.mark.parametrize("metric", [RESOURCE_METRIC_FILE, DEFAULT_METRIC_FILE, PROCESS_METRIC_FILE])
def test_paired_audit_keeps_resource_scope_separate_from_coordination(
    isolated_workspace: IsolatedWorkspace, command: Command, metric: str
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws, metric)
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "resource-pairs.json"
    path.write_bytes(canonical_json_bytes(plan))
    pin = canonical_sha256(plan)
    read = ["metrics", "--plan", str(path), "--plan-sha256", pin, "--paired-resources"]
    slots = doc["attempts"]
    runs = {}
    for i in (1, 0, 4):
        launch_result = launch(ws, command, path, pin, slots[i], metric_file=metric)
        runs[i] = Path(launch_result["run_dir"])
    with patch.object(
        harness,
        "_run_diagnostic_worker",
        side_effect=harness.DiagnosticTimeoutError("synthetic timeout"),
    ):
        launch(ws, command, path, pin, slots[2], code=1, metric_file=metric)
    paired = command(*read)
    result = command(*read, "--resource-audit")
    assert paired["paired_coordination"] == result["paired_coordination"]
    assert paired["attempts"] == result["attempts"]
    audit = result["resource_audit"]
    assert audit["system_level_contexts"] == []
    assert [p["coordination_status"] for p in audit["controlled_pairs"]] == [
        "matched",
        "partner_not_completed",
        "partner_not_completed",
    ]
    arms = audit["attempts"]
    assert [a["status"] for a in arms] == [
        "COMPLETED",
        "COMPLETED",
        "TIMED_OUT",
        "INCOMPLETE",
        "COMPLETED",
        "INCOMPLETE",
    ]
    for i, arm in enumerate(arms):
        assert arm["mode"] == "controlled" and arm["pair_id"] == f"p{i // 2}"
        assert arm["condition"] == arm["declared_role"] == slots[i]["expected"]["condition"]
        if i not in runs:
            assert arm["observed"] is None and arm["metrics_sha256"] is None
            continue
        assert arm["run_id"] == runs[i].name
        observed = arm["observed"]
        assert observed["planning_budget"] == {
            "governed_submission_ordinal": 3,
            "submission_opportunities_per_episode": 1,
            "decision_cpu_quota_ns": None,
            "memory_quota_bytes": None,
        }
        proposals = observed["proposals"]
        assert proposals["offered_proposals"] == 2
        assert proposals["arbitration_suppressed"] == int(i % 2 == 0)
        assert proposals["duplicate_suppressed"] == i % 2
        assert (
            proposals["submitted_proposals"] == proposals["observed_submission_opportunities"] == 1
        )
        measurement = observed["measurements"]
        if metric == PROCESS_METRIC_FILE:
            rows = (runs[i] / "raw/events.jsonl").read_bytes().splitlines()
            terminal = json.loads(json.loads(rows[-1])["payload_json"])
            sample = terminal["process_observation"]
            assert observed["preterminal_process"] == sample
            assert observed["preterminal_process_sha256"] == canonical_sha256(sample)
            assert sample["scope"] == "shared_test_process"
            assert sample["episode_cpu_ns"] is sample["peak_resident_bytes"] is None
            assert sample["cpu_window"] != measurement["episode_cpu_window"]
        else:
            assert observed["preterminal_process"] is None
        if metric == DEFAULT_METRIC_FILE:
            assert proposals["decision_rows_by_source"] is None
            assert observed["resource_profile"] is measurement["episode_cpu_ns"] is None
            assert measurement["peak_status"] == "no_resource_profile"
            continue
        record = json.loads((runs[i] / "manifest.json").read_bytes())["worker_resources"]
        assert observed["resource_profile"] == record["profile"]
        assert measurement["scope"] == record["scope"] == "shared_test_process"
        assert measurement["cpu_unit"] == "process_nanoseconds"
        assert measurement["peak_status"] == "unavailable_shared_process"
        assert measurement["peak_resident_bytes"] is None
        assert measurement["decision_samples_sha256"] == canonical_sha256(record["decisions"])
        assert measurement["decision_cpu_total_ns"] == sum(d["cpu_ns"] for d in record["decisions"])
        assert measurement["episode_cpu_ns"] == record["episode_cpu_ns"]
        assert measurement["episode_cpu_ns"] >= measurement["decision_cpu_total_ns"]
    if metric == PROCESS_METRIC_FILE:
        _challenge_projection(runs[0], result["attempts"][0]["metrics"]["worker_resources"])
    elif metric == RESOURCE_METRIC_FILE:
        stale = runs[4] / "manifest.json"
        document = json.loads(stale.read_bytes())
        document["worker_resources"]["condition"] = arms[5]["declared_role"]
        stale.write_bytes(canonical_json_bytes(document))
        _refresh_integrity_closure(runs[4], ())
        challenged = command(*read, "--resource-audit")
        changed = challenged["resource_audit"]["attempts"]
        assert changed[:4] == arms[:4]
        assert changed[4]["status"] == "INVALID"
        assert changed[4]["observed"] is changed[4]["metrics_sha256"] is None
        assert challenged["attempts"][4]["metrics"] is None
    slots[0]["comparison_mode"] = "system_level"
    altered = ws.root / "altered.json"
    altered.write_bytes(canonical_json_bytes(doc))
    command(
        "metrics",
        "--plan",
        str(altered),
        "--plan-sha256",
        canonical_sha256(doc),
        "--resource-audit",
        code=2,
    )


def _challenge_projection(run: Path, worker: dict[str, Any]) -> None:
    """Cross-check the data projection's own guards after the public verifications above."""
    config = json.loads((run / "canonical_config.json").read_bytes())
    manifest = json.loads((run / "manifest.json").read_bytes())
    rows = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]

    def project() -> None:
        verified_resource_observation(
            config,
            manifest,
            rows,
            worker,
            manifest_sha256=hashlib.sha256((run / "manifest.json").read_bytes()).hexdigest(),
            raw_semantic_sha256=manifest["raw_semantic_hash"],
            raw_parquet_sha256=manifest["artifact_hashes"]["raw/events.parquet"],
            raw_jsonl_sha256=manifest["artifact_hashes"]["raw/events.jsonl"],
        )

    project()
    with patch.dict(worker, offered_proposals=0), pytest.raises(ValueError, match="decisions"):
        project()
    with patch.dict(worker, planning_budget={}), pytest.raises(ValueError, match="planning budget"):
        project()
    with (
        patch.dict(manifest, preterminal_process_sha256="0" * 64),
        pytest.raises(ValueError, match="Preterminal"),
    ):
        project()
    decision = next(r for r in rows if r["event_type"] == "baseline_decision")
    payload = json.loads(decision["payload_json"]) | {"policy": "different"}
    with (
        patch.dict(decision, payload_json=json.dumps(payload)),
        pytest.raises(ValueError, match="another condition"),
    ):
        project()
    candidate = next(r for r in rows if r["event_type"] == "candidate_action")
    with patch.dict(candidate, action_id="different"), pytest.raises(ValueError, match="reconcile"):
        project()
