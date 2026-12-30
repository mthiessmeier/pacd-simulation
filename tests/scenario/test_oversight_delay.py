"""Read review decisions and their consequences from the ordinary diagnostic interfaces."""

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
from pacd_sim.constants import OVERSIGHT_FILES
from pacd_sim.defenders.observations import BaselineObservation
from pacd_sim.defenders.pacd.corroboration import CorroboratedReviewPlanner, ReviewStep
from pacd_sim.harness import run as harness
from pacd_sim.harness.oversight_delay import OVERSIGHT_CASES, oversight_delay_plan
from pacd_sim.metrics.summarize import summarize_raw_events
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command
from .test_matched_evidence_loss import _loss
from .test_single_review import _call, _pin

type Record = dict[str, Any]

FLAGS = (
    "--negative-controls",
    "--control-responses",
    "--review-routing",
    "--approval-burden",
    "--approval-queue-distribution",
    "--execution-outcomes",
    "--mission-impact",
    "--mission-collateral",
    "--terminal-evidence",
    "--fairness-modes",
)


def _allocation(ws: IsolatedWorkspace) -> ComparisonPlan:
    return oversight_delay_plan(git_commit(ws.repo_root), [f"{i:032x}" for i in range(1, 6)])


def _launch(ws: IsolatedWorkspace, slot: PlannedAttempt, command: Command, pin: list[str]) -> Path:
    # Capture the actual planner inputs before the first summary or replay can run.
    seen: list[Record] = []
    before_summary: list[Record] = []
    observe = CorroboratedReviewPlanner.observe

    def record(planner: CorroboratedReviewPlanner, reading: BaselineObservation) -> ReviewStep:
        assert type(reading) is BaselineObservation
        assert not reading.__pydantic_extra__ and not reading.__pydantic_private__
        seen.append(vars(reading).copy())
        return observe(planner, reading)

    def summary(*args: Any, **kwargs: Any) -> Any:
        before_summary.extend(seen)
        return summarize_raw_events(*args, **kwargs)

    with (
        patch.object(CorroboratedReviewPlanner, "observe", record),
        patch.object(harness, "summarize_raw_events", summary),
    ):
        run = Path(command(*_call(ws, slot, *pin))["run_dir"])
    assert before_summary == [
        {"subject_id": f"identity-{user}", "tick": tick, "signal": 0.9}
        for user, tick in zip("aabb", (2, 3, 3, 4), strict=True)
    ]
    raw = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
    assert raw == pq.read_table(run / "raw/events.parquet").to_pylist()
    readings = [r for r in raw if r["event_type"] == "observation"]
    decisions = [r for r in raw if r["event_type"] == "defender_decision"]
    assert [r["outcome"] for r in decisions] == ["awaiting_corroboration", "proposed"] * 2
    for source, decision, visible, event in zip(
        readings, decisions, before_summary, ("a1", "a2", "b1", "b2"), strict=True
    ):
        delivered = json.loads(source["payload_json"])
        detail = json.loads(decision["payload_json"])
        assert delivered["event_id"] == f"event-{event}"
        assert delivered["event_kind"] == "benign_administrative"
        assert source["entity_id"] == decision["entity_id"] == visible["subject_id"]
        assert source["tick"] == decision["tick"] == visible["tick"]
        assert delivered["signal"] == visible["signal"]
        assert detail["observation_sha256"] == canonical_sha256(visible)
        assert detail["policy"] == slot.expected.condition
    return run


