"""Mission distributions through pinned enrollment, verification and registered metrics."""

from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import (
    DICTIONARY_METRIC_FILE,
    MISSION_METRIC_FILE,
    MISSION_RECOVERY_ROLLBACK_FILE,
    MODEL_ERROR_METRIC_FILE,
    REFUSED_ROLLBACK_FILE,
    SERVICE_INTERRUPTION_FILE,
)
from pacd_sim.harness import run as harness
from pacd_sim.metrics.registered import registered_metrics
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command
from .test_mission_allocation import (
    CORROBORATED,
    STATIC,
    _fail,
    _inventory,
    _launch,
    _plan,
    _withheld,
)

FLAG = "--mission-distribution"
KEY = "planned_mission_distributions"


def _enroll(
    ws: IsolatedWorkspace, entries: list[tuple[str, str, str, int, str]]
) -> tuple[ComparisonPlan, list[str], list[list[str]]]:
    commit = git_commit(ws.repo_root)
    slots: list[dict[str, Any]] = []
    commands = []
    for i, (scenario, defender, metric, seed, mode) in enumerate(entries, 1):
        scene = ws.config_root / "scenarios" / scenario
        policy = ws.config_root / "defenders" / (defender + ".yaml")
        validation = harness.validate_diagnostic_configuration_files(
            ws.repo_root, scenario_file=scenario, defender_file=policy.name, metric_file=metric
        )
        invocation = f"{i:032x}"
        slots.append(
            {
                "attempt_id": f"slot-{i}",
                "cell_id": f"cell-{i}",
                "invocation_id": invocation,
                "comparison_mode": mode,
                "seed": seed,
                "expected": {
                    "scenario": scene.stem,
                    "condition": harness.load_yaml_config(policy)["name"],
                    "config_sha256": validation["config_hash"],
                    "events_sha256": canonical_sha256(harness.load_yaml_config(scene)["events"]),
                    "seed_registry_sha256": validation["seed_registry_hash"],
                    "code_commit": commit,
                },
            }
        )
        if "metric_dictionary_sha256" in validation:
            slots[-1]["expected"]["metric_dictionary_sha256"] = validation[
                "metric_dictionary_sha256"
            ]
        commands.append(
            [
                "diagnostic",
                "--scenario",
                str(scene),
                "--baseline",
                str(policy),
                "--metrics",
                str(ws.config_root / "metrics" / metric),
                "--seed",
                str(seed),
                "--invocation-id",
                invocation,
            ]
        )
    plan = ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v3",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "failure_audit": "raw_prefix_v1",
            "attempts": slots,
        }
    )
    path = ws.root / "mission-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    pin = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    return plan, pin, [cmd + pin for cmd in commands]


def _extension(command: Command, args: list[str]) -> dict[str, Any]:
    old = command("metrics", *args)
    assert KEY not in old
    report = command("metrics", *args, FLAG)
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    assert {k: v for k, v in report.items() if k not in (KEY, "report_sha256")} == {
        k: v for k, v in old.items() if k != "report_sha256"
    }
    view = report[KEY]
    assert view["plan_sha256"] == report["plan_sha256"]
    assert view["declared_slots"] == len(report["attempts"])
    assert view["sampling"] == "descriptive_within_episode"
    assert view["format"] == "pacd-planned-mission-distributions-v1"
    return report


