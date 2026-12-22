"""Both clocks, repeat custody and actual review decisions through the CLI test fixture."""

import json
import runpy
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT, IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import SENSING_EVIDENCE_FILE
from pacd_sim.harness import run as harness
from pacd_sim.metrics.summarize import write_episode_summary
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.verify import verify_run_with_summary

from .test_approval_burden import Command

FLAG = "--telemetry-delay"


@pytest.mark.negative
def test_a_pair_requires_both_receipts_at_release(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pacd_sim.metrics import registered
    from pacd_sim.reproducibility.receipts import receipt_path_for

    ws = isolated_workspace
    planner = runpy.run_path(str(REPO_ROOT / "docs/work_orders/passive_plan.py"))
    complete = planner["passive_plan"](ws.repo_root)
    plan = ComparisonPlan.model_validate(
        complete.model_dump() | {"attempts": [a.model_dump() for a in complete.attempts[2:4]]}
    )
    args, launch = _enroll(ws, plan, command)
    launch(0)
    launch(1)
    left, right = (receipt_path_for(ws.root, a.invocation_id) for a in plan.attempts)
    a, b = left.read_bytes(), right.read_bytes()
    assert a != b
    right.write_bytes(a)
    read = ["metrics", *args, FLAG, "--terminal-evidence"]
    initial = command(*read)
    assert [o["status"] for o in initial["attempts"]] == ["COMPLETED", "INVALID"]
    observe = registered._observe

    def switch(*args: Any, **kwargs: Any) -> registered.Outcome:
        if args[0] == plan.attempts[1]:
            assert left.read_bytes() == right.read_bytes() == a
            left.write_bytes(b)
            right.write_bytes(b)
        return observe(*args, **kwargs)

    monkeypatch.setattr(registered, "_observe", switch)
    result = command(*read)
    assert left.read_bytes() == right.read_bytes() == b
    first, last = result["attempts"]
    assert first["status"] == "INVALID" and first["metrics"] is None
    assert last["status"] == "COMPLETED" and last["metrics"] is not None
    assert first["terminal_evidence"]["completed_measurements_eligible"] is False
    assert last["terminal_evidence"]["completed_measurements_eligible"] is True
    curve = result["telemetry_delay"]["curves"][0]
    assert curve["status"] == "unobserved_nominal"
    assert all(p["change_from_nominal"] is None for p in curve["points"])


@pytest.mark.negative
@pytest.mark.parametrize("member", ["receipt", "summary", "plan"])
@pytest.mark.parametrize("phase", ["observe", "render"])
def test_passive_release_rechecks_earlier_evidence(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
    member: str,
) -> None:
    from pacd_sim.metrics import registered
    from pacd_sim.metrics.telemetry_delay import telemetry_delay
    from pacd_sim.reproducibility.receipts import receipt_path_for

    ws = isolated_workspace
    planner = runpy.run_path(str(REPO_ROOT / "docs/work_orders/passive_plan.py"))
    full = planner["passive_plan"](ws.repo_root)
    plan = ComparisonPlan.model_validate(
        full.model_dump() | {"attempts": [a.model_dump() for a in full.attempts[2:4]]}
    )
    options, launch = _enroll(ws, plan, command)
    nominal = launch(0)
    launch(1)
    read = ["metrics", *options, FLAG]
    prior = command(*read)
    points = prior["telemetry_delay"]["curves"][0]["points"]
    assert points[1]["change_from_nominal"]["delivered"] == -1
    path = {
        "receipt": receipt_path_for(ws.root, plan.attempts[0].invocation_id),
        "summary": nominal / "derived/episode_summary.csv",
        "plan": Path(options[1]),
    }[member]
    data = path.read_bytes()
    calls = 0
    observe = registered._observe
    render = telemetry_delay

    def change() -> None:
        assert data[0] != 33
        path.write_bytes(b"!" + data[1:])

    def moved(*args: Any, **kwargs: Any) -> registered.Outcome:
        nonlocal calls
        calls += 1
        if calls == 2:
            change()
        return observe(*args, **kwargs)

    def late(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = render(*args, **kwargs)
        change()
        return result

    if phase == "observe":
        monkeypatch.setattr(registered, "_observe", moved)
    else:
        monkeypatch.setattr(registered, "telemetry_delay", late)
    if member == "plan" or phase == "render":
        refused = command(*read, code=2)
        assert refused["status"] == "INVALID" and "changed" in refused["reason"]
        assert (
            not {"attempts", "observed_counts", "telemetry_delay", "report_sha256"} & refused.keys()
        )
    else:
        report = command(*read)
        left, right = report["attempts"]
        assert left["status"] == "INVALID" and left["metrics"] is None
        assert right["status"] == "COMPLETED" and right["metrics"] is not None
        assert report["completion_fraction"]["denominator"] == 2
        first, second = report["telemetry_delay"]["curves"][0]["points"]
        assert first["observed"] is None and second["observed"] is not None
        assert first["change_from_nominal"] is second["change_from_nominal"] is None
    assert path.read_bytes() != data


def _enroll(
    ws: IsolatedWorkspace, plan: ComparisonPlan, command: Command
) -> tuple[list[str], Callable[[int], Path]]:
    path = ws.root / "delay-grid.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]

    def launch(i: int) -> Path:
        a = plan.attempts[i]
        return Path(
            command(
                "diagnostic",
                "--scenario",
                str(ws.config_root / "scenarios" / (a.expected.scenario + ".yaml")),
                "--baseline",
                str(ws.config_root / "defenders/static_review.yaml"),
                "--metrics",
                str(ws.config_root / "metrics" / SENSING_EVIDENCE_FILE),
                "--seed",
                str(a.seed),
                *args,
                "--invocation-id",
                a.invocation_id,
            )["run_dir"]
        )

    return args, launch


def _check_visible(command: Command, nominal: Path, delayed: Path) -> None:
    def visible(root: Path) -> list[dict[str, Any]]:
        trace = command("defender-trace", str(root))["defender_trace"]
        return [r["observation"] for r in trace["decisions"]]

    expected = [o | {"tick": o["tick"] + 2} for o in visible(nominal) if o["tick"] <= 6]
    assert visible(delayed) == expected
    assert expected[-1]["tick"] == 8
    census = command("verify", str(delayed), "--show-sensor-coverage", "--show-policy-trace")[
        "sensor_coverage"
    ]
    deliveries = sorted(
        (s for s in census["opportunities"] if s["status"] == "delivered"),
        key=lambda s: (s["delivered_tick"], s["measured_tick"], s["event_id"], s["sensor_id"]),
    )
    steps = command("evidence-trace", str(delayed))["evidence_trace"]["decisions"]
    rows = [json.loads(line) for line in (delayed / "raw/events.jsonl").read_bytes().splitlines()]
    decisions = [r for r in rows if r["event_type"] == "baseline_decision"]
    opaque: dict[str, int] = {}
    for i, (fact, step, reading, decision) in enumerate(
        zip(deliveries, steps, expected, decisions, strict=True), 1
    ):
        assert set(reading) == {"tick", "subject_id", "signal"}
        assert (
            fact["measured_tick"] <= fact["delivered_tick"] == reading["tick"] == decision["tick"]
        )
        binding = json.loads(decision["payload_json"])
        assert binding["observation_id"] == fact["observation_id"]
        assert binding["observation_sha256"] == canonical_sha256(reading)
        assert step["reading"] == {
            "observation_key": i,
            "source_key": opaque.setdefault(fact["sensor_id"], len(opaque) + 1),
            "subject_id": reading["subject_id"],
            "signal": reading["signal"],
            "measured_tick": fact["measured_tick"],
            "delivered_tick": reading["tick"],
        }
        assert step["freshness"] == (
            "fresh" if reading["tick"] - fact["measured_tick"] <= 3 else "stale"
        )
    candidates = [r["action_id"] for r in rows if r["event_type"] == "candidate_action"]
    assert len(set(candidates)) == len(candidates) == 3
    for kind in ("safety_decision", "verification", "audit"):
        assert [r["action_id"] for r in rows if r["event_type"] == kind] == candidates
    for row in rows:
        assert row["event_type"] != "simulated_execution" and row["outcome"] != "executed"
        if row["event_type"] == "safety_decision":
            assert row["disposition"] == "ESCALATE"
        if row["event_type"] == "verification":
            assert row["outcome"] == "not_executed"
            state = json.loads(row["payload_json"])
            assert state["state_before_digest"] == state["state_after_digest"]
    assert [
        r["action_id"]
        for r in rows
        if r["event_type"] == "guarded_review" and r["outcome"] == "denied"
    ] == candidates[:2]


@pytest.mark.reproducibility
def test_both_seeds_and_incomplete_controls(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    planner = runpy.run_path(str(REPO_ROOT / "docs/work_orders/passive_plan.py"))
    original: ComparisonPlan = planner["passive_plan"](ws.repo_root)
    cells = [
        a
        for a in original.attempts
        if a.expected.scenario in {"diagnostic_sensor_fabric", "diagnostic_sensor_delayed"}
    ]
    for i, source in enumerate((cells[1], cells[2], cells[1]), 5):
        cells.append(
            source.model_copy(
                update={
                    "attempt_id": f"extra-{i}",
                    "invocation_id": f"{i:032x}",
                    "cell_id": f"extra-{i}",
                    "comparison_mode": "system_level" if i == 7 else "controlled",
                }
            )
        )
    plan = ComparisonPlan.model_validate(
        original.model_dump() | {"attempts": [c.model_dump() for c in cells]}
    )
    args, launch = _enroll(ws, plan, command)
    runs = {i: launch(i) for i in (0, 1, 3, 4, 7)}
    failure = harness._create_invocation_ownership(
        ws.output_root, ws.root, 424242, invocation_id=plan.attempts[5].invocation_id, plan=plan
    )
    harness._retain_interrupted_evidence(ws.root, failure, RuntimeError("synthetic interruption"))
    partial = command("metrics", *args, FLAG)["telemetry_delay"]
    assert partial["declared_slots"] == 8
    assert partial["outside_grid"] == [{"attempt_id": "extra-7", "status": "COMPLETED"}]
    first, second = partial["curves"]
    repeats = first["points"][1]
    assert repeats["status_counts"] == {"COMPLETED": 2, "FAILED": 1}
    assert repeats["distinct_verified_results"] == 1
    assert second["status"] == "unobserved_nominal" and second["points"][0]["observed"] is None
    assert second["points"][1]["observed"]["lost"] == 0
    assert all(p["change_from_nominal"] is None for p in second["points"])
    runs[2] = launch(2)
    for index in (0, 2):
        _check_visible(command, runs[index], runs[index + 1])
    replay = [command("verify", str(runs[i]))["raw_semantic_hash"] for i in (1, 4, 3)]
    assert replay[0] == replay[1] != replay[2]
    for i in (1, 4):
        verified, summary = verify_run_with_summary(
            runs[i], workspace_root=ws.root, repo_root=ws.repo_root
        )
        assert verified.valid and summary is not None
        write_episode_summary(
            summary.episode,
            ws.root / "var/tmp" / f"rebuilt-{i}",
            workspace_root=ws.root,
            expected_hashes={
                "episode_summary.csv": summary.csv_sha256,
                "episode_summary.parquet": summary.parquet_sha256,
            },
        )
    legacy = command("metrics", *args, "--telemetry-degradation")
    report = command("metrics", *args, "--telemetry-degradation", FLAG)
    (ws.root / "paired.json").write_bytes(canonical_json_bytes(report))
    assert "telemetry_delay" not in legacy
    grid = report.pop("telemetry_delay")
    assert report.pop("report_sha256") == canonical_sha256(report | {"telemetry_delay": grid})
    assert legacy.pop("report_sha256") == canonical_sha256(legacy)
    assert report == legacy and report["reportable"] is False
    assert [row["status"] for row in report["attempts"]] == ["COMPLETED"] * 5 + [
        "FAILED",
        "INCOMPLETE",
        "COMPLETED",
    ]
    assert all(report["attempts"][i]["metrics"] is None for i in (5, 6))
    assert "metric_id" not in grid
    assert [c["seed"] for c in grid["curves"]] == [424242, 424243]
    for curve, deliveries, stale in zip(
        grid["curves"], ((9, 7), (11, 10)), ((1, 2), (1, 4)), strict=True
    ):
        assert curve["status"] == "all_levels_observed"
        for i, point in enumerate(curve["points"]):
            data = point["observed"]
            assert point["additional_delay_ticks"] == 2 * i
            assert data["scheduled_within_horizon"] == 12 - 2 * i
            assert data["covered"] == 14
            assert "arrived_by_horizon" not in data
            assert data["delivery_fraction"]["denominator"] == 12 - 2 * i
            assert data["delivery_fraction"]["numerator"] == deliveries[i]
            assert data["covered"] == data["scheduled_within_horizon"] + data["censored"]
            assert data["not_covered"] == 4 and data["censored"] == 2 + 2 * i
            assert data["delivered"] == deliveries[i] and data["lost"] == 12 - 2 * i - deliveries[i]
            assert data["quiet_delivered"] == 2 and data["submitted_candidates"] == 3
            assert data["stale_at_delivery"] == stale[i]
            assert data["fresh_at_delivery"] == deliveries[i] - stale[i]
            trace = data["attribution"]
            assert len(trace["readings"]) == data["delivered"]
            assert trace["candidates"]["fresh"] == trace["candidates"]["total"] == 3
            assert trace["review_responses"]["stale"] == trace["review_responses"]["total"] == 2
            assert trace["executions"]["total"] == 0
            for stage in ("candidates", "review_responses", "executions"):
                counts = trace[stage]
                assert set(counts) == {"total", "fresh", "stale"}
                assert counts["total"] == counts["fresh"] + counts["stale"]
            submitted = [r for r in trace["readings"] if r["candidate_action_id"]]
            assert len(submitted) == 3
            assert any(
                r["decision_outcome"] == "duplicate_suppressed" and not r["action_events"]
                for r in trace["readings"]
            )
            for row, original_age in zip(submitted, (1, 0, 1), strict=True):
                assert row["observation_sequence"] < row["evidence_sequence"]
                assert row["evidence_sequence"] < row["belief_sequence"] < row["decision_sequence"]
                assert row["evidence_id"] == "evidence-" + row["observation_id"]
                stages = row["action_events"]
                assert stages[0]["age_ticks"] == original_age + 2 * i
                assert stages[0]["freshness"] == "fresh"
                assert stages[1]["disposition"] == "ESCALATE"
                assert stages[2]["outcome"] == "not_executed"
                assert stages[2]["state_before_digest"] == stages[2]["state_after_digest"]
                assert stages[3]["outcome"] == "recorded"
                if row == submitted[-1]:
                    assert stages[-1]["outcome"] == "pending"
                else:
                    assert stages[-1]["outcome"] == "denied"
                    assert stages[-1]["age_ticks"] == original_age + 2 * i + 4
                    assert stages[-1]["freshness"] == "stale"
                    assert stages[-1]["request_digest"] == stages[-2]["request_digest"]
            assert point["change_from_nominal"] == {
                "delivered": deliveries[i] - deliveries[0],
                "submitted_candidates": 0,
            }
    for wrong in ([str(runs[0])], args[:2], [*args[:3], "a" * 64]):
        denied = command("metrics", *wrong, FLAG, code=2)
        assert denied["status"] == "INVALID" and "telemetry_delay" not in denied


@pytest.mark.reproducibility
def test_loss_strata_require_their_own_delay_control(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    planner = runpy.run_path(str(REPO_ROOT / "docs/work_orders/passive_plan.py"))
    plan: ComparisonPlan = planner["passive_plan"](ws.repo_root, include_half=True)
    assert len(plan.attempts) == 9
    args, launch = _enroll(ws, plan, command)
    for i in (0, 3, 6, 7):
        launch(i)
    partial = command("metrics", *args, FLAG)["telemetry_delay"]
    assert partial["declared_slots"] == 9 and not partial["outside_grid"]
    nominal, half, empty, complete = partial["curves"]
    assert nominal["status"] == "partial"
    assert nominal["seed"] == half["seed"] == 424242
    assert nominal["additional_delivery_loss_exact"] == "0"
    assert half["status"] == empty["status"] == "unobserved_nominal"
    assert half["points"][1]["change_from_nominal"] is None
    assert complete["status"] == "all_levels_observed"
    launch(2)
    report = command("metrics", *args, FLAG, "--telemetry-degradation")
    assert "telemetry_degradation" in report
    curves = report["telemetry_delay"]["curves"]
    assert curves[0] == nominal and curves[2] == empty and curves[3] == complete
    for curve, received, quiet, submitted in [(curves[1], 5, 2, 2), (curves[3], 4, 0, 3)]:
        assert curve["additional_delivery_loss_exact"] == "1/2"
        assert curve["status"] == "all_levels_observed"
        assert len(curve["verified_input_families"]) == 1
        assert curve["verified_input_families"] != nominal["verified_input_families"]
        early, late = [point["observed"] for point in curve["points"]]
        assert (early["delivered"], late["delivered"]) == (received, 4)
        assert (early["lost"], late["lost"]) == (12 - received, 6)
        assert early["quiet_delivered"] == late["quiet_delivered"] == quiet
        assert early["submitted_candidates"] == late["submitted_candidates"] == submitted
        assert late["attribution"]["candidates"]["total"] == submitted
        assert curves[0]["points"][1]["change_from_nominal"] is None
        assert curve["points"][1]["change_from_nominal"]["delivered"] == 4 - received
        for a, b in zip(early["opportunities"], late["opportunities"], strict=True):
            assert (a["sensor_id"], a["event_id"]) == (b["sensor_id"], b["event_id"])
            if b["due_tick"] is None:
                assert a == b and b["status"] == "not_covered"
                continue
            assert b["due_tick"] == a["due_tick"] + 2
            if b["due_tick"] > 8:
                assert b["status"] == "censored" and b["signal"] is b["quiet"] is None
            else:
                assert b["status"] == a["status"] and b["signal"] == a["signal"]


@pytest.mark.scenario
def test_separate_approved_fixture_traces_actual_execution(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    """Opposite scripted response in a separate checkout, outside the fixed denial cohort."""
    ws = isolated_workspace
    path = ws.config_root / "scenarios/diagnostic_sensor_fabric.yaml"
    text = path.read_text(encoding="utf-8")
    assert "response: deny" in text
    path.write_text(text.replace("response: deny", "response: approve"), encoding="utf-8")
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=PACD Test",
            "-c",
            "user.email=pacd-test@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "separate simulated approval",
            "--",
            str(path.relative_to(ws.repo_root)),
        ],
        cwd=ws.repo_root,
        check=True,
    )
    planner = runpy.run_path(str(REPO_ROOT / "docs/work_orders/passive_plan.py"))
    plan: ComparisonPlan = planner["passive_plan"](ws.repo_root)
    pin, launch = _enroll(ws, plan, command)
    launch(0)
    launch(1)
    curve = command("metrics", *pin, FLAG)["telemetry_delay"]["curves"][0]
    assert curve["status"] == "mismatched_non_delay_inputs"
    nominal, delayed = curve["points"]
    assert nominal["change_from_nominal"] is delayed["change_from_nominal"] is None
    joined = nominal["observed"]["attribution"]
    assert joined["review_responses"]["total"] == 2
    assert joined["executions"]["total"] == joined["executions"]["stale"] == 1
    # The first dispatch changes the state bound to the second approval.
    # This refusal must remain visible without being counted as an execution.
    histories = [r["action_events"] for r in joined["readings"] if r["candidate_action_id"]]
    first, second, third = histories
    assert [e["outcome"] for e in first][-3:] == ["executed", "verified", "mission_effect"]
    assert [e["outcome"] for e in second][-2:] == ["approved", "unauthorized"]
    assert second[-1]["timely"] is True and second[-1]["prestate_matches"] is False
    assert second[-1]["reviewed_action_id"] and second[-1]["execution_id"] is None
    assert third[-1]["outcome"] == "refused"
    assert joined["executions"] == {"total": 1, "fresh": 0, "stale": 1}
    assert delayed["observed"]["attribution"]["executions"]["total"] == 0
    executed = [
        e
        for reading in joined["readings"]
        for e in reading["action_events"]
        if e["outcome"] == "executed"
    ]
    assert [e["age_ticks"] for e in executed] == [5]
    assert executed[0]["broker_disposition"] == "EXECUTED"
    assert all(
        e["execution_id"] and e["state_before_digest"] != e["state_after_digest"] for e in executed
    )


@pytest.mark.negative
@pytest.mark.parametrize("change", ["loss", "clock", "mean", "receipt"])
def test_genuine_foreign_control_or_invalid_partner_withholds_comparison(
    isolated_workspace: IsolatedWorkspace, command: Command, change: str
) -> None:
    ws = isolated_workspace
    if change != "receipt":
        path = ws.config_root / "scenarios" / "diagnostic_sensor_delayed.yaml"
        before, after = {
            "loss": ("delivery_probability: 1.0", "delivery_probability: 0.75"),
            "clock": ("delay_ticks: 3", "delay_ticks: 4"),
            "mean": ("signal_mean: 0.85", "signal_mean: 0.8"),
        }[change]
        original = path.read_text(encoding="utf-8")
        assert before in original
        path.write_text(original.replace(before, after, 1), encoding="utf-8")
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=PACD Test",
                "-c",
                "user.email=pacd-test@example.invalid",
                "commit",
                "--quiet",
                "-m",
                "alternate delay fixture",
                "--",
                str(path.relative_to(ws.repo_root)),
            ],
            cwd=ws.repo_root,
            check=True,
        )
    planner = runpy.run_path(str(REPO_ROOT / "docs/work_orders/passive_plan.py"))
    plan: ComparisonPlan = planner["passive_plan"](ws.repo_root)
    pin, launch = _enroll(ws, plan, command)
    launch(0)
    alternate = launch(1)
    if change == "receipt":
        # Only the synthetic test artifact changes. The original receipt cannot certify it.
        with (alternate / "derived/episode_summary.csv").open("ab") as f:
            f.write(b"substitution")
    report = command("metrics", *pin, FLAG)
    curve, missing = report["telemetry_delay"]["curves"]
    assert (curve["seed"], missing["seed"]) == (424242, 424243)
    assert missing["status"] == "unobserved_nominal"
    assert all(p["observed"] is p["change_from_nominal"] is None for p in missing["points"])
    assert all(p["change_from_nominal"] is None for p in curve["points"])
    assert curve["status"] == ("mismatched_non_delay_inputs" if change == "mean" else "partial")
    peer = curve["points"][1]
    if change == "receipt":
        assert peer["attempts"][0]["status"] == "INVALID" and peer["observed"] is None
    elif change != "mean":
        assert peer["attempts"][0]["reason"] == "unqualified_delay_input"
        assert peer["observed"] is None
