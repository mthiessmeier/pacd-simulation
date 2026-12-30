"""Replay every predeclared sensing slot with a model benefit or an adverse charge."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan, PlannedAttempt
from pacd_sim.constants import MISSION_METRIC_FILE, WEAK_NEED_FILES
from pacd_sim.defenders.observations import BaselineObservation
from pacd_sim.harness import run as harness
from pacd_sim.harness.variation_regimes import variation_plan
from pacd_sim.polymorphism.sensing import sensing_decision
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command
from .test_matched_evidence_loss import _loss

FLAGS = (
    "--negative-controls",
    "--switching-cost",
    "--mission-impact",
    "--execution-outcomes",
    "--attempt-safety",
    "--terminal-evidence",
    "--fairness-modes",
)
type Record = dict[str, Any]


def _plan(ws: IsolatedWorkspace) -> ComparisonPlan:
    return variation_plan(git_commit(ws.repo_root), [f"{i:032x}" for i in range(1, 13)])


def _pin(ws: IsolatedWorkspace, plan: ComparisonPlan) -> list[str]:
    pin = canonical_sha256(plan)
    path = ws.root / f"{pin}.json"
    with path.open("xb") as output:
        output.write(canonical_json_bytes(plan))
    return ["--plan", str(path), "--plan-sha256", pin]


def _call(ws: IsolatedWorkspace, slot: PlannedAttempt, *pin: str) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / (slot.expected.scenario + ".yaml")),
        "--baseline",
        str(ws.config_root / "defenders" / (slot.expected.condition.removesuffix("_v1") + ".yaml")),
        "--metrics",
        str(ws.config_root / "metrics" / MISSION_METRIC_FILE),
        "--seed",
        str(slot.seed),
        "--invocation-id",
        slot.invocation_id,
        *pin,
    ]


def _check_slot(run: Path, slot: PlannedAttempt, row: Record, i: int) -> None:
    # Separate hand oracles. Each role sees the same 0.9 at its only opportunity.
    case, role = divmod(i, 3)
    switched = role == 0 or (role == 1 and case == 0)
    price = [0.25, 0.95, 0.95, 0.95][case]
    latent = [0.86, 0.86, 0.86, 0.9][case]
    charge = price if switched else 0
    known = [5, 5, 8, 8][case] if switched else 8
    assert row["observed"] == slot.expected.model_dump() and row["observed_seed"] == 424242
    assert row["observed_invocation_id"] == slot.invocation_id
    assert row["metrics_sha256"] == canonical_sha256(row["metrics"])
    config = json.loads((run / "canonical_config.json").read_bytes())
    assert canonical_sha256(config) == slot.expected.config_sha256
    raw = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
    assert raw == pq.read_table(run / "raw/events.parquet").to_pylist()
    readings = [r for r in raw if r["event_type"] == "observation"]
    payloads = [json.loads(r["payload_json"]) for r in readings]
    assert [r["tick"] for r in readings] == [2, 2, 3, 5]
    assert [p["event_id"] for p in payloads] == [e["id"] for e in config["scenario"]["events"]]
    assert all(p["event_kind"] == "benign_administrative" for p in payloads)
    assert [p["latent_signal"] for p in payloads] == [latent] * 4
    assert [p["signal"] for p in payloads] == [0.9] * 3 + [latent if switched else 0.9]
    assert [p["sensing_profile"] for p in payloads] == ["default"] * 3 + [
        "alternate" if switched else "default"
    ]
    decisions = [r for r in raw if r["event_type"] == "baseline_decision"]
    reason = "proposed" if switched else ("disabled" if role == 2 else "no_positive_gain")
    assert [r["outcome"] for r in decisions] == [reason] + ["outside_opportunity"] * 3
    choice = json.loads(decisions[0]["payload_json"])
    assert choice["policy"] == slot.expected.condition and choice["opportunity"]
    assert choice["switch_cost"] == price and choice["budget"] == 1
    assert choice["detectability"] == (1 if case >= 2 else 0.25)
    observed = row["metrics"]
    guarded = observed["guarded_review"]
    cost = guarded["switching_cost"]
    assert cost["sensing_exposure"] == {
        "horizon_ticks": 8,
        "alternate_profile_ticks": 4 if switched else 0,
        "expected_known_profile_ticks": known,
    }
    assert cost["operational_cost"] == {"unit": "normalized_switch_cost", "value": charge}
    assert cost["mission_cost"] == {"unit": "criticality_weighted_mission_ticks", "value": 0}
    assert guarded["sensing_operator"]["verified_switch_count"] == int(switched)
    assert guarded["sensing_operator"]["switch_cost_spent"] == charge
    assert observed["mission_measurements"]["loss_fraction_exact"] == "0"
    assert observed["counts"]["prohibited_execution_count"] == 0
    assert observed["counts"]["escalated_action_count"] == int(switched)
    assert row["execution_outcomes"]["whole_episode_execution_count"] == int(switched)
    lifecycle = [r for r in raw if r["event_type"] == "guarded_review"]
    if not switched:
        assert not lifecycle and not cost["charges"] and not row["execution_outcomes"]["executions"]
        return
    assert [(r["tick"], r["outcome"]) for r in lifecycle] == [
        (2, "pending"),
        (4, "approved"),
        (4, "executed"),
        (4, "verified"),
        (4, "mission_effect"),
    ]
    pending, _, issued, verified, _ = [json.loads(r["payload_json"]) for r in lifecycle]
    binding = pending["binding"]
    (referral,) = [r for r in raw if r["event_type"] == "safety_decision"]
    assert referral["disposition"] == "ESCALATE"
    assert binding["referral_digest"] == json.loads(referral["payload_json"])["action_digest"]
    assert binding["action"]["action_type"] == "switch_sensing_profile"
    assert binding["action"]["target_id"] == "session-guarded-user"
    assert binding["action"]["mission_cost"] == price
    assert issued["adapter"] == "simulated_only" and issued["network_enabled"] is False
    assert issued["policy_decision"]["disposition"] == "APPROVE"
    assert issued["policy_decision"]["action_digest"] == canonical_sha256(binding["action"])
    assert cost["charges"] == [
        {
            "request_digest": canonical_sha256(binding),
            "tick": 4,
            "action_id": verified["verification"]["action_id"],
            "execution_id": verified["verification"]["execution_id"],
            "operational_cost": price,
            "mission_cost": 0,
        }
    ]


@pytest.mark.reproducibility
def test_switch_price_and_need_on_the_same_sensing_opportunity(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    pin = _pin(ws, plan)
    read = ["metrics", *pin, *FLAGS]
    initial = command(*read)
    assert initial["status_counts"]["INCOMPLETE"] == len(plan.attempts) == 12
    assert initial["negative_controls"]["unassessed_known_cases"] == 48
    assert all(a["metrics"] is None for a in initial["attempts"])
    offers = []

    def observe(
        policy: str, reading: BaselineObservation, ordinal: int, price: float, budget: float
    ) -> str:
        if ordinal == 1:
            assert type(reading) is BaselineObservation
            assert vars(reading) == {
                "subject_id": "identity-guarded-user",
                "signal": 0.9,
                "tick": 2,
            }
            assert not reading.__pydantic_extra__ and not reading.__pydantic_private__
            offers.append((policy, price, budget))
        return sensing_decision(policy, reading, ordinal, price, budget)

    with patch.object(harness, "sensing_decision", observe):
        runs = [Path(command(*_call(ws, a, *pin))["run_dir"]) for a in plan.attempts]
    assert offers == [
        (slot.expected.condition, 0.25 if i < 3 else 0.95, 1.0)
        for i, slot in enumerate(plan.attempts)
    ]
    report = command(*read)
    assert report["plan_sha256"] == pin[-1] and not report["reportable"]
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    assert report["fairness_modes"]["modes"][0]["verified_attempts"] == 12
    assert report["negative_controls"]["classified_cases"] == 48
    for i, (run, slot, row) in enumerate(zip(runs, plan.attempts, report["attempts"], strict=True)):
        assert row["observed_plan_sha256"] == pin[-1]
        _check_slot(run, slot, row, i)
    assert command(*read) == report
    for i in (0, 9):
        directory = str(runs[i])
        assert command("verify", directory)["execution_identity_assured"]
        one = command("metrics", directory, "--switching-cost")["metrics"]["guarded_review"]
        registered = report["attempts"][i]["metrics"]["guarded_review"]
        assert one["switching_cost"] == registered["switching_cost"]


@pytest.mark.negative
def test_misallocation_or_missing_peer_refused_before_ownership(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    pin = _pin(ws, plan)
    weak = _call(ws, plan.attempts[9])
    prior = _call(ws, plan.attempts[0])
    for bad in (
        weak,
        [*weak, *pin[:-1], "0" * 64],
        [*weak[:4], str(ws.config_root / "defenders/sensing_scheduled.yaml"), *weak[5:], *pin],
        [*weak[:4], str(ws.config_root / "defenders/sensing_disabled.yaml"), *weak[5:], *pin],
        [*weak[:8], "424243", *weak[9:], *pin],
        [*weak, "--policy", str(ws.config_root / "policies/diagnostic_safety.yaml"), *pin],
    ):
        assert command(*bad, code=2)["status"] == "INVALID"
    for stem in ("incomplete", "changed", "no_audit"):
        data = plan.model_dump(mode="json")
        if stem == "incomplete":
            data["attempts"].pop()
        elif stem == "changed":
            data["attempts"][-1]["expected"]["config_sha256"] = "1" * 64
        else:
            data.pop("failure_audit")
        altered = _pin(ws, ComparisonPlan.model_validate(data))
        for args in (prior, weak):
            assert "Variation controls" in command(*args, *altered, code=2)["reason"]
    loader = harness.load_yaml_config

    def substitute_price(path: Path) -> Record:
        config: Record = loader(path)
        if path.name in {"diagnostic_sensing_transparent.yaml", "diagnostic_sensing_costly.yaml"}:
            config["sensing_operator"]["switch_cost"] = 0.25
        return config

    with patch.object(harness, "load_yaml_config", substitute_price):
        assert "configuration differs" in command(*weak, *pin, code=2)["reason"]
        substituted = _call(ws, plan.attempts[6], *pin)
        assert "exact sensing script" in command(*substituted, code=2)["reason"]
    (ws.root / "var/tmp").mkdir(parents=True, exist_ok=True)
    with _loss(ws, [ws.config_root / "scenarios" / name for name in WEAK_NEED_FILES]):
        assert command(*prior, *pin, code=2)["status"] == "INVALID"
        # Older unplanned or separately enrolled profiles do not need either new file.
        hashes = harness.validate_diagnostic_configuration_files(
            ws.repo_root,
            scenario_file="diagnostic_sensing_nominal.yaml",
            defender_file="sensing_fixed.yaml",
            metric_file=MISSION_METRIC_FILE,
        )
        assert hashes["config_hash"] == plan.attempts[0].expected.config_sha256
    assert not (ws.root / "var/invocations").exists()


@pytest.mark.negative
def test_missing_receipt_interruption_and_unlaunched_slots_stay_in_the_plan(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = _plan(ws)
    pin = _pin(ws, plan)
    read = ["metrics", *pin, *FLAGS]
    benefit, expensive, redundant = plan.attempts[0], plan.attempts[3], plan.attempts[9]
    command(*_call(ws, benefit, *pin))
    command(*_call(ws, expensive, *pin))
    with patch.object(harness, "summarize_raw_events", side_effect=RuntimeError("after raw")):
        assert command(*_call(ws, redundant, *pin), code=1)["status"] == "FAILED"
    with _loss(ws, [ws.root / "var/receipts" / f"{expensive.invocation_id}.json"]):
        report = command(*read)
    assert report["completion_fraction"]["denominator"] == 12
    assert report["completion_fraction"]["numerator"] == 1
    assert report["status_counts"]["INCOMPLETE"] == 9
    assert report["negative_controls"]["unassessed_known_cases"] == 44
    rows = report["attempts"]
    assert [r["attempt_id"] for r in rows] == [a.attempt_id for a in plan.attempts]
    assert rows[3]["status"] == "INVALID" and rows[3]["exclusion_stage"] == "terminal_verification"
    assert rows[9]["status"] == "FAILED"
    assert rows[9]["execution_outcomes"]["known_execution_count"] == 1
    assert rows[9]["execution_outcomes"]["whole_episode_execution_count"] is None
    assert all(r["metrics"] is r["metrics_sha256"] is None for r in rows[1:])
    assert report["observed_counts"] == rows[0]["metrics"]["counts"]
    restored = command(*read)
    assert restored["completion_fraction"]["numerator"] == 2
    assert restored["attempts"][9] == rows[9]


@pytest.mark.reproducibility
def test_prior_costly_plan_keeps_default_output_and_skipped_slot(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    original = _plan(ws)
    plan = ComparisonPlan(
        format="pacd-development-comparison-plan-v1",
        evidence_label="NON_REPORTABLE_DIAGNOSTIC",
        attempts=original.attempts[3:5],
    )
    pin = _pin(ws, plan)
    run = command(*_call(ws, plan.attempts[0], *pin))["run_dir"]
    legacy = command("metrics", run)["metrics"]
    assert "switching_cost" not in legacy["guarded_review"]
    ordinary = command("metrics", *pin)
    complete, reserved = ordinary["attempts"]
    assert complete["metrics"] == legacy
    assert reserved["status"] == "INCOMPLETE" and reserved["metrics"] is None
    extended = command("metrics", *pin, "--switching-cost")["attempts"][0]["metrics"]
    charge = extended["guarded_review"].pop("switching_cost")
    assert charge["operational_cost"]["value"] == 0.95
    assert canonical_json_bytes(extended) == canonical_json_bytes(legacy)
    assert command("metrics", *pin) == ordinary
