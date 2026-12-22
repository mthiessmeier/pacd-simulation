"""Verify the three fixed-playbook controls via pinned diagnostic, verify and metrics."""

import json
import shutil
from pathlib import Path
from typing import Any
from unittest.mock import patch

import conftest
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.comparison import ComparisonPlan, PlannedAttempt
from pacd_sim.constants import MISSION_METRIC_FILE, PLAYBOOK_BASELINE_FILE, PLAYBOOK_FILES
from pacd_sim.defenders.baselines.playbook import FixedPlaybook, PlaybookStep
from pacd_sim.defenders.baselines.static import propose_review
from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal
from pacd_sim.harness import playbook as controls
from pacd_sim.harness import run as harness
from pacd_sim.harness.playbook import PLAYBOOK_ROLES, playbook_plan
from pacd_sim.harness.static_review import sensor_reading
from pacd_sim.metrics.summarize import summarize_raw_events
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit
from pacd_sim.telemetry.generator import Observation

from .test_approval_burden import Command
from .test_matched_evidence_loss import _loss
from .test_single_review import _pin

type Record = dict[str, Any]
FLAGS = (
    "--negative-controls",
    "--control-responses",
    "--execution-outcomes",
    "--approval-burden",
    "--mission-impact",
    "--mission-collateral",
    "--resource-audit",
    "--terminal-evidence",
)


def _plan(ws: IsolatedWorkspace) -> ComparisonPlan:
    return playbook_plan(git_commit(ws.repo_root), [f"{i:032x}" for i in range(1, 13)])


def _call(ws: IsolatedWorkspace, slot: PlannedAttempt, *pin: str) -> list[str]:
    role = next(k for k, v in PLAYBOOK_ROLES.items() if v == slot.expected.condition)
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


def _launch(ws: IsolatedWorkspace, slot: PlannedAttempt, command: Command, pin: list[str]) -> Path:
    # Inspect the actual worker boundary before any summary or replay can contribute readings.
    observed: list[tuple[str, Record]] = []
    before_summary: list[tuple[str, Record]] = []
    observe = FixedPlaybook.observe

    def capture(name: str, reading: BaselineObservation) -> None:
        assert type(reading) is BaselineObservation
        assert not reading.__pydantic_extra__ and not reading.__pydantic_private__
        assert reading.model_fields_set == {"tick", "subject_id", "signal"}
        observed.append((name, vars(reading).copy()))

    def playbook(rule: FixedPlaybook, reading: BaselineObservation) -> PlaybookStep:
        capture("fixed_playbook_v1", reading)
        return observe(rule, reading)

    def static(reading: BaselineObservation) -> ReviewProposal | None:
        capture("static_signal_review_v1", reading)
        return propose_review(reading)

    def summary(*args: Any, **kwargs: Any) -> Any:
        before_summary.extend(observed)
        return summarize_raw_events(*args, **kwargs)

    with (
        patch.object(FixedPlaybook, "observe", playbook),
        patch.object(controls, "propose_review", static),
        patch.object(harness, "summarize_raw_events", summary),
    ):
        run = Path(command(*_call(ws, slot, *pin))["run_dir"])
    gap = slot.expected.scenario.endswith("_gap")
    ticks = (2, 2, 3, 5, 6) if gap else (2, 2, 3, 4, 5)
    assert before_summary == [
        (slot.expected.condition, {"subject_id": "identity-guarded-user", "signal": 0.9, "tick": t})
        for t in ticks
    ]
    raw = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
    assert raw == pq.read_table(run / "raw/events.parquet").to_pylist()
    readings = [r for r in raw if r["event_type"] == "observation"]
    decisions = [r for r in raw if r["event_type"] == "baseline_decision"]
    for row, decision, (name, visible) in zip(readings, decisions, before_summary, strict=True):
        payload = json.loads(decision["payload_json"])
        assert row["tick"] == decision["tick"] == visible["tick"]
        assert row["entity_id"] == decision["entity_id"] == visible["subject_id"]
        assert json.loads(row["payload_json"])["signal"] == visible["signal"]
        assert payload["observation_sha256"] == canonical_sha256(visible)
        assert payload["policy"] == name
    if slot.expected.condition == "fixed_playbook_v1":
        assert [json.loads(d["payload_json"])["consecutive_ticks"] for d in decisions] == (
            [1, 1, 2, 1, 2] if gap else [1, 1, 2, 3, 3]
        )
        expected = ["building_streak", "same_tick", "building_streak"]
        expected += ["building_streak"] * 2 if gap else ["proposed", "duplicate_suppressed"]
    else:
        expected = ["proposed"] + ["duplicate_suppressed"] * 4
    assert [d["outcome"] for d in decisions] == expected
    return run


