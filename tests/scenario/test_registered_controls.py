"""Exercise plan-wide control-case accounting through the diagnostic CLI."""

from pathlib import Path

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_comparison_plan import example


@pytest.mark.reproducibility
def test_missing_failed_and_misbound_attempts_keep_declared_benign_cases(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan = ComparisonPlan.model_validate(example(ws))
    path = ws.root / "benign-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    command("metrics", "--plan", str(path), "--negative-controls", code=2)
    command("metrics", "--register", str(path), "--negative-controls", code=2)
    command("metrics", *args[:-1], "0" * 64, "--negative-controls", code=2)
    before = command("metrics", *args, "--negative-controls")
    counts = before["negative_controls"]
    assert counts["total_declared_cases"] == counts["unassessed_known_cases"] == len(plan.attempts)
    assert counts["verified_attempts"] == counts["classified_cases"] == 0
    assert counts["satisfied_cases"] is counts["violated_cases"] is None
    assert all(s["negative_controls"]["source"] == "pinned_script" for s in before["attempts"])
    result = command("diagnostic", *args, "--invocation-id", plan.attempts[0].invocation_id)
    for index, error in (
        (1, RuntimeError("controlled interruption")),
        (2, harness.DiagnosticTimeoutError("controlled deadline")),
    ):
        owned = harness._create_invocation_ownership(
            ws.output_root,
            ws.root,
            424242,
            invocation_id=plan.attempts[index].invocation_id,
            plan=plan,
        )
        harness._retain_interrupted_evidence(ws.root, owned, error)
    command("diagnostic", "--invocation-id", plan.attempts[-1].invocation_id)
    plain = command("metrics", *args)
    assert "negative_controls" not in plain and all(
        "negative_controls" not in s for s in plain["attempts"]
    )
    report = command("metrics", *args, "--negative-controls")
    assert report == command("metrics", *args, "--negative-controls")
    assert report["status_counts"] == dict(
        COMPLETED=1, INVALID=1, FAILED=1, TIMED_OUT=1, INCOMPLETE=1
    )
    assert report["negative_controls"] == {
        "format": "pacd-registered-benign-controls-v1",
        "registered_attempts": 5,
        "verified_attempts": 1,
        "unbound_script_attempts": 0,
        "known_declared_cases": 5,
        "total_declared_cases": 5,
        "classified_cases": 1,
        "satisfied_cases": 1,
        "violated_cases": 0,
        "unassessed_known_cases": 4,
    }
    single = command("metrics", result["run_dir"], "--negative-controls")["metrics"][
        "negative_controls"
    ]
    bound, *unmeasured = report["attempts"]
    observed = bound["negative_controls"]
    assert observed["source"] == "verified_episode" and observed[
        "episode_controls_sha256"
    ] == canonical_sha256(single)
    assert observed["cases"][0]["case_sha256"] == canonical_sha256(single["cases"][0])
    for row in unmeasured:
        view = row["negative_controls"]
        assert view["source"] == "pinned_script" and view["episode_controls_sha256"] is None
        (case,) = view["cases"]
        assert case["event_id"] == single["cases"][0]["event_id"] and case["case_sha256"] is None
        assert case["status"] == "unassessed" and case["reason"] == row["reason"]
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )


@pytest.mark.reproducibility
def test_unavailable_script_is_unknown_and_known_empty_is_zero(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    changes = [
        {"code_commit": "0" * 40},
        {"events_sha256": "0" * 64},
        {"scenario": "unknown_control_script"},
    ]
    for i, change in enumerate(changes):
        doc["attempts"][i]["expected"].update(change)
        doc["attempts"][i]["cell_id"] = f"other-{i}"
    zero = doc["attempts"][-1]
    zero["cell_id"] = "empty"
    scenario = harness.load_yaml_config(
        ws.config_root / "scenarios/diagnostic_guarded_adverse.yaml"
    )
    zero["expected"].update(
        scenario=scenario["name"], events_sha256=canonical_sha256(scenario["events"])
    )
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "different-scripts.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = [
        "metrics",
        "--plan",
        str(path),
        "--plan-sha256",
        canonical_sha256(plan),
        "--negative-controls",
    ]
    report = command(*args)
    counts = report["negative_controls"]
    assert counts["registered_attempts"] == 5 and counts["unbound_script_attempts"] == 3
    assert counts["total_declared_cases"] is counts["satisfied_cases"] is None
    assert counts["known_declared_cases"] == counts["unassessed_known_cases"] == 1
    assert all(r["negative_controls"]["cases"] is None for r in report["attempts"][:3])
    assert report["attempts"][-1]["negative_controls"]["cases"] == []
    first = Path(ws.repo_root / "configs/scenarios/diagnostic_identity_smoke.yaml")
    first.write_bytes(first.read_bytes() + b"\n# dirty fixture\n")
    dirty = command(*args)
    assert dirty["negative_controls"]["unbound_script_attempts"] == 5
    assert dirty["negative_controls"]["total_declared_cases"] is None