@pytest.mark.reproducibility
def test_signed_tails_do_not_pool_conditions_seeds_modes_or_metric_profiles(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    service = SERVICE_INTERRUPTION_FILE
    study = MODEL_ERROR_METRIC_FILE
    repeated = (service, STATIC, study, 424242, "controlled")
    plan, pin, commands = _enroll(
        ws,
        [
            repeated,
            (service, CORROBORATED, study, 424242, "controlled"),
            repeated,
            (service, STATIC, study, 424243, "controlled"),
            (service, STATIC, study, 424242, "system_level"),
            (service, STATIC, MISSION_METRIC_FILE, 424242, "controlled"),
        ],
    )
    runs = [command(*args)["run_dir"] for args in commands]
    assert all(command("verify", run)["valid"] for run in runs)
    inventory = _inventory(ws.output_root)
    report = _extension(command, pin)
    view = report[KEY]
    assert view["distinct_input_seed_groups"] == 5 and view["declared_slots"] == 6
    assert len({c["input_and_seed_sha256"] for c in view["cells"]}) == 5
    repeated_cell, contrast, new_seed, new_mode, plain = view["cells"]
    assert [s["cell_id"] for s in repeated_cell["slots"]] == ["cell-1", "cell-3"]
    assert repeated_cell["status_counts"] == {"COMPLETED": 2}
    assert repeated_cell["distinct_verified_profiles"] == 1
    assert (
        repeated_cell["mission_slots"]
        == repeated_cell["model_error_slots"]
        == {"observed": 2, "withheld": 0}
    )
    assert new_seed["seed"] == 424243 and new_mode["comparison_mode"] == "system_level"
    assert new_seed["expected"] == new_mode["expected"] == repeated_cell["expected"]
    assert all(c["status"] == "measured" for c in view["cells"])
    assert plain["expected"]["config_sha256"] != repeated_cell["expected"]["config_sha256"]
    assert plain["distribution"]["model_errors"] is None
    assert plain["model_error_slots"] == {"observed": 0, "withheld": 1}
    assert plain["mission_slots"] == {"observed": 1, "withheld": 0}
    a, b = "mission-a", "mission-b"
    for group, static in ((repeated_cell, True), (contrast, False)):
        data = group["distribution"]
        assert data["horizon_ticks"] == 9 and data["criticality_exact"] == {a: "1/2", b: "1/2"}
        down = data["unavailable_ticks"]
        assert down["observed_missions"] == down["total_missions"] == 2
        assert down["observations"] == [
            {"mission_id": a, "value_exact": "2" if static else "0"},
            {"mission_id": b, "value_exact": "4"},
        ]
        assert down["sum_exact"] == ("6" if static else "4")
        assert down["mean_exact"] == ("3" if static else "2")
        assert down["maximum_mission_ids"] == [b]
        cost = data["weighted_loss"]
        assert cost["sum_exact"] == ("3" if static else "2")
        assert cost["mean_exact"] == ("3/2" if static else "1")
        restored = data["recovery"]
        assert restored["completed_observations"] == [{"mission_id": b, "spell": 1, "ticks": 2}]
        assert restored["sum_completed_ticks"] == 2
        assert restored["censored_counts"] == {"left": 0, "right": 2 if static else 1, "both": 0}
        assert restored["maximum_all_spells_exact_ticks"] is None
    study_view = repeated_cell["distribution"]["model_errors"]
    native = report["attempts"][0]["metrics"]["mission_model_sensitivity"]
    assert study_view["source_sha256"] == canonical_sha256(native)
    assert study_view["direction"] == "variant_minus_reference"
    assert study_view["reference_possible_weighted_ticks_exact"] == "9"
    assert [v["definition_sha256"] for v in study_view["variants"]] == [
        canonical_sha256(v["definition"]) for v in native["variants"]
    ]
    variants = {v["name"]: v for v in study_view["variants"]}
    masked = variants["omit-support-emphasize-b"]
    assert masked["criticality_exact"] == {a: "1/4", b: "3/4"}
    errors = masked["weighted_loss_error"]
    assert errors["mean_exact"] == errors["sum_exact"] == "0"
    assert errors["minimum_mission_ids"] == [a] and errors["maximum_mission_ids"] == [b]
    assert errors["frequencies"] == [
        {"value_exact": "-1", "missions": 1, "fraction_exact": "1/2"},
        {"value_exact": "1", "missions": 1, "fraction_exact": "1/2"},
    ]
    assert masked["unavailable_ticks_error"]["sum_exact"] == "-2"
    assert masked["loss_fraction_contribution_error"]["observations"] == [
        {"mission_id": a, "value_exact": "-1/9"},
        {"mission_id": b, "value_exact": "1/9"},
    ]
    unchanged = variants["emphasize-b"]["unavailable_ticks_error"]
    assert unchanged["maximum_mission_ids"] == unchanged["minimum_mission_ids"] == [a, b]
    combined = _extension(command, [*pin, "--mission-discrepancies", "--recovery-distribution"])
    assert combined[KEY] == view
    assert canonical_json_bytes(command("metrics", *pin, FLAG)) == canonical_json_bytes(report)
    assert canonical_sha256(plan) == view["plan_sha256"] and _inventory(ws.output_root) == inventory


@pytest.mark.negative
def test_only_a_prospectively_pinned_plan_can_be_described(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pin, commands = _enroll(
        ws, [(SERVICE_INTERRUPTION_FILE, STATIC, MODEL_ERROR_METRIC_FILE, 424242, "controlled")]
    )
    run = command(*commands[0])["run_dir"]
    register = {
        "format": "pacd-attempt-register-v1",
        "attempts": [plan.attempts[0].model_dump(include={"attempt_id", "invocation_id", "seed"})],
    }
    path = ws.root / "retrospective.json"
    path.write_bytes(canonical_json_bytes(register))
    retrospective = ["--register", str(path), "--register-sha256", canonical_sha256(register)]
    for args in ([run], retrospective, pin[:2], [*pin[:-1], "0" * 64]):
        rejected = command("metrics", *args, FLAG, code=2)
        assert (
            rejected["status"] == "INVALID" and KEY not in rejected and "attempts" not in rejected
        )
    for source, digest, planned in ((path, retrospective[-1], False), (Path(pin[1]), None, True)):
        with pytest.raises(ValueError, match="pinned comparison plan"):
            registered_metrics(
                source,
                ws.root,
                ws.repo_root,
                digest,
                planned=planned,
                include_mission_distribution=True,
            )


@pytest.mark.reproducibility
def test_failed_refusal_missing_recovery_and_completed_no_attempt_keep_distinct_denominators(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    refused = (REFUSED_ROLLBACK_FILE, STATIC, MISSION_METRIC_FILE, 424242, "controlled")
    plan, pin, commands = _enroll(
        ws,
        [
            refused,
            refused,
            (MISSION_RECOVERY_ROLLBACK_FILE, STATIC, MISSION_METRIC_FILE, 424242, "controlled"),
            (SERVICE_INTERRUPTION_FILE, CORROBORATED, MISSION_METRIC_FILE, 424242, "controlled"),
        ],
    )
    failed = command(*commands[0], code=1)
    assert failed["status"] == "FAILED" and "rollback_failed" in failed["reason"]
    (run,) = ws.output_root.glob("*-" + plan.attempts[0].invocation_id)
    restored = Path(command(*commands[2])["run_dir"])
    command(*commands[3])
    inventory = _inventory(ws.output_root)
    read = [*pin, "--attempt-safety", "--terminal-evidence", "--execution-outcomes"]
    report = _extension(command, read)
    first, absent, success, no_attempt = report["attempts"]
    assert [a["status"] for a in report["attempts"]] == [
        "FAILED",
        "INCOMPLETE",
        "COMPLETED",
        "COMPLETED",
    ]
    assert first["metrics"] is absent["metrics"] is None
    assert first["attempt_safety"]["prefix_counts"]["rollback_failures"] == 1
    assert first["attempt_safety"]["counts"]["rollback_failures"] is None
    endpoints = report["attempt_safety"]["endpoints"]
    assert endpoints["rollback_failures"] == {
        "observed_attempts": 2,
        "unresolved_attempts": 2,
        "observed_events": 0,
        "prefix_attempts": 1,
        "events_in_verified_prefixes": 1,
        "known_event_lower_bound": 1,
    }
    assert endpoints["catastrophic_events"]["known_event_lower_bound"] is None
    assert endpoints["catastrophic_events"]["unresolved_attempts"] == 4
    residual = first["execution_outcomes"]["rollback_residual"]
    assert residual["tick"] == 6 and residual["interrupted_mission_count"] == 1
    assert absent["execution_outcomes"]["rollback_counts"] is None
    assert success["execution_outcomes"]["rollback_counts"] == {"restored": 1}
    assert no_attempt["execution_outcomes"]["executions"] == []
    assert no_attempt["execution_outcomes"]["rollback_counts"] == {}
    excluded, restored_cell, no_attempt_cell = report[KEY]["cells"]
    assert excluded["status"] == "no_verified_completion" and excluded["distribution"] is None
    assert excluded["mission_slots"] == {"observed": 0, "withheld": 2}
    assert excluded["status_counts"] == {"FAILED": 1, "INCOMPLETE": 1}
    assert all(s["profile_sha256"] is None for s in excluded["slots"])
    assert restored_cell["distribution"]["recovery"]["sum_completed_ticks"] == 0
    assert no_attempt_cell["distribution"]["unavailable_ticks"]["sum_exact"] == "4"
    for missing in (
        restored / "seed_registry.json",
        ws.root / "var/receipts" / (plan.attempts[2].invocation_id + ".json"),
    ):
        with _withheld(ws, missing):
            incomplete = command("metrics", *read, FLAG)
        cell = incomplete[KEY]["cells"][1]
        assert incomplete[KEY]["declared_slots"] == 4
        assert incomplete["attempts"][2]["status"] == "INVALID"
        assert cell["distribution"] is None and cell["mission_slots"]["withheld"] == 1
        assert cell["slots"][0]["reason"] == incomplete["attempts"][2]["reason"]
        assert incomplete[KEY]["cells"][2] == no_attempt_cell
    with _withheld(ws, run / "raw/events.parquet"):
        broken = command("metrics", *read, FLAG)
    # The independent failure marker survives. The observed prefix loses its custody.
    assert broken["attempts"][0]["status"] == "FAILED"
    assert broken["attempts"][0]["attempt_safety"]["observation"] == "unresolved"
    assert "prefix_counts" not in broken["attempts"][0]["attempt_safety"]
    assert broken["attempts"][0]["attempt_safety"]["counts"]["rollback_failures"] is None
    assert "rollback_residual" not in broken["attempts"][0]["execution_outcomes"]
    assert broken[KEY]["cells"][0]["mission_slots"] == {"observed": 0, "withheld": 2}
    assert _inventory(ws.output_root) == inventory
    assert command("metrics", *read, FLAG) == report


@pytest.mark.negative
def test_corrupt_and_foreign_repeats_cannot_fill_missing_or_mixed_definitions(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    study = (SERVICE_INTERRUPTION_FILE, STATIC, MODEL_ERROR_METRIC_FILE, 424242, "controlled")
    reference = (SERVICE_INTERRUPTION_FILE, STATIC, DICTIONARY_METRIC_FILE, 424242, "controlled")
    plan, pin, calls = _enroll(ws, [study, study, study, reference, study])
    first = Path(command(*calls[0])["run_dir"])
    second = Path(command(*calls[1])["run_dir"])
    # The right measurements for another enrollment still cannot qualify this slot.
    foreign = command(*calls[2][: -len(pin)])["run_dir"]
    assert command("verify", foreign)["valid"]
    command(*calls[3])
    inventory = _inventory(ws.output_root)
    original = command("metrics", *pin, FLAG)
    measured, absent = original[KEY]["cells"]
    assert measured["declared_slots"] == 4 and measured["mission_slots"] == {
        "observed": 2,
        "withheld": 2,
    }
    assert (
        absent["expected"]["metric_dictionary_sha256"]
        == plan.attempts[3].expected.metric_dictionary_sha256
    )
    assert absent["status"] == "native_mission_profile_absent" and absent["distribution"] is None
    assert absent["distinct_verified_profiles"] == 0
    assert (
        original["metric_definition_aggregation"]["status"] == "withheld_incompatible_definitions"
    )
    assert original["observed_counts"] is None
    peer = second / "derived/episode_summary.csv"
    with _withheld(ws, peer, substitute=b"invalid mission data"):
        damaged = command("metrics", *pin, FLAG)
        with _withheld(ws, first / "derived/episode_summary.parquet"):
            lost = command("metrics", *pin, FLAG)
    reduced = damaged[KEY]["cells"][0]
    assert reduced["status_counts"] == {"COMPLETED": 1, "INVALID": 2, "INCOMPLETE": 1}
    assert reduced["distribution"] == measured["distribution"]
    assert reduced["model_error_slots"] == {"observed": 1, "withheld": 3}
    assert [s["reason"] for s in reduced["slots"][1:3]] == [
        "completion_verification_failed",
        "plan_binding_mismatch",
    ]
    omitted = lost[KEY]["cells"][0]
    assert omitted["distribution"] is None and omitted["model_error_slots"]["withheld"] == 4
    assert omitted["status_counts"] == {"INVALID": 3, "INCOMPLETE": 1}
    assert lost[KEY]["declared_slots"] == 5 and lost[KEY]["cells"][1] == absent
    assert _inventory(ws.output_root) == inventory
    assert command("metrics", *pin, FLAG) == original


@pytest.mark.reproducibility
def test_retries_preserve_failed_parent_and_one_verified_mission_population(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(
        ws,
        [("original", STATIC, None), ("retry", STATIC, "original"), ("repeat", STATIC, "original")],
    )
    parent = _fail(ws, command, plan.attempts[0].invocation_id, pin)
    for attempt in plan.attempts[1:]:
        command(*_launch(ws, STATIC, attempt.invocation_id, *pin))
    report = command("metrics", *pin, FLAG)
    (cell,) = report[KEY]["cells"]
    assert cell["status_counts"] == {"FAILED": 1, "COMPLETED": 2}
    assert cell["declared_slots"] == 3 and cell["distinct_verified_profiles"] == 1
    assert cell["mission_slots"] == {"observed": 2, "withheld": 1}
    assert cell["distribution"]["weighted_loss"]["sum_exact"] == "3"
    assert cell["distribution"]["recovery"]["completed_spells"] == 1
    assert all(
        row["retry_parent_evidence"]["run_id"] == parent.name for row in report["attempts"][1:]
    )
    with _withheld(ws, parent / "raw/events.jsonl"):
        denied = command("metrics", *pin, FLAG)
    (unavailable,) = denied[KEY]["cells"]
    assert unavailable["status_counts"] == {"FAILED": 1, "INVALID": 2}
    assert unavailable["mission_slots"] == {"observed": 0, "withheld": 3}
    assert unavailable["distribution"] is None
    assert command("metrics", *pin, FLAG) == report