def _check_queue(run: Path, slot: PlannedAttempt, row: Record, audit: Record) -> None:
    playbook = slot.expected.condition == "fixed_playbook_v1"
    start = 4 if playbook else 2
    submitted = not (playbook and slot.expected.scenario.endswith("_gap"))
    denied = slot.expected.scenario.endswith("_denied")
    executed = submitted and not denied
    raw = pq.read_table(run / "raw/events.parquet").to_pylist()
    proposals = audit["proposals"]
    source = "defenders.baselines.playbook" if playbook else "defenders.baselines.static"
    assert proposals["decision_rows_by_source"] == {source: 5}
    assert proposals["offered_proposals"] == (2 * int(submitted) if playbook else 5)
    assert proposals["duplicate_suppressed"] == proposals["offered_proposals"] - int(submitted)
    assert proposals["submitted_proposals"] == int(submitted)
    assert audit["measurements"]["decision_cpu_status"] == "no_resource_profile"
    metrics = row["metrics"]
    assert metrics["counts"]["escalated_action_count"] == int(submitted)
    assert row["execution_outcomes"]["whole_episode_execution_count"] == int(executed)
    assert metrics["counts"]["verified_execution_count"] == int(executed)
    assert metrics["counts"]["prohibited_execution_count"] == 0
    assert metrics["guarded_review"]["approval_burden"]["request_count"] == int(submitted)
    (mission,) = metrics["mission_measurements"]["missions"]
    assert mission["mission_id"] == "mission-guarded-core" and mission["criticality"] == 0.8
    assert mission["unavailable_ticks"] == (8 - (start + 2) if executed else 0)
    actions = [r for r in raw if r["event_type"] == "candidate_action"]
    safety = [r for r in raw if r["event_type"] == "safety_decision"]
    review = [r for r in raw if r["event_type"] == "guarded_review"]
    if not submitted:
        assert not actions and not safety and not review
        return
    (candidate,) = actions
    (decision,) = safety
    request = json.loads(candidate["payload_json"])
    assert candidate["entity_id"] == decision["entity_id"] == "identity-guarded-user"
    assert request["action_type"] == "require_human_review"
    assert request["requested_authority"] == "human"
    assert request["proposer"] == slot.expected.condition
    assert candidate["tick"] == decision["tick"] == start and decision["disposition"] == "ESCALATE"
    assert candidate["action_id"] == decision["action_id"] == review[0]["action_id"]
    payloads = [json.loads(r["payload_json"]) for r in review]
    binding = payloads[0]["binding"]
    assert binding["referral_digest"] == request["action_digest"]
    assert all(p["request_digest"] == canonical_sha256(binding) for p in payloads)
    assert binding["action"]["target_id"] == "session-guarded-user"
    assert binding["action"]["action_type"] == "isolate_session"
    assert binding["submitted_tick"] == start and binding["due_tick"] == start + 2
    outcomes = ["denied"] if denied else ["approved", "executed", "verified", "mission_effect"]
    assert [(r["tick"], r["outcome"]) for r in review] == [
        (start, "pending"),
        *((start + 2, outcome) for outcome in outcomes),
    ]
    if executed:
        assert payloads[2]["adapter"] == "simulated_only"
        assert payloads[2]["network_enabled"] is False
        assert payloads[2]["policy_decision"]["disposition"] == "APPROVE"
        assert payloads[2]["policy_decision"]["action_digest"] == canonical_sha256(
            binding["action"]
        )
        assert payloads[3]["verification"]["execution_id"] == payloads[2]["execution_id"]