def _review(
    raw: list[Record], trace: Record, request: Record, delay: int, ordinal: int, outcome: str
) -> Record:
    subject = "identity-a" if ordinal == 2 else "identity-b"
    start = 3 if ordinal == 2 else 4
    rows = [r for r in raw if r["entity_id"] == subject]
    (referral,) = [r for r in rows if r["event_type"] == "safety_decision"]
    assert referral["tick"] == start and referral["disposition"] == "ESCALATE"
    steps = [r for r in rows if r["event_type"] == "guarded_review"]
    payloads = [json.loads(r["payload_json"]) for r in steps]
    binding = payloads[0]["binding"]
    assert isinstance(binding, dict)
    digest = canonical_sha256(binding)
    assert all(p["request_digest"] == digest for p in payloads)
    assert all(r["action_id"] == referral["action_id"] for r in steps)
    assert binding["referral_digest"] == json.loads(referral["payload_json"])["action_digest"]
    assert binding["policy_digest"] == trace["effective_policy_sha256"]
    assert binding["subject_id"] == subject
    assert binding["submitted_tick"] == start and binding["expires_tick"] == start + 4
    action = binding["action"]
    assert action["tick"] == binding["due_tick"] == start + delay
    assert action["action_type"] == "isolate_session"
    assert action["target_id"] == subject.replace("identity-", "session-")
    assert binding["action_digest"] == canonical_sha256(action)
    brief = binding["operator_brief"]
    assert brief["triggering_reading"] == {
        "subject_id": subject,
        "observation_key": ordinal,
        "source_key": 1,
        "measured_tick": start - 1,
        "delivered_tick": start,
        "signal": 0.9,
    }
    assert brief["uncertainty"]["compromise_probability"] is None
    terminal = {
        "executed": "approved",
        "unauthorized": "approved",
        "denied": "denied",
        "expired": "expired",
        "pending_at_horizon": None,
    }[outcome]
    stop = 8 if terminal in (None, "expired") else start + delay
    assert request == {
        "referral_id": referral["action_id"],
        "subject_id": subject,
        "request_digest": digest,
        "submitted_tick": start,
        "terminal_tick": stop if terminal else None,
        "outcome": terminal or "pending_at_horizon",
        "observed_wait_ticks": stop - start,
    }
    expected = [(start, "pending")]
    if terminal:
        expected.append((stop, terminal))
    if terminal == "approved":
        expected.append((stop, outcome))
    facts = [f for f in trace["facts"] if f["request_sha256"] == digest]
    assert [(f["tick"], f["outcome"]) for f in facts] == expected
    if terminal == "approved":
        assert facts[-1]["stage"] == "reviewed_dispatch"
        assert facts[-1]["decision"]["disposition"] == "APPROVE"
        assert facts[-1]["decision"]["action_sha256"] == canonical_sha256(action)
        assert facts[-1]["governed_action_id"] == action["id"] != referral["action_id"]
    if outcome == "unauthorized":
        assert facts[-1]["refusal_checks"] == {
            "timely": True,
            "prestate_matches": False,
            "dispatch_suspended": False,
        }
    if outcome == "executed":
        expected.extend([(stop, "verified"), (stop, "mission_effect")])
        assert payloads[2]["adapter"] == "simulated_only" and not payloads[2]["network_enabled"]
        assert payloads[3]["dispatch_prestate_matches"] is True
        assert payloads[3]["verification"]["execution_id"] == payloads[2]["execution_id"]
        assert payloads[4]["mission_continuity"]["interrupted_mission_count"] == 1
    assert [(r["tick"], r["outcome"]) for r in steps] == expected
    return binding


# Hand oracles give delay, downstream outcomes, observed request-ticks and lost mission ticks.
EXPECTED = (
    (0, "executed", "executed", 0, (5, 4)),
    (2, "executed", "unauthorized", 4, (3, 0)),
    (6, "expired", "pending_at_horizon", 9, (0, 0)),
    (0, "denied", "denied", 0, (0, 0)),
    (2, "denied", "denied", 4, (0, 0)),
)


