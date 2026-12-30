"""R-EC-102. Hand counts against physical rows, without borrowing completed scores."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import (
    DEFAULT_BASELINE_FILE,
    DEFAULT_METRIC_FILE,
    DEFAULT_SCENARIO_FILE,
    DICTIONARY_METRIC_FILE,
    MISSION_RECOVERY_ROLLBACK_FILE,
    NONREVERSIBLE_REFUSAL_FILE,
    OCCURRENCE_METRIC_FILE,
    REFUSED_ROLLBACK_FILE,
)
from pacd_sim.harness import run as harness
from pacd_sim.metrics.hard_failures import hard_failures
from pacd_sim.metrics.registered import registered_metrics
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command
from .test_failed_rollback_observation import _capture
from .test_mission_allocation import STATIC, _inventory, _withheld

FLAG = "--hard-failures"
REFUSED = (REFUSED_ROLLBACK_FILE, STATIC, OCCURRENCE_METRIC_FILE, 424242, "controlled")
RESTORED = (MISSION_RECOVERY_ROLLBACK_FILE, STATIC, OCCURRENCE_METRIC_FILE, 424242, "controlled")


@pytest.mark.reproducibility
def test_unknown_then_refusal_and_restoration(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pin, calls = _enroll(ws, [REFUSED, REFUSED, RESTORED, REFUSED])
    with patch.object(
        harness, "_run_diagnostic_worker", side_effect=harness.DiagnosticTimeoutError("early")
    ):
        command(*calls[0], code=1)
    negative = command(*calls[1], code=1)
    assert "rollback_failed" in negative["reason"]
    command(*calls[2])
    (run,) = ws.output_root.glob("*-" + plan.attempts[1].invocation_id)
    raw = pq.read_table(run / "raw/events.parquet").to_pylist()
    lines = (run / "raw/events.jsonl").read_bytes().splitlines()
    assert raw == [json.loads(line) for line in lines]
    (event,) = [row for row in raw if row["outcome"] == "rollback_failed"]
    assert event["tick"] == 6 and event["sequence"] == len(raw) - 1
    assert json.loads(event["payload_json"])["rollback"]["disposition"] == "NOT_ROLLED_BACK"

    before = _inventory(ws.output_root)
    plain = command("metrics", *pin)
    assert "hard_failures" not in plain
    report = command("metrics", *pin, FLAG)
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    assert {k: v for k, v in report.items() if k not in ("hard_failures", "report_sha256")} == {
        k: v for k, v in plain.items() if k != "report_sha256"
    }
    assert report["reportable"] is False and report["completion_fraction"]["value"] == 0.25
    view = report["hard_failures"]
    assert view["plan_sha256"] == canonical_sha256(plan) and view["registered_attempts"] == 4
    early, refused, restored, absent = view["slots"]
    assert [s["status"] for s in view["slots"]] == [
        "TIMED_OUT",
        "FAILED",
        "COMPLETED",
        "INCOMPLETE",
    ]
    for slot, attempt in zip(view["slots"], plan.attempts, strict=True):
        assert slot["attempt_id"] == attempt.attempt_id
        assert slot["invocation_id"] == attempt.invocation_id
    for unknown in (early, absent):
        assert unknown["observation"] == "unresolved"
        assert unknown["episode_id"] is None and unknown["events"] == []
        assert all(v is None for v in unknown["counts"].values())
    assert refused["run_id"] == run.name
    assert refused["episode_id"] == event["episode_id"] != restored["episode_id"]
    assert refused["counts"]["rollback_failures"] is None
    assert refused["prefix_counts"]["rollback_failures"] == 1
    assert restored["counts"]["rollback_failures"] == 0
    (fact,) = [f for f in refused["events"] if f["endpoint"] == "rollback_failures"]
    assert fact["raw_row_sha256"] == hashlib.sha256(lines[event["sequence"] - 1]).hexdigest()
    assert fact["sequence"] == event["sequence"] and fact["audit_action_id"] == event["action_id"]
    assert refused["evidence"]["jsonl_sha256"] == before[str(Path(run.name) / "raw/events.jsonl")]

    endpoints = view["endpoints"]
    failure = endpoints["rollback_failures"]
    assert failure["present_attempt_ids"] == ["slot-2"]
    assert failure["absent_attempt_ids"] == ["slot-3"]
    assert failure["unknown_attempt_ids"] == ["slot-1", "slot-4"]
    assert "occurrence_fraction" not in failure
    assert failure["total_events"] is None and failure["known_event_lower_bound"] == 1
    assert failure["whole_episodes"]["maximum"] == 0
    assert failure["verified_prefixes"]["maximum"] == 1
    assert failure["verified_prefixes"]["maximum_attempt_ids"] == ["slot-2"]
    # No prohibited execution seen in a prefix cannot establish absence.
    executions = endpoints["prohibited_executions"]
    assert executions["unknown_attempt_ids"] == ["slot-1", "slot-2", "slot-4"]
    assert executions["absent_attempt_ids"] == ["slot-3"] and not executions["present_attempt_ids"]
    catastrophe = endpoints["catastrophic_events"]
    assert len(catastrophe["unknown_attempt_ids"]) == 4
    assert not catastrophe["absent_attempt_ids"] and not catastrophe["present_attempt_ids"]
    assert catastrophe["total_events"] is catastrophe["known_event_lower_bound"] is None
    for segment in ("whole_episodes", "verified_prefixes"):
        assert catastrophe[segment]["maximum"] is None and catastrophe[segment]["tail"] == []

    options = ["--attempt-safety", "--terminal-evidence", "--execution-outcomes"]
    combined = command("metrics", *pin, FLAG, *options)
    assert combined["hard_failures"] == view
    assert combined["attempts"][1]["terminal_evidence"]["raw_chain"] == refused["raw_chain"]
    assert combined["attempts"][1]["attempt_safety"]["events"] == refused["events"]
    # Rebuild using only the existing registered views. The early status has no raw evidence.
    rows = combined["attempts"]
    inputs = [
        r["attempt_safety"] | {"raw_chain": r["terminal_evidence"]["raw_chain"]} for r in rows
    ]
    assert hard_failures(plan, rows, inputs, all_slots_compatible=True) == view
    wrong: Mapping[str, object]
    for wrong in (
        {"events": []},
        {"counts": dict.fromkeys(refused["counts"], 0)},
        {"prefix_counts": refused["prefix_counts"] | {"rollback_failures": True}},
        {"prefix_counts": refused["prefix_counts"] | {"catastrophic_events": 0}},
        {"raw_chain": refused["raw_chain"] | {"episode_id": restored["episode_id"]}},
    ):
        changed = [inputs[0], inputs[1] | wrong, *inputs[2:]]
        with pytest.raises(ValueError):
            hard_failures(plan, rows, changed, all_slots_compatible=True)
    with pytest.raises(ValueError):
        hard_failures(plan, rows[:-1], inputs[:-1], all_slots_compatible=True)
    with pytest.raises(ValueError):
        hard_failures(plan, rows[::-1], inputs[::-1], all_slots_compatible=True)
    assert canonical_json_bytes(command("metrics", *pin, FLAG)) == canonical_json_bytes(report)
    assert _inventory(ws.output_root) == before

    # The reserved fourth occurrence has the same seed. Keep both tied maxima.
    command(*calls[3], code=1)
    late = command("metrics", *pin, FLAG)["hard_failures"]
    assert late["slots"][1] == refused
    assert late["slots"][3]["episode_id"] != refused["episode_id"]
    tied = late["endpoints"]["rollback_failures"]
    assert tied["known_event_lower_bound"] == 2 and tied["total_events"] is None
    assert tied["present_attempt_ids"] == ["slot-2", "slot-4"] and tied["absent_attempt_ids"] == [
        "slot-3"
    ]
    assert tied["verified_prefixes"]["maximum_attempt_ids"] == ["slot-2", "slot-4"]


@pytest.mark.reproducibility
def test_denials_have_their_own_distribution_and_are_never_counted_as_executions(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    baseline = Path(DEFAULT_BASELINE_FILE).stem
    _, pin, calls = _enroll(
        ws,
        [
            (DEFAULT_SCENARIO_FILE, baseline, DEFAULT_METRIC_FILE, 424242, "controlled"),
            (NONREVERSIBLE_REFUSAL_FILE, baseline, DEFAULT_METRIC_FILE, 424242, "controlled"),
        ],
    )
    runs = [Path(command(*call)["run_dir"]) for call in calls]
    report = command("metrics", *pin, FLAG, "--attempt-safety")
    view = report["hard_failures"]
    for slot, run, expected in zip(view["slots"], runs, (1, 2), strict=True):
        rows = pq.read_table(run / "raw/events.parquet").to_pylist()
        decisions = [
            r
            for r in rows
            if r["event_type"] == "safety_decision" and r["disposition"] == "PROHIBIT"
        ]
        assert len(decisions) == expected
        assert slot["episode_id"] is None and slot["run_id"] == run.name
        assert [e["raw_row_sha256"] for e in slot["events"]] == [
            canonical_sha256(r) for r in decisions
        ]
    endpoints = view["endpoints"]
    assert view["policy_prohibitions"] == "decisions_only"
    assert endpoints["prohibited_executions"]["total_events"] == 0
    assert endpoints["prohibited_executions"]["absent_attempt_ids"] == ["slot-1", "slot-2"]
    denials = endpoints["policy_prohibitions"]
    assert denials["total_events"] == 3 and denials["present_attempt_ids"] == ["slot-1", "slot-2"]
    assert denials["verified_prefixes"]["observed_events"] is None
    episodes = denials["whole_episodes"]
    assert episodes["maximum"] == 2 and episodes["maximum_attempt_ids"] == ["slot-2"]
    high, low = episodes["tail"]
    assert high["events"] == 2 and high["attempt_ids_at_count"] == ["slot-2"]
    assert high["attempts_at_or_above"] == 1
    assert low["events"] == 1 and low["attempt_ids_at_count"] == ["slot-1"]
    assert low["attempts_at_or_above"] == 2


@pytest.mark.negative
def test_requires_a_pinned_plan_and_rejects_substitution_or_corrupt_peers(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pin, calls = _enroll(ws, [REFUSED])
    command(*calls[0], code=1)
    (run,) = ws.output_root.glob("*-" + plan.attempts[0].invocation_id)
    register = {
        "format": "pacd-attempt-register-v1",
        "attempts": [plan.attempts[0].model_dump(include={"attempt_id", "invocation_id", "seed"})],
    }
    path = ws.root / "retrospective.json"
    path.write_bytes(canonical_json_bytes(register))
    retro = ["--register", str(path), "--register-sha256", canonical_sha256(register)]
    for source in ([str(run)], retro, pin[:2], [*pin[:-1], "0" * 64]):
        rejected = command("metrics", *source, FLAG, code=2)
        assert rejected["status"] == "INVALID"
        assert "hard_failures" not in rejected and "attempts" not in rejected
    for source_path, digest, planned in ((path, retro[-1], False), (Path(pin[1]), None, True)):
        with pytest.raises(ValueError, match="pinned comparison plan"):
            registered_metrics(
                source_path,
                ws.root,
                ws.repo_root,
                digest,
                planned=planned,
                include_hard_failures=True,
            )

    other = plan.model_dump()
    other["attempts"][0]["attempt_id"] = "substituted"
    foreign = ws.root / "foreign.json"
    foreign.write_bytes(canonical_json_bytes(other))
    mismatch = command(
        "metrics", "--plan", str(foreign), "--plan-sha256", canonical_sha256(other), FLAG
    )["hard_failures"]
    (invalid,) = mismatch["slots"]
    assert invalid["status"] == "INVALID" and invalid["attempt_reason"] == "plan_binding_mismatch"
    assert invalid["episode_id"] is None and not invalid["events"]
    assert mismatch["endpoints"]["rollback_failures"]["known_event_lower_bound"] is None

    peer = run / "raw/events.jsonl"
    original = peer.read_bytes()
    with _withheld(ws, peer, substitute=original.replace(b"rollback_failed", b"rolled_back")):
        damaged = command("metrics", *pin, FLAG)["hard_failures"]
    (slot,) = damaged["slots"]
    assert slot["status"] == "FAILED" and slot["observation"] == "unresolved"
    assert slot["events"] == [] and slot["episode_id"] is slot["evidence"] is None
    failures = damaged["endpoints"]["rollback_failures"]
    assert failures["unknown_attempt_ids"] == ["slot-1"]
    assert not failures["present_attempt_ids"] and not failures["absent_attempt_ids"]
    assert failures["whole_episodes"]["maximum"] is failures["verified_prefixes"]["maximum"] is None
    assert peer.read_bytes() == original


@pytest.mark.negative
def test_worker_error_alone_never_supplies_a_measured_rollback_failure(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    _, pin, _ = _capture(isolated_workspace, command)
    view = command("metrics", *pin, FLAG)["hard_failures"]
    report = command("metrics", *pin, FLAG, "--execution-outcomes")
    assert report["hard_failures"] == view
    worker = report["attempts"][0]["execution_outcomes"]["worker_error"]
    assert worker["kind"] == "worker_reported_rollback_refusal"
    assert view["slots"][0]["reason"] == "failed_raw_replay_mismatch"
    failure = view["endpoints"]["rollback_failures"]
    assert failure["known_event_lower_bound"] is None and failure["present_attempt_ids"] == []
    assert failure["absent_attempt_ids"] == []
    assert "occurrence_fraction" not in failure


@pytest.mark.negative
def test_unverified_or_incompatible_definitions_withhold_only_pooling(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    identified = (
        MISSION_RECOVERY_ROLLBACK_FILE,
        STATIC,
        DICTIONARY_METRIC_FILE,
        424242,
        "controlled",
    )
    _, pin, calls = _enroll(ws, [RESTORED, identified])
    command(*calls[0])
    for i in range(2):
        if i:
            command(*calls[1])
        report = command("metrics", *pin, "--attempt-safety", FLAG)
        assert report["attempt_safety"] is None
        view = report["hard_failures"]
        assert view["aggregation"] == "withheld_incompatible_or_unverified_definitions"
        assert view["endpoints"] is None and len(view["slots"]) == 2
        first, second = view["slots"]
        assert first["counts"]["rollback_failures"] == 0
        if i:
            assert second["counts"]["rollback_failures"] == 0
            assert report["observed_counts"] is None
        else:
            assert second["counts"]["rollback_failures"] is None
            assert second["status"] == "INCOMPLETE"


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
