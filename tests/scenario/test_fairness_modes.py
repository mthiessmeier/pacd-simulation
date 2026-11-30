"""The registered plan binds mode identity and releases only comparable observations."""

from copy import deepcopy

from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_comparison_plan import example
from .test_paired_coordination import launch, paired_plan


def test_modes_survive_missing_slots_and_withhold_observations_after_plan_substitution(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    for row in doc["attempts"][1:3]:
        row.update(comparison_mode="system_level", cell_id="authentic")
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "mode-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    pin = canonical_sha256(plan)
    args = ["--plan", str(path), "--plan-sha256", pin]
    command("metrics", "--register", str(path), "--fairness-modes", code=2)
    command("metrics", "--plan", str(path), "--fairness-modes", code=2)
    before = command("metrics", *args, "--fairness-modes")["fairness_modes"]
    assert [s["registered_attempts"] for s in before["modes"]] == [3, 2]
    assert all(
        s["observed_counts"] is None and s["verified_attempts"] == 0 for s in before["modes"]
    )
    for a in plan.attempts[:2]:
        command("diagnostic", *args, "--invocation-id", a.invocation_id)
    ordinary = command("metrics", *args)
    full = command("metrics", *args, "--fairness-modes")
    assert full == command("metrics", *args, "--fairness-modes")
    assert "fairness_modes" not in ordinary and all(
        "fairness_mode" not in row for row in ordinary["attempts"]
    )
    assert full["observed_counts"] == ordinary["observed_counts"]
    report = full["fairness_modes"]
    controlled, system = report["modes"]
    assert (controlled["verified_attempts"], system["verified_attempts"]) == (1, 1)
    assert (controlled["withheld_attempts"], system["withheld_attempts"]) == (2, 1)
    assert report["eligible_controlled_pairs"] == 0 and report["controlled_pairs"] == []
    assert report["system_level_asymmetry_record"] == "not_collected_in_this_plan_format"
    for group, row in zip((controlled, system), full["attempts"], strict=False):
        mode = row["fairness_mode"]
        assert mode["verified_invocation_id"] == row["invocation_id"] and mode["plan_sha256"] == pin
        assert mode["verified_id"] == mode["declared_id"] == group["id"]
        assert group["observed_counts"] == row["metrics"]["counts"]
    assert all(row["fairness_mode"]["verified_id"] is None for row in full["attempts"][2:])
    changed = deepcopy(doc)
    for row in changed["attempts"]:
        row.update(comparison_mode="system_level", cell_id="substituted")
    other = ComparisonPlan.model_validate(changed)
    path.write_bytes(canonical_json_bytes(other))
    command("metrics", *args, "--fairness-modes", code=2)
    alias = command("metrics", *args[:-1], canonical_sha256(other), "--fairness-modes")
    assert alias["status_counts"]["INVALID"] == 2 and alias["observed_counts"] is None
    assert all(row["fairness_mode"]["verified_id"] is None for row in alias["attempts"])
    assert all(row["metrics"] is None for row in alias["attempts"])
    assert all(row["reason"] == "plan_binding_mismatch" for row in alias["attempts"][:2])


def test_mode_comparisons_use_matched_pair_eligibility(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws)
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "matched-modes.json"
    path.write_bytes(canonical_json_bytes(plan))
    pin = canonical_sha256(plan)
    for arm in doc["attempts"][:3]:
        launch(ws, command, path, pin, arm)
    report = command("metrics", "--plan", str(path), "--plan-sha256", pin, "--fairness-modes")
    modes = report["fairness_modes"]
    expected = [
        {k: p[k] for k in ("pair_id", "status")} for p in report["paired_coordination"]["pairs"]
    ]
    assert modes["controlled_pairs"] == expected and modes["eligible_controlled_pairs"] == 1
    assert [p["status"] for p in expected] == [
        "matched",
        "partner_not_completed",
        "partner_not_completed",
    ]
    assert (
        modes["modes"][0]["registered_attempts"] == 6
        and modes["modes"][0]["verified_attempts"] == 3
    )
    assert (
        modes["modes"][1]["registered_attempts"] == 0
        and modes["modes"][1]["observed_counts"] is None
    )