@pytest.mark.reproducibility
def test_repeated_trigger_gap_and_denial(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    pin = _pin(ws, plan, "playbook")
    read = ["metrics", *pin, *FLAGS]
    initial = command(*read)
    assert initial["status_counts"]["INCOMPLETE"] == 12
    assert all(a["metrics"] is None for a in initial["attempts"])
    paths = [_launch(ws, slot, command, pin) for slot in plan.attempts]
    assert len(set(paths)) == 12
    with patch.object(FixedPlaybook, "observe", side_effect=AssertionError("used live policy")):
        reports = [command("verify", str(run), "--show-policy-trace") for run in paths]
        report = command(*read)
    with (ws.root / "playbook-report.json").open("xb") as output:
        output.write(canonical_json_bytes(report))
    assert all(
        v["valid"] and v["execution_identity_assured"] and not v["reportable"] for v in reports
    )
    assert report["plan_sha256"] == pin[-1] and not report["reportable"]
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    assert report["completion_fraction"]["numerator"] == 12
    assert report["completion_fraction"]["denominator"] == 12
    repeats: dict[str, tuple[str, str]] = {}
    contexts: dict[str, str] = {}
    for run, slot, row, resource in zip(
        paths, plan.attempts, report["attempts"], report["resource_audit"]["attempts"], strict=True
    ):
        assert row["observed"] == slot.expected.model_dump()
        assert row["observed_plan_sha256"] == pin[-1]
        assert row["observed_invocation_id"] == slot.invocation_id == resource["invocation_id"]
        assert row["observed_seed"] == 424242
        assert row["metrics_sha256"] == canonical_sha256(row["metrics"])
        config = json.loads((run / "canonical_config.json").read_bytes())
        manifest = json.loads((run / "manifest.json").read_bytes())
        assert canonical_sha256(config) == slot.expected.config_sha256
        comparison = canonical_sha256(
            {k: v for k, v in config.items() if k != "baseline_definition"}
        )
        assert contexts.setdefault(slot.expected.scenario, comparison) == comparison
        access = resource["observed"]["access"]
        assert access["comparison_context_sha256"] == comparison
        assert access["observations"] == "synthetic_only"
        assert access["actions"] == "require_human_review"
        assert manifest["cpu_worker_count"] == 1
        digests = manifest["raw_semantic_hash"], manifest["summary_semantic_hash"]
        assert repeats.setdefault(slot.cell_id, digests) == digests
        _check_queue(run, slot, row, resource["observed"])
    assert len(repeats) == 6 and len(contexts) == 3
    assert command(*read) == report


@pytest.mark.negative
def test_refuse_bad_enrollment_or_unlaunched_peer_before_ownership(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    args = _call(ws, plan.attempts[1])
    pin = _pin(ws, plan, "playbook")
    assert command(*args, *pin, "--reportable", code=3)["status"] == "DENIED"
    assert "pinned v3" in command(*args, code=2)["reason"]
    for change in ("missing", "mode", "registry", "retry", "role", "seed", "config", "revision"):
        data = plan.model_dump(mode="json")
        rows = data["attempts"]
        if change == "missing":
            rows.pop()
        elif change == "retry":
            rows[-1]["retry_of"] = rows[5]["attempt_id"]
        else:
            for peer in (rows[5], rows[-1]):
                if change == "mode":
                    peer["comparison_mode"] = "system_level"
                elif change == "seed":
                    peer["seed"] = 424243
                else:
                    key, value = {
                        "role": ("condition", "static_signal_review_v1"),
                        "registry": ("seed_registry_sha256", "0" * 64),
                        "config": ("config_sha256", "0" * 64),
                        "revision": ("code_commit", "0" * 40),
                    }[change]
                    peer["expected"][key] = value
        changed = _pin(ws, ComparisonPlan.model_validate(data), change)
        assert "each matched cell" in command(*args, *changed, code=2)["reason"]

    (ws.root / "var/tmp").mkdir(exist_ok=True)
    peer_file = ws.config_root / "scenarios" / "diagnostic_playbook_denied.yaml"
    template: Record = harness.load_yaml_config(peer_file)
    with _loss(ws, [peer_file]):
        command(*args, *pin, code=2)
        for field, replacement in (
            ("guarded_review", template["guarded_review"] | {"response": "approve"}),
            ("telemetry", template["telemetry"] | {"delay_ticks": 0}),
            ("missions", [template["missions"][0] | {"criticality": 0.4}]),
        ):
            peer_file.write_bytes(canonical_json_bytes(template | {field: replacement}))
            try:
                assert "exact script" in command(*args, *pin, code=2)["reason"]
            finally:
                peer_file.rename(ws.root / f"var/tmp/changed-{field}.yaml")
    alias = peer_file.with_name("alias.yaml")
    alias.write_bytes(Path(args[2]).read_bytes())
    assert "exact script" in command(*args[:2], str(alias), *args[3:], *pin, code=2)["reason"]
    swapped = ws.config_root / "defenders" / "pacd_corroborated_review.yaml"
    assert "exact script" in command(*args[:4], str(swapped), *args[5:], *pin, code=2)["reason"]
    assert not (ws.root / "var/invocations").exists()


@pytest.mark.negative
@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("change", ["hidden", "tick", "signal", "subject_id"])
def test_unbound_projection_is_refused_before_the_rule_runs(
    isolated_workspace: IsolatedWorkspace, command: Command, index: int, change: str
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    pin = _pin(ws, plan, "playbook")
    slot = plan.attempts[index]

    def substitute(observation: Observation) -> BaselineObservation:
        altered: dict[str, Record] = {
            "hidden": {"mission_id": "evaluator-only"},
            "tick": {"tick": observation.tick + 1},
            "signal": {"signal": 0.91},
            "subject_id": {"subject_id": "another-subject"},
        }
        return sensor_reading(observation).model_copy(update=altered[change])

    with (
        patch.object(harness, "sensor_reading", substitute),
        patch.object(FixedPlaybook, "observe", side_effect=AssertionError("playbook saw input")),
        patch.object(controls, "propose_review", side_effect=AssertionError("static saw input")),
    ):
        assert "tick, subject_id and signal" in command(*_call(ws, slot, *pin), code=2)["reason"]
    assert not (ws.root / "var/receipts" / f"{slot.invocation_id}.json").exists()


@pytest.mark.negative
def test_unearned_offer_fails_independent_raw_summary_replay(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    pin = _pin(ws, plan, "playbook")
    slot = plan.attempts[3]  # The gap should have prevented every playbook offer.
    false_offer = PlaybookStep("proposed", 3, ReviewProposal(target_id="identity-guarded-user"))
    with patch.object(FixedPlaybook, "observe", return_value=false_offer):
        result = command(*_call(ws, slot, *pin), code=2)
    assert "Raw event count differs from the declared episode" in result["reason"]
    assert not (ws.root / "var/receipts" / f"{slot.invocation_id}.json").exists()
    (run,) = ws.output_root.glob("*-" + slot.invocation_id)
    assert json.loads((run / "status.json").read_bytes())["completion_status"] == "FAILED"
    assert "metrics" not in command("metrics", str(run), code=1)


@pytest.mark.negative
def test_changed_streak_after_worker_completion_cannot_acquire_a_receipt(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    pin = _pin(ws, plan, "playbook")
    slot = plan.attempts[1]
    run_worker = harness._run_diagnostic_worker

    def altered(*args: Any, **kwargs: Any) -> harness.RunResult:
        answer = run_worker(*args, **kwargs)
        _change_decision(answer.run_dir, "streak")
        return answer

    with patch.object(harness, "_run_diagnostic_worker", altered):
        result = command(*_call(ws, slot, *pin), code=1)
    assert "ParentSemanticVerificationFailed" in result["reason"]
    assert not (ws.root / "var/receipts" / f"{slot.invocation_id}.json").exists()
    (run,) = ws.output_root.glob("*-" + slot.invocation_id)
    assert json.loads((run / "status.json").read_bytes())["completion_status"] == "FAILED"
    assert "metrics" not in command("metrics", str(run), code=1)


def _change_decision(run: Path, field: str) -> None:
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    candidate = next(
        r for r in rows if r["event_type"] == "baseline_decision" and r["outcome"] == "proposed"
    )
    payload = json.loads(candidate["payload_json"])
    assert payload["consecutive_ticks"] == 3 and payload["policy"] == "fixed_playbook_v1"
    if field == "streak":
        payload["consecutive_ticks"] = 2
    else:
        candidate["source_module"] = "defenders.baselines.static"
        if field == "policy":
            payload["policy"] = "static_signal_review_v1"
    candidate["payload_json"] = canonical_json_bytes(payload).decode()
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)


@pytest.mark.negative
@pytest.mark.parametrize("field", ["streak", "source", "policy"])
def test_consistent_raw_peers_cannot_substitute_decision_provenance(
    isolated_workspace: IsolatedWorkspace, command: Command, field: str
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    pin = _pin(ws, plan, "playbook")
    run = Path(command(*_call(ws, plan.attempts[1], *pin))["run_dir"])
    assert command("verify", str(run))["valid"]
    _change_decision(run, field)
    rejected = command("verify", str(run), "--show-policy-trace", code=1)
    assert not rejected["semantic_content_valid"] and "policy_trace" not in rejected
    row = command("metrics", *pin, "--resource-audit")["resource_audit"]["attempts"][1]
    assert row["status"] == "INVALID" and row["observed"] is None


@pytest.mark.negative
def test_retain_failed_attempt_and_withhold_results_when_a_receipt_is_missing(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    pin = _pin(ws, plan, "playbook")
    read = ["metrics", *pin, *FLAGS]
    with patch.object(harness, "summarize_raw_events", side_effect=RuntimeError("after raw")):
        assert command(*_call(ws, plan.attempts[1], *pin), code=1)["status"] == "FAILED"
    repeated = command(*_call(ws, plan.attempts[7], *pin))
    complete = command(*read)
    assert complete["completion_fraction"]["numerator"] == 1
    assert complete["completion_fraction"]["denominator"] == 12
    failed = complete["attempts"][1]
    assert failed["status"] == "FAILED" and failed["metrics"] is None
    assert failed["execution_outcomes"]["known_execution_count"] == 1
    assert failed["execution_outcomes"]["whole_episode_execution_count"] is None
    assert complete["attempts"][7]["status"] == "COMPLETED"
    with _loss(ws, [Path(repeated["receipt_path"])]):
        missing = command(*read)
    assert missing["attempts"][1] == failed
    assert missing["attempts"][7]["status"] == "INVALID"
    assert missing["completion_fraction"]["numerator"] == 0
    assert missing["completion_fraction"]["denominator"] == 12
    assert all(r["metrics"] is None for r in missing["attempts"])


@pytest.mark.reproducibility
def test_legacy_producer_does_not_need_the_new_scripts_or_defender(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = "diagnostic_guarded_benign.yaml"
    role = "static_review.yaml"

    def preflight(repo: Path) -> dict[str, str]:
        return harness.validate_diagnostic_configuration_files(
            repo, scenario_file=scenario, defender_file=role
        )

    expected = preflight(conftest.CONFIG_ROOT.parent)
    old = tmp_path / "prior"
    shutil.copytree(
        conftest.CONFIG_ROOT,
        old,
        ignore=shutil.ignore_patterns(*PLAYBOOK_FILES, PLAYBOOK_BASELINE_FILE),
    )
    monkeypatch.setattr(conftest, "CONFIG_ROOT", old)
    ws: IsolatedWorkspace = request.getfixturevalue("isolated_workspace")
    command: Command = request.getfixturevalue("command")
    assert not (ws.config_root / "defenders" / PLAYBOOK_BASELINE_FILE).exists()
    assert preflight(ws.repo_root) == expected
    run = command(
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / scenario),
        "--baseline",
        str(ws.config_root / "defenders" / role),
        "--metrics",
        str(ws.config_root / "metrics" / MISSION_METRIC_FILE),
    )["run_dir"]
    assert command("verify", run)["valid"]
    decisions = [
        row
        for row in pq.read_table(Path(run) / "raw/events.parquet").to_pylist()
        if row["event_type"] == "baseline_decision"
    ]
    assert len(decisions) == 4
    for row in decisions:
        assert row["source_module"] == "defenders.baselines.static"
        assert "consecutive_ticks" not in json.loads(row["payload_json"])
