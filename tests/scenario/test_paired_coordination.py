"""Verify the pinned two-arm comparison through launch, receipt and retained-failure paths."""

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import MATCHED_REVIEW_FILES, MATCHED_REVIEW_NAMES
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command


def paired_plan(ws: IsolatedWorkspace) -> dict[str, Any]:
    scenario = "diagnostic_guarded_benign"
    script = harness.load_yaml_config(ws.config_root / f"scenarios/{scenario}.yaml")
    hashes = [
        harness.validate_diagnostic_configuration_files(
            ws.repo_root, scenario_file=scenario + ".yaml", defender_file=file
        )
        for file in MATCHED_REVIEW_FILES
    ]
    head = git_commit(ws.repo_root)
    attempts = []
    for pair in range(3):
        for i, condition in enumerate(MATCHED_REVIEW_NAMES):
            index = pair * 2 + i + 1
            attempts.append(
                dict(
                    attempt_id=f"a{index}",
                    invocation_id=f"{index:032x}",
                    seed=424242,
                    cell_id=f"role-{i}",
                    comparison_mode="controlled",
                    expected=dict(
                        scenario=scenario,
                        condition=condition,
                        code_commit=head,
                        config_sha256=hashes[i]["config_hash"],
                        events_sha256=canonical_sha256(script["events"]),
                        seed_registry_sha256=hashes[i]["seed_registry_hash"],
                    ),
                    coordination_pair=dict(
                        pair_id=f"p{pair}", coordinated_config_sha256=hashes[0]["config_hash"]
                    ),
                )
            )
    return dict(
        format="pacd-development-comparison-plan-v2",
        evidence_label="NON_REPORTABLE_DIAGNOSTIC",
        attempts=attempts,
    )


def launch(
    ws: IsolatedWorkspace,
    command: Command,
    path: Path,
    pin: str,
    row: dict[str, Any],
    code: int = 0,
) -> dict[str, Any]:
    name = row["expected"]["condition"].removesuffix("_v1")
    return command(
        "diagnostic",
        "--plan",
        str(path),
        "--plan-sha256",
        pin,
        "--invocation-id",
        row["invocation_id"],
        "--scenario",
        str(ws.config_root / "scenarios/diagnostic_guarded_benign.yaml"),
        "--baseline",
        str(ws.config_root / f"defenders/{name}.yaml"),
        "--seed",
        "424242",
        code=code,
    )