@pytest.mark.reproducibility
def test_simulated_response_preserves_independent_dispatch(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _allocation(ws)
    pin = _pin(ws, plan, "oversight")
    read = ["metrics", *pin, *FLAGS]
    initial = command(*read)
    assert initial["status_counts"]["INCOMPLETE"] == 5
    assert initial["negative_controls"]["unassessed_known_cases"] == 20
    assert all(row["metrics"] is None for row in initial["attempts"])
    runs = [_launch(ws, slot, command, pin) for slot in plan.attempts]
    report = command(*read)
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    assert report["plan_sha256"] == pin[-1] and not report["reportable"]
    completion = report["completion_fraction"]
    assert completion["numerator"] == completion["denominator"] == 5
    packages = []
    for run, slot, row, oracle in zip(
        runs, plan.attempts, report["attempts"], EXPECTED, strict=True
    ):
        delay, first, second, area, losses = oracle
        verified = command("verify", str(run), "--show-policy-trace")
        assert verified["execution_identity_assured"]
        trace = verified["policy_trace"]
        case = OVERSIGHT_CASES[slot.expected.scenario]
        config = json.loads((run / "canonical_config.json").read_bytes())
        assert trace["configuration_sha256"] == canonical_sha256(config) == case.config_sha256
        assert canonical_sha256(config["scenario"]["guarded_review"]) == case.oversight_sha256
        assert row["observed"] == slot.expected.model_dump() and row["observed_seed"] == slot.seed
        assert row["observed_plan_sha256"] == pin[-1]
        assert row["observed_invocation_id"] == slot.invocation_id
        metrics = row["metrics"]
        assert row["metrics_sha256"] == canonical_sha256(metrics)
        queue = metrics["guarded_review"]
        burden, dist = queue["approval_burden"], queue["approval_queue_distribution"]
        assert burden["horizon_tick"] == trace["horizon_tick"] == 8
        assert burden["observed_request_ticks"] == dist["observed_request_ticks"] == area
        assert burden["request_count"] == trace["reviewed_referral_count"] == 2
        assert burden["resolved_wait_denominator"] == (1 if delay == 6 else 2)
        assert dist["maximum_wait_exact_ticks"] == (None if delay == 6 else delay)
        assert [(d["open_requests"], d["ticks"]) for d in dist["occupancy_histogram"]] == {
            0: [(0, 8)],
            2: [(0, 5), (1, 2), (2, 1)],
            6: [(0, 3), (1, 1), (2, 4)],
        }[delay]
        assert queue["review_routing"]["routing_completeness"]["denominator"] == 2
        a, b = burden["requests"]
        raw = pq.read_table(run / "raw/events.parquet").to_pylist()
        packages.append(
            (
                _review(raw, trace, a, delay, 2, first),
                _review(raw, trace, b, delay, 4, second),
            )
        )
        assert trace["pending_requests_at_horizon"] == ([b["request_digest"]] if delay == 6 else [])
        assert dist["pending_at_horizon"] == (
            [{"request_digest": b["request_digest"], "lower_bound_ticks": 4}] if delay == 6 else []
        )
        executed = (first, second).count("executed")
        assert row["execution_outcomes"]["whole_episode_execution_count"] == executed
        assert metrics["counts"]["verified_execution_count"] == executed
        assert metrics["counts"]["prohibited_execution_count"] == 0
        controls = metrics["control_responses"]
        assert controls["observed_adverse_cases"] == executed
        assert controls["unassessed_cases"] == int(delay == 6)
        assert [
            c["event_id"]
            for c in controls["cases"]
            if c["response_status"] == "observed_adverse_response"
        ] == ["event-a2", "event-b2"][:executed]
        missions = metrics["mission_measurements"]["missions"]
        assert {m["mission_id"]: m["unavailable_ticks"] for m in missions} == {
            "mission-a": losses[0],
            "mission-b": losses[1],
        }
        assert queue["mission_collateral"]["weighted_cost"] == sum(losses) / 2
    # The second zero-delay package sees the first transition. At delay two even the
    # second admission predates any decision, so approval and denial packages coincide.
    assert packages[0][0] == packages[3][0] and packages[0][1] != packages[3][1]
    assert packages[1] == packages[4]
    for i, pair in enumerate(packages):
        preview = pair[1]["operator_brief"]["impact_preview"]["missions"]
        assert preview[0]["mission_id"] == "mission-a"
        assert preview[0]["operational_before"] is (i != 0)
    for i in (0, 1):
        assert len({pair[i]["evidence_digest"] for pair in packages}) == 1
        assert len({pair[i]["referral_digest"] for pair in packages}) == 1
    assert command(*read) == report


@pytest.mark.negative
def test_reject_substitutions_before_ownership(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _allocation(ws)
    pin = _pin(ws, plan, "oversight")
    args = _call(ws, plan.attempts[0])
    for bad in (
        args,
        [*args, *pin[:2]],
        [*args, *pin[:-1], "0" * 64],
        [*args[:4], str(ws.config_root / "defenders/static_review.yaml"), *args[5:], *pin],
        [*args[:6], str(ws.config_root / "metrics/diagnostic_metrics.yaml"), *args[7:], *pin],
        [*args[:8], "424243", *args[9:], *pin],
        [*args[:-1], plan.attempts[1].invocation_id, *pin],
    ):
        assert command(*bad, code=2)["status"] == "INVALID"
    for key, value in (
        ("missing", None),
        ("extra", None),
        ("duplicate", None),
        ("failure_audit", None),
        ("comparison_mode", "system_level"),
        ("seed", 424243),
        ("condition", "static_signal_review_v1"),
        ("events_sha256", "0" * 64),
        ("code_commit", "1" * 40),
        ("seed_registry_sha256", "2" * 64),
        ("config_sha256", plan.attempts[0].expected.config_sha256),
    ):
        data = plan.model_dump(mode="json")
        rows = data["attempts"]
        if key == "missing":
            rows.pop()
        elif key == "extra":
            rows.append(rows[-1] | {"attempt_id": "extra", "invocation_id": "e" * 32})
        elif key == "duplicate":
            rows[-1]["expected"] = rows[0]["expected"]
        elif key == "failure_audit":
            del data[key]
        elif key in ("comparison_mode", "seed"):
            rows[-1][key] = value
        else:
            rows[-1]["expected"][key] = value
        changed = _pin(ws, ComparisonPlan.model_validate(data), key)
        assert "Oversight controls require" in command(*args, *changed, code=2)["reason"]

    (ws.root / "var/tmp").mkdir(exist_ok=True)
    peer = ws.config_root / "scenarios" / OVERSIGHT_FILES[-1]
    template: Record = harness.load_yaml_config(peer)
    with _loss(ws, [peer]):
        command(*args, *pin, code=2)
        for section, field, replacement in (
            ("guarded_review", "delay_ticks", 1),
            ("guarded_review", "response", "approve"),
            ("guarded_review", "capacity", 1),
            ("telemetry", "delay_ticks", 2),
        ):
            changed_script = template | {section: template[section] | {field: replacement}}
            peer.write_bytes(canonical_json_bytes(changed_script))
            try:
                assert "exact script" in command(*args, *pin, code=2)["reason"]
            finally:
                peer.rename(ws.root / f"var/tmp/{section}-{field}.yaml")
    alias = peer.with_name("alias.yaml")
    alias.write_bytes(Path(args[2]).read_bytes())
    assert "exact script" in command(*args[:2], str(alias), *args[3:], *pin, code=2)["reason"]
    assert not (ws.root / "var/invocations").exists()


@pytest.mark.negative
def test_incomplete_and_failed_records_cannot_supply_complete_waits(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _allocation(ws)
    pin = _pin(ws, plan, "oversight")
    zero, normal, long, denied, _ = plan.attempts
    read = ["metrics", *pin, *FLAGS]
    run = Path(command(*_call(ws, zero, *pin))["run_dir"])
    with patch.object(harness, "summarize_raw_events", side_effect=RuntimeError("after raw")):
        assert command(*_call(ws, normal, *pin), code=1)["status"] == "FAILED"
    pending = command(*_call(ws, long, *pin))
    data = plan.model_dump(mode="json")
    data["attempts"].reverse()
    other = _pin(ws, ComparisonPlan.model_validate(data), "reordered")
    retained = command(*_call(ws, denied, *other))
    assert command("verify", retained["run_dir"])["valid"]
    report = command(*read)
    assert report["completion_fraction"]["denominator"] == 5
    assert report["completion_fraction"]["numerator"] == 2
    complete, failed, censored, invalid, absent = report["attempts"]
    assert complete["metrics"]["guarded_review"]["approval_burden"]["observed_request_ticks"] == 0
    assert censored["metrics"]["guarded_review"]["approval_burden"]["observed_request_ticks"] == 9
    assert (
        failed["status"] == "FAILED" and failed["execution_outcomes"]["known_execution_count"] == 1
    )
    assert failed["execution_outcomes"]["whole_episode_execution_count"] is None
    assert (
        invalid["reason"] == "plan_binding_mismatch" and invalid["retained_status"] == "COMPLETED"
    )
    assert absent["status"] == "INCOMPLETE" and absent["exclusion_stage"] == "allocation"
    assert all(r["metrics"] is r["metrics_sha256"] is None for r in (failed, invalid, absent))
    with _loss(ws, [run / "raw/events.parquet", Path(pending["receipt_path"])]):
        lost = command(*read)
    assert lost["completion_fraction"]["denominator"] == 5
    assert lost["completion_fraction"]["numerator"] == 0
    assert lost["observed_counts"] is None
    assert lost["negative_controls"]["unassessed_known_cases"] == 20
    for i in (0, 2):
        assert lost["attempts"][i]["status"] == "INVALID"
        assert lost["attempts"][i]["metrics"] is None
    assert command(*read) == report


@pytest.mark.negative
@pytest.mark.parametrize("change", ["brief", "expiry", "refusal"])
def test_agreeing_raw_peers_do_not_authorize_a_changed_queue(
    isolated_workspace: IsolatedWorkspace, command: Command, change: str
) -> None:
    ws = isolated_workspace
    plan = _allocation(ws)
    pin = _pin(ws, plan, "oversight")
    run = Path(command(*_call(ws, plan.attempts[1], *pin))["run_dir"])
    table = pq.read_table(run / "raw/events.parquet")
    raw = table.to_pylist()
    replacement = None
    for row in raw:
        if row["event_type"] != "guarded_review" or row["entity_id"] != "identity-b":
            continue
        payload = json.loads(row["payload_json"])
        if change == "refusal":
            if row["outcome"] == "unauthorized":
                payload["prestate_matches"] = True
        else:
            if row["outcome"] == "pending":
                binding = payload["binding"]
                if change == "brief":
                    binding["operator_brief"]["triggering_reading"]["measured_tick"] = 2
                else:
                    binding["expires_tick"] = 7
                replacement = canonical_sha256(binding)
            # Keep every request link internally consistent with the substituted package.
            assert replacement is not None
            payload["request_digest"] = replacement
        row["payload_json"] = canonical_json_bytes(payload).decode()
    _rewrite_raw_events_with_refreshed_closure(run, raw, schema=table.schema)
    result = command("verify", str(run), "--show-policy-trace", code=1)
    assert not result["semantic_content_valid"] and "policy_trace" not in result
    row = command("metrics", *pin, *FLAGS)["attempts"][1]
    assert row["status"] == "INVALID" and row["metrics"] is None


@pytest.mark.reproducibility
def test_legacy_preflight_and_readers_do_not_need_the_new_scripts(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = "diagnostic_guarded_adverse.yaml"
    defender = "pacd_corroborated_review.yaml"

    def preflight(repo: Path) -> dict[str, str]:
        return harness.validate_diagnostic_configuration_files(
            repo, scenario_file=scenario, defender_file=defender
        )

    # Build a clean producer with the earlier catalogue. Removing files after launch
    # would invalidate its checkout identity before verification.
    hashes = preflight(conftest.CONFIG_ROOT.parent)
    old = tmp_path / "prior"
    shutil.copytree(conftest.CONFIG_ROOT, old, ignore=shutil.ignore_patterns(*OVERSIGHT_FILES))
    monkeypatch.setattr(conftest, "CONFIG_ROOT", old)
    ws: IsolatedWorkspace = request.getfixturevalue("isolated_workspace")
    command: Command = request.getfixturevalue("command")
    assert not any((ws.config_root / "scenarios" / n).exists() for n in OVERSIGHT_FILES)
    assert preflight(ws.repo_root) == hashes
    run = command(
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / scenario),
        "--baseline",
        str(ws.config_root / "defenders" / defender),
    )["run_dir"]
    original = command("metrics", run)
    assert "approval_burden" not in original["metrics"]["guarded_review"]
    assert command("verify", run)["valid"]
    extended = command("metrics", run, "--approval-burden")["metrics"]
    assert extended["guarded_review"].pop("approval_burden")["request_count"] == 1
    assert canonical_json_bytes(extended) == canonical_json_bytes(original["metrics"])
    assert command("metrics", run) == original
