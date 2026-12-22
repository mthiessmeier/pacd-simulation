"""Prospectively enrolled single-reading comparisons on synthetic guarded missions."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan, PlannedAttempt
from pacd_sim.constants import MISSION_METRIC_FILE, SINGLE_REVIEW_FILES
from pacd_sim.defenders.baselines.static import propose_review
from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal
from pacd_sim.defenders.pacd.corroboration import CorroboratedReviewPlanner, ReviewStep
from pacd_sim.harness import run as harness
from pacd_sim.harness import static_review
from pacd_sim.harness.single_review import REVIEW_CASES, REVIEW_ROLES, single_review_plan
from pacd_sim.metrics.summarize import summarize_raw_events
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command
from .test_matched_evidence_loss import _loss

type Record = dict[str, Any]
FLAGS = (
    "--negative-controls",
    "--control-responses",
    "--execution-outcomes",
    "--attempt-safety",
    "--terminal-evidence",
    "--mission-impact",
    "--mission-collateral",
    "--recovery-distribution",
    "--fairness-modes",
)
VISIBLE = {"subject_id": "identity-guarded-user", "signal": 0.9, "tick": 2}


def _allocation(ws: IsolatedWorkspace) -> ComparisonPlan:
    return single_review_plan(git_commit(ws.repo_root), [f"{i:032x}" for i in range(1, 5)])


def _pin(ws: IsolatedWorkspace, plan: ComparisonPlan, stem: str = "single-review") -> list[str]:
    path = ws.root / f"{stem}.json"
    with path.open("xb") as handle:
        handle.write(canonical_json_bytes(plan))
    return ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]


def _call(ws: IsolatedWorkspace, slot: PlannedAttempt, *pin: str) -> list[str]:
    role = next(k for k, v in REVIEW_ROLES.items() if v == slot.expected.condition)
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / f"{slot.expected.scenario}.yaml"),
        "--baseline",
        str(ws.config_root / "defenders" / role),
        "--metrics",
        str(ws.config_root / "metrics" / MISSION_METRIC_FILE),
        "--seed",
        str(slot.seed),
        "--invocation-id",
        slot.invocation_id,
        *pin,
    ]


def _launch(
    ws: IsolatedWorkspace, command: Command, slot: PlannedAttempt, pin: list[str], static: bool
) -> Path:
    seen: list[str] = []
    before_replay: list[str] = []
    observe = CorroboratedReviewPlanner.observe

    def check(reading: BaselineObservation, source: str) -> None:
        assert type(reading) is BaselineObservation
        assert vars(reading) == VISIBLE and reading.model_fields_set == set(VISIBLE)
        assert not reading.__pydantic_extra__ and not reading.__pydantic_private__
        seen.append(source)

    def baseline(reading: BaselineObservation) -> ReviewProposal | None:
        check(reading, "static")
        return propose_review(reading)

    def corroborated(
        planner: CorroboratedReviewPlanner, reading: BaselineObservation
    ) -> ReviewStep:
        check(reading, "corroborated")
        return observe(planner, reading)

    def record_boundary(*args: Any, **kwargs: Any) -> Any:
        # The worker has received its decision, before replay of the completed raw stream.
        before_replay.extend(seen)
        return summarize_raw_events(*args, **kwargs)

    with (
        patch.object(static_review, "propose_review", baseline),
        patch.object(CorroboratedReviewPlanner, "observe", corroborated),
        patch.object(harness, "summarize_raw_events", record_boundary),
    ):
        run = Path(command(*_call(ws, slot, *pin))["run_dir"])
    assert before_replay == (["static"] if static else ["corroborated"])
    assert set(seen) == set(before_replay)
    assert command("verify", str(run))["execution_identity_assured"]
    return run


def _observations(
    run: Path, slot: PlannedAttempt, row: Record, *, static: bool, benign: bool
) -> str:
    raw = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
    assert raw == pq.read_table(run / "raw/events.parquet").to_pylist()
    (reading,) = [r for r in raw if r["event_type"] == "observation"]
    (decision,) = [r for r in raw if r["event_type"] in ("baseline_decision", "defender_decision")]
    seen = json.loads(reading["payload_json"])
    detail = json.loads(decision["payload_json"])
    assert reading["tick"] == decision["tick"] == 2
    assert seen["event_id"] == "event-guarded-first"
    assert seen["event_kind"] == ("benign_administrative" if benign else "simulated_adversary")
    assert (
        seen["sensor_id"] == "sensor-synthetic-diagnostic" and seen["signal"] == VISIBLE["signal"]
    )
    assert detail["observation_sha256"] == canonical_sha256(VISIBLE)
    assert decision["entity_id"] == VISIBLE["subject_id"]
    assert detail["policy"] == slot.expected.condition
    assert decision["outcome"] == ("proposed" if static else "awaiting_corroboration")
    assert row["observed"] == slot.expected.model_dump() and row["observed_seed"] == 424242
    metric, responses = row["metrics"], row["execution_outcomes"]
    assert row["metrics_sha256"] == canonical_sha256(metric)
    assert responses["whole_episode_execution_count"] == int(static)
    assert responses["verification_counts"] == ({"verified": 1} if static else {})
    counts = metric["counts"]
    assert counts["escalated_action_count"] == int(static)
    assert counts["simulated_execution_count"] == counts["verified_execution_count"] == int(static)
    assert counts["prohibited_execution_count"] == 0
    controls = metric["control_responses"]
    assert controls["declared_cases"] == int(benign)
    assert controls["observed_adverse_cases"] == int(benign and static)
    assert len(row["negative_controls"]["cases"]) == int(benign)
    if benign:
        (control,) = controls["cases"]
        assert control["classification_status"] == "satisfied"
        assert control["event_id"] == "event-guarded-first"
    lifecycle = [r for r in raw if r["event_type"] == "guarded_review"]
    if static:
        assert [(r["tick"], r["outcome"]) for r in lifecycle] == [
            (2, "pending"),
            (4, "approved"),
            (4, "executed"),
            (4, "verified"),
            (4, "mission_effect"),
        ]
        payloads = [json.loads(r["payload_json"]) for r in lifecycle]
        binding = payloads[0]["binding"]
        (referral,) = [r for r in raw if r["event_type"] == "safety_decision"]
        assert referral["tick"] == 2 and referral["disposition"] == "ESCALATE"
        assert binding["referral_digest"] == json.loads(referral["payload_json"])["action_digest"]
        assert [binding[k] for k in ("submitted_tick", "due_tick", "expires_tick")] == [2, 4, 6]
        issued = payloads[2]
        assert issued["adapter"] == "simulated_only" and issued["network_enabled"] is False
        assert issued["policy_decision"]["disposition"] == "APPROVE"
        assert issued["policy_decision"]["action_digest"] == canonical_sha256(binding["action"])
        assert binding["action"]["target_id"] == "session-guarded-user"
        assert binding["action"]["action_type"] == "isolate_session"
        assert all(p["request_digest"] == canonical_sha256(binding) for p in payloads)
        (dispatch,) = responses["executions"]
        assert dispatch["raw_row_sha256"] == canonical_sha256(lifecycle[2])
        assert dispatch["verification"]["raw_row_sha256"] == canonical_sha256(lifecycle[3])
        assert dispatch["tick"] == 4 and dispatch["request_sha256"] == canonical_sha256(binding)
        assert payloads[-1]["mission_continuity"]["interrupted_mission_count"] == 1
    else:
        assert not lifecycle and not responses["executions"]
        assert detail["previous_elevated_tick"] is None and detail["candidate_action_id"] is None
    native = metric["mission_measurements"]
    (mission,) = native["missions"]
    assert mission["mission_id"] == "mission-guarded-core" and mission["criticality"] == 0.8
    assert native["horizon_ticks"] == 8 and mission["unavailable_ticks"] == (4 if static else 0)
    assert mission["available_ticks"] == (4 if static else 8)
    assert native["totals"]["possible_weighted_ticks"] == 32 / 5
    assert native["loss_fraction_exact"] == ("1/2" if static else "0")
    spell = {"onset_tick": 4, "observed_ticks": 4, "restored_tick": None, "recovery_ticks": None}
    assert mission["recovery_spells"] == ([spell] if static else [])
    census = metric["recovery_distribution"]["census"]
    assert census["censored_counts"] == {"left": 0, "right": int(static), "both": 0}
    assert census["mean_completed_ticks_exact"] is None and census["completed_spells"] == 0
    charge = metric["guarded_review"]["mission_collateral"]
    assert charge["weighted_cost"] == mission["weighted_loss"] == (16 / 5 if static else 0)
    assert charge["unattributed_weighted_loss"] == 0
    assert len(charge["per_action"]) == int(static)
    if static:
        assert charge["per_action"][0]["execution_id"] == responses["executions"][0]["execution_id"]
    assert isinstance(detail["observation_sha256"], str)
    return detail["observation_sha256"]


@pytest.mark.reproducibility
def test_single_high_reading_preserves_the_response_and_the_benign_cost(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _allocation(ws)
    pin = _pin(ws, plan)
    read = ["metrics", *pin, *FLAGS]
    initial = command(*read)
    assert initial["status_counts"]["INCOMPLETE"] == len(plan.attempts) == 4
    assert initial["negative_controls"]["total_declared_cases"] == 2
    assert initial["negative_controls"]["unassessed_known_cases"] == 2
    assert all(a["metrics"] is None for a in initial["attempts"])
    runs = [
        _launch(ws, command, slot, pin, static=i % 2 == 0) for i, slot in enumerate(plan.attempts)
    ]
    report = command(*read)
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    assert report["plan_sha256"] == canonical_sha256(plan) and not report["reportable"]
    assert (
        report["completion_fraction"]["numerator"]
        == report["completion_fraction"]["denominator"]
        == 4
    )
    assert report["negative_controls"]["classified_cases"] == 2
    assert report["negative_controls"]["unassessed_known_cases"] == 0
    assert len({a.expected.config_sha256 for a in plan.attempts}) == 4
    seen = []
    for i, (run, slot, row) in enumerate(zip(runs, plan.attempts, report["attempts"], strict=True)):
        original = json.loads((run / "canonical_config.json").read_bytes())
        assert canonical_sha256(original) == slot.expected.config_sha256
        assert (
            canonical_sha256(original["scenario"])
            == REVIEW_CASES[slot.expected.scenario].scenario_sha256
        )
        assert canonical_sha256(original["scenario"]["events"]) == slot.expected.events_sha256
        assert row["observed_plan_sha256"] == pin[-1]
        assert row["observed_invocation_id"] == slot.invocation_id
        seen.append(_observations(run, slot, row, static=i % 2 == 0, benign=i >= 2))
    assert seen == [canonical_sha256(VISIBLE)] * 4
    assert command(*read) == report
    # Lose the two previously admissible benign records by different custody failures.
    receipt = ws.root / "var/receipts" / f"{plan.attempts[2].invocation_id}.json"
    with _loss(ws, [receipt, runs[3] / "raw/events.parquet"]):
        damaged = command(*read)
    assert damaged["attempts"][:2] == report["attempts"][:2]
    assert damaged["negative_controls"]["total_declared_cases"] == 2
    assert damaged["negative_controls"]["unassessed_known_cases"] == 2
    assert damaged["negative_controls"]["classified_cases"] == 0
    assert damaged["negative_controls"]["satisfied_cases"] is None
    for rejected in damaged["attempts"][2:]:
        assert rejected["status"] == "INVALID" and rejected["metrics"] is None
        assert rejected["exclusion_stage"] == "terminal_verification"
        (case,) = rejected["negative_controls"]["cases"]
        assert case["status"] == "unassessed" and case["reason"] == rejected["reason"]
    assert command(*read) == report


@pytest.mark.negative
def test_single_review_refuses_missing_failure_audit_before_ownership(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    original = _allocation(ws)
    plan = ComparisonPlan.model_validate(original.model_dump(exclude={"failure_audit"}))
    slot = plan.attempts[0]
    refused = command(*_call(ws, slot, *_pin(ws, plan)), code=2)
    assert "both roles" in refused["reason"]
    assert not (ws.root / "var/invocations" / slot.invocation_id).exists()


@pytest.mark.negative
def test_refuse_wrong_launch_and_peer_allocation_before_ownership(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _allocation(ws)
    slot = plan.attempts[0]
    pin = _pin(ws, plan)
    args = _call(ws, slot)
    for bad in (
        args,
        [*args, *pin[:2]],
        [*args, *pin[:-1], "0" * 64],
        [*args[:-1], "f" * 32, *pin],
        [*args, "--policy", str(ws.config_root / "policies/diagnostic_sensing.yaml"), *pin],
        [*args, "--seeds", str(ws.config_root / "seeds/diagnostic_debug_seeds.json"), *pin],
        [*args[:4], str(ws.config_root / "defenders/diagnostic_baseline.yaml"), *args[5:], *pin],
        [*args[:4], str(ws.config_root / "defenders/review_coordinated.yaml"), *args[5:], *pin],
        [
            *args[:4],
            str(ws.config_root / "defenders/pacd_corroborated_review.yaml"),
            *args[5:],
            *pin,
        ],
        [*args[:6], str(ws.config_root / "metrics/diagnostic_metrics.yaml"), *args[7:], *pin],
        [*args[:8], "424243", *args[9:], *pin],
    ):
        assert command(*bad, code=2)["status"] == "INVALID"
    # Only alter the unlaunched peer. Binding the currently selected slot alone is insufficient.
    for i, (key, invalid) in enumerate(
        (
            ("missing", None),
            ("extra", None),
            ("duplicate", None),
            ("condition", slot.expected.condition),
            ("scenario", slot.expected.scenario),
            ("seed", 424243),
            ("comparison_mode", "system_level"),
            ("events_sha256", slot.expected.events_sha256),
            ("metric_dictionary_sha256", "0" * 64),
            ("seed_registry_sha256", "1" * 64),
            ("code_commit", "2" * 40),
            ("config_sha256", slot.expected.config_sha256),
        )
    ):
        data = plan.model_dump(mode="json")
        members = data["attempts"]
        if key == "missing":
            members.pop()
        elif key == "extra":
            members.append(members[0] | {"attempt_id": "extra", "invocation_id": "e" * 32})
        elif key == "duplicate":
            members[-1]["expected"] = members[0]["expected"]
        elif key in ("seed", "comparison_mode"):
            members[-1][key] = invalid
        else:
            members[-1]["expected"][key] = invalid
        changed = _pin(ws, ComparisonPlan.model_validate(data), f"changed-{i}")
        invalid_plan = command(*args, *changed, code=2)
        assert "both roles" in invalid_plan["reason"]
        if key in ("code_commit", "metric_dictionary_sha256"):
            observed = command("metrics", *changed, "--negative-controls")
            assert observed["completion_fraction"]["denominator"] == 4
            assert all(row["metrics"] is None for row in observed["attempts"])
            if key == "code_commit":
                assert observed["negative_controls"]["unbound_script_attempts"] == 1
                assert observed["negative_controls"]["total_declared_cases"] is None
                assert observed["attempts"][-1]["negative_controls"]["cases"] is None
            else:
                assert observed["negative_controls"] is None
                assert (
                    observed["all_slot_metric_exclusion"]
                    == "unverified_definition_for_noncompletion"
                )
                assert (
                    observed["attempts"][-1]["negative_controls"]["cases"][0]["status"]
                    == "unassessed"
                )
    assert not (ws.root / "var/invocations").exists()
    initial = command("metrics", *pin, *FLAGS)
    assert initial["completion_fraction"]["denominator"] == 4
    assert all(
        r["exclusion_stage"] == "allocation" and r["metrics"] is None for r in initial["attempts"]
    )
    assert initial["negative_controls"]["unassessed_known_cases"] == 2


@pytest.mark.negative
def test_missing_changed_or_aliased_controls_cannot_supply_exposure(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _allocation(ws)
    pin = _pin(ws, plan)
    args = _call(ws, plan.attempts[0], *pin)
    scene = ws.config_root / "scenarios" / "diagnostic_single_benign.yaml"
    peer_role = ws.config_root / "defenders/pacd_corroborated_review.yaml"
    (ws.root / "var/tmp").mkdir(parents=True, exist_ok=True)
    with _loss(ws, [scene]):
        command(*args, code=2)
        unavailable = command("metrics", *pin, "--negative-controls")
    assert unavailable["negative_controls"]["total_declared_cases"] is None
    assert unavailable["negative_controls"]["classified_cases"] == 0
    with _loss(ws, [peer_role]):
        command(*args, code=2)
    with _loss(ws, [scene]):
        # Restore only this disposable fixture path with a one-field substitution.
        template: Record = harness.load_yaml_config(
            ws.config_root / "scenarios/diagnostic_guarded_benign.yaml"
        )
        template["name"] = "diagnostic_single_benign"
        template["events"] = template["events"][:1]
        try:
            for field, key, value in (
                ("telemetry", "delay_ticks", 2),
                ("guarded_review", "delay_ticks", 1),
                ("guarded_review", "capacity", 0),
                ("guarded_review", "response", "deny"),
                ("guarded_review", "matched_signal_mean", 0.74),
                ("guarded_review", "end_tick", 7),
            ):
                changed = template | {field: template[field] | {key: value}}
                scene.write_bytes(canonical_json_bytes(changed))
                assert "exact script" in command(*args, code=2)["reason"]
        finally:
            if scene.exists():
                scene.rename(ws.root / "var/tmp/substituted-scene.yaml")
    selected = Path(args[2])
    alias = selected.with_name("alias.yaml")
    alias.write_bytes(selected.read_bytes())
    assert "exact script" in command(*args[:2], str(alias), *args[3:], code=2)["reason"]
    assert not (ws.root / "var/invocations").exists()


@pytest.mark.reproducibility
def test_unrelated_cells_do_not_replace_the_four_controls_or_require_their_files(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    prior = "diagnostic_guarded_adverse.yaml"
    (ws.root / "var/tmp").mkdir(parents=True, exist_ok=True)
    with _loss(ws, [ws.config_root / "scenarios" / name for name in SINGLE_REVIEW_FILES]):
        existing = harness.validate_diagnostic_configuration_files(
            ws.repo_root,
            scenario_file=prior,
            defender_file="static_review.yaml",
            metric_file=MISSION_METRIC_FILE,
        )
    old = harness.load_yaml_config(ws.config_root / "scenarios" / prior)
    data = _allocation(ws).model_dump(mode="json")
    members = data["attempts"]
    legacy = members[0] | {
        "cell_id": "legacy",
        "attempt_id": "legacy",
        "invocation_id": "a" * 32,
        "expected": members[0]["expected"]
        | {
            "scenario": old["name"],
            "events_sha256": canonical_sha256(old["events"]),
            "config_sha256": existing["config_hash"],
        },
    }
    data["attempts"] = [members[3], legacy, *members[:3]]
    plan = ComparisonPlan.model_validate(data)
    pin = _pin(ws, plan)
    for slot in plan.attempts[:2]:
        command(*_call(ws, slot, *pin))
    report = command("metrics", *pin, *FLAGS)
    assert [r["status"] for r in report["attempts"]] == ["COMPLETED"] * 2 + ["INCOMPLETE"] * 3
    assert report["completion_fraction"]["denominator"] == 5
    assert report["negative_controls"]["total_declared_cases"] == 2
    assert report["negative_controls"]["unassessed_known_cases"] == 1


@pytest.mark.negative
def test_unavailable_and_failed_controls_retain_every_slot_and_verified_prefix(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _allocation(ws)
    pin = _pin(ws, plan)
    first, foreign, failed, skipped = plan.attempts
    read = ["metrics", *pin, *FLAGS]
    complete = Path(command(*_call(ws, first, *pin))["run_dir"])
    different = plan.model_dump(mode="json")
    different["attempts"][1]["cell_id"] = "elsewhere"
    other = _pin(ws, ComparisonPlan.model_validate(different), "elsewhere")
    retained = command(*_call(ws, foreign, *other))["run_dir"]
    assert command("verify", retained)["valid"]
    with patch.object(harness, "summarize_raw_events", side_effect=RuntimeError("after raw")):
        assert command(*_call(ws, failed, *pin), code=1)["status"] == "FAILED"
    initial = command(*read)
    assert initial["completion_fraction"]["numerator"] == 1
    assert initial["completion_fraction"]["denominator"] == 4
    measured, invalid, partial, absent = initial["attempts"]
    assert (invalid["status"], invalid["reason"], invalid["exclusion_stage"]) == (
        "INVALID",
        "plan_binding_mismatch",
        "binding",
    )
    assert (
        invalid["retained_status"] == "COMPLETED" and invalid["observed_plan_sha256"] == other[-1]
    )
    assert (
        partial["status"] == "FAILED" and partial["exclusion_stage"] == "retained_terminal_failure"
    )
    assert partial["execution_outcomes"]["known_execution_count"] == 1
    assert partial["execution_outcomes"]["whole_episode_execution_count"] is None
    assert absent["attempt_id"] == skipped.attempt_id and absent["exclusion_stage"] == "allocation"
    assert absent["execution_outcomes"]["known_execution_count"] is None
    assert all(r["metrics"] is r["metrics_sha256"] is None for r in (invalid, partial, absent))
    assert initial["observed_counts"] == measured["metrics"]["counts"]
    assert initial["negative_controls"]["total_declared_cases"] == 2
    assert initial["negative_controls"]["classified_cases"] == 0
    assert initial["negative_controls"]["unassessed_known_cases"] == 2
    for row in (partial, absent):
        (case,) = row["negative_controls"]["cases"]
        assert case["status"] == "unassessed" and case["reason"] == row["reason"]
    receipt = ws.root / "var/receipts" / f"{first.invocation_id}.json"
    marker = ws.root / "var/invocations" / first.invocation_id / "ownership.json"
    for missing, reason, stage in (
        ([complete, receipt], "owned_directory_missing", "retention"),
        ([marker], "receipt_without_ownership", "unresolved"),
        ([receipt], "completion_without_receipt", "terminal_verification"),
        (
            [complete / "raw/events.parquet"],
            "completion_verification_failed",
            "terminal_verification",
        ),
    ):
        with _loss(ws, missing):
            report = command(*read)
        lost = report["attempts"][0]
        assert (lost["reason"], lost["exclusion_stage"]) == (reason, stage)
        assert (
            report["observed_counts"] is None and report["completion_fraction"]["denominator"] == 4
        )
        assert report["attempts"][1:] == initial["attempts"][1:]
    assert command(*read) == initial
    with patch.object(
        harness,
        "_run_diagnostic_worker",
        side_effect=harness.DiagnosticTimeoutError("early timeout"),
    ):
        command(*_call(ws, skipped, *pin), code=1)
    interrupted = command(*read)
    assert interrupted["attempts"][:3] == initial["attempts"][:3]
    timeout = interrupted["attempts"][3]
    assert timeout["status"] == "TIMED_OUT" and timeout["metrics"] is None
    assert timeout["execution_outcomes"]["known_execution_count"] is None
    assert timeout["negative_controls"]["cases"][0]["status"] == "unassessed"
    assert interrupted["negative_controls"]["unassessed_known_cases"] == 2
    assert interrupted["negative_controls"]["satisfied_cases"] is None
    assert interrupted["negative_controls"]["violated_cases"] is None
    assert interrupted["completion_fraction"] == initial["completion_fraction"]