def test_verified_pairs_mixed_outcomes(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws)
    plan = ComparisonPlan.model_validate(doc)
    pin = canonical_sha256(plan)
    assert pin == canonical_sha256(doc)
    path = ws.root / "pairs.json"
    path.write_bytes(canonical_json_bytes(plan))
    read = ["metrics", "--plan", str(path), "--plan-sha256", pin]
    command("metrics", "--plan", str(path), code=2)
    command(*read[:-1], "0" * 64, code=2)
    before = command(*read)["paired_coordination"]
    assert (
        before["matched_fraction"]["denominator"] == 3
        and before["matched_fraction"]["numerator"] == 0
    )
    assert all(r["status"] == "partner_not_completed" for r in before["pairs"])
    # Reverse the launch order. Pair membership comes only from the pinned document.
    right, left = [launch(ws, command, path, pin, doc["attempts"][i]) for i in (1, 0)]
    for i, error in (
        (2, RuntimeError("synthetic failure")),
        (3, harness.DiagnosticTimeoutError("synthetic timeout")),
    ):
        a = plan.attempts[i]
        owned = harness._create_invocation_ownership(
            ws.output_root, ws.root, a.seed, invocation_id=a.invocation_id, plan=plan
        )
        harness._retain_interrupted_evidence(ws.root, owned, error)
    invalid = launch(ws, command, path, pin, doc["attempts"][4])
    status = Path(invalid["run_dir"]) / "status.json"
    obj = json.loads(status.read_bytes())
    obj["seed"] = 123
    status.write_bytes(canonical_json_bytes(obj))

    report = command(*read)
    assert report == command(*read)
    assert report["format"] == "pacd-development-comparison-metrics-v2"
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    assert [r["status"] for r in report["attempts"]] == [
        "COMPLETED",
        "COMPLETED",
        "FAILED",
        "TIMED_OUT",
        "INVALID",
        "INCOMPLETE",
    ]
    paired = report["paired_coordination"]
    assert paired["matched_fraction"]["value"] == 1 / 3
    first = paired["pairs"][0]
    assert (
        first["coordinated"]["run_id"] == left["run_id"]
        and first["independent"]["run_id"] == right["run_id"]
    )
    assert (
        first["coordinated"]["decision_inputs_sha256"]
        == first["independent"]["decision_inputs_sha256"]
    )
    assert first["independent_minus_coordinated"] == {
        "forwarded_referrals": 1,
        "unavailable_mission_ticks": 0,
    }
    for key, value in first["independent_minus_coordinated"].items():
        mean = paired["mean_independent_minus_coordinated"][key]
        assert mean["numerator"] == value and mean["denominator"] == 1
    assert all(
        r["independent_minus_coordinated"]
        == {"forwarded_referrals": None, "unavailable_mission_ticks": None}
        for r in paired["pairs"][1:]
    )
    register = {
        "format": "pacd-attempt-register-v1",
        "attempts": [
            {k: r[k] for k in ("attempt_id", "invocation_id", "seed")} for r in doc["attempts"]
        ],
    }
    reg = ws.root / "register.json"
    reg.write_bytes(canonical_json_bytes(register))
    ordinary = command(
        "metrics", "--register", str(reg), "--register-sha256", canonical_sha256(register)
    )
    assert (
        "paired_coordination" not in ordinary
        and ordinary["status_counts"] == report["status_counts"]
    )
    flag = "--coordination-seed-sensitivity"
    sensitivity = command(*read, flag)
    (group,) = sensitivity["paired_coordination"].pop("seed_sensitivity")["groups"]
    assert sensitivity.pop("report_sha256") != report["report_sha256"]
    assert sensitivity == {key: value for key, value in report.items() if key != "report_sha256"}
    (seed,) = group["seeds"]
    assert seed["matched_pair_count"] == 1 and len(seed["pair_ids"]) == 3
    assert seed["endpoints"]["forwarded_referrals"]["difference"] == 1
    assert group["endpoints"]["unavailable_mission_ticks"]["all_seeds"]["sum_difference"] == 0
    command("metrics", left["run_dir"], flag, code=2)
    command("metrics", "--register", str(reg), flag, code=2)
    command(*read[:-2], flag, code=2)
    command(*read[:-1], "0" * 64, flag, code=2)
    legacy = {
        **doc,
        "format": "pacd-development-comparison-plan-v1",
        "attempts": [
            {k: v for k, v in row.items() if k != "coordination_pair"} for row in doc["attempts"]
        ],
    }
    legacy_path = ws.root / "legacy-plan.json"
    legacy_path.write_bytes(canonical_json_bytes(legacy))
    command(
        "metrics",
        "--plan",
        str(legacy_path),
        "--plan-sha256",
        canonical_sha256(legacy),
        flag,
        code=2,
    )
    direct = command("metrics", left["run_dir"])
    assert "paired_coordination" not in direct
    assert (
        report["attempts"][0]["metrics"] == ordinary["attempts"][0]["metrics"] == direct["metrics"]
    )


def test_normalized_configuration_checked_before_allocation_and_at_replay(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws)
    for row in doc["attempts"]:
        row["coordination_pair"]["coordinated_config_sha256"] = "7" * 64
        if row["expected"]["condition"] == MATCHED_REVIEW_NAMES[0]:
            row["expected"]["config_sha256"] = "7" * 64
    path = ws.root / "mismatch.json"
    path.write_bytes(canonical_json_bytes(doc))
    pin = canonical_sha256(doc)
    row = doc["attempts"][1]
    launch(ws, command, path, pin, row, code=2)
    assert not (ws.root / "var/invocations" / row["invocation_id"]).exists()
    with monkeypatch.context() as bypass:
        bypass.setattr(harness, "_check_planned_inputs", lambda *_: None)
        run = launch(ws, command, path, pin, row)
    assert command("metrics", run["run_dir"])["status"] == "VERIFIED"
    report = command("metrics", "--plan", str(path), "--plan-sha256", pin)
    broken = report["attempts"][1]
    assert (
        broken["status"] == "INVALID"
        and broken["retained_status"] == "COMPLETED"
        and broken["metrics"] is None
    )
    assert broken["reason"] == "coordination_inputs_mismatch"
    assert (
        report["paired_coordination"]["pairs"][0]["independent_minus_coordinated"][
            "forwarded_referrals"
        ]
        is None
    )
