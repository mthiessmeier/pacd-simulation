"""Paired POL-006 behavior on the installed diagnostic and metrics paths."""

import json
import subprocess
from pathlib import Path

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import PROFILE_DECAY_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command


@pytest.mark.parametrize(
    "condition,rollback,after,loss",
    [
        ("fixed", False, 4, 1),
        ("disabled", False, 4, 0),
        ("fixed", True, 4, 0),
        ("fixed", False, 8, None),
    ],
)
def test_paired_profile_decay(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    condition: str,
    rollback: bool,
    after: int,
    loss: int | None,
) -> None:
    ws = isolated_workspace
    scenario = ws.config_root / "scenarios" / PROFILE_DECAY_FILE
    if rollback or after != 4:
        original = scenario.read_text(encoding="utf8")
        updated = original.replace("after_tick: 4", f"after_tick: {after}")
        if rollback:
            updated = updated.replace("rollback: false", "rollback: true")
        assert updated != original
        scenario.write_text(updated, encoding="utf8")
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=PACD Test",
                "-c",
                "user.email=pacd-test@example.invalid",
                "commit",
                "-qm",
                "Pin paired observation control",
                "--",
                str(scenario.relative_to(ws.repo_root)),
            ],
            cwd=ws.repo_root,
            check=True,
        )
    run = command(
        "diagnostic",
        "--scenario",
        str(scenario),
        "--baseline",
        str(ws.config_root / f"defenders/sensing_{condition}.yaml"),
        "--seed",
        "424242",
    )["run_dir"]
    original_metrics = command("metrics", run)["metrics"]
    projected = command("metrics", run, "--profile-decay")
    assert canonical_sha256(projected["metrics"]) == projected["metrics_sha256"]
    measure = projected["metrics"]["guarded_review"].pop("profile_decay")
    assert projected["metrics"] == original_metrics
    combined = command(
        "metrics", run, "--profile-decay", "--profile-reliability", "--switching-cost"
    )["metrics"]["guarded_review"]
    assert combined["profile_decay"] == measure
    assert measure["metric_id"] == "POL-006"
    samples = {p["tick"]: p for p in combined["profile_reliability"]["samples"]}
    assert (measure["before"], measure["after"]) == (samples[0], samples[after])
    assert measure["agreement_loss"]["value"] == loss
    assert measure["agreement_loss"]["denominator"] == int(loss is not None)
    assert measure["observed_variation"] is (condition == "fixed")
    transitions = measure["transitions_by_execution"]
    assert [(r["applied_tick"], r["restored_tick"]) for r in transitions] == (
        [(4, 4 if rollback else None)] if condition == "fixed" else []
    )
    assert measure["switch_cost"] == {
        k: combined["switching_cost"][k] for k in ("charges", "mission_cost", "operational_cost")
    }
    assert measure["switch_cost"]["mission_cost"]["value"] == 0
    assert measure["switch_cost"]["operational_cost"]["value"] == (
        0.25 if condition == "fixed" else 0
    )
    path = Path(run) / "canonical_config.json"
    config = json.loads(path.read_bytes())
    config["scenario"]["profile_beliefs"]["decay_pair"]["after_tick"] = 5
    path.write_bytes(canonical_json_bytes(config))
    invalid = command("metrics", run, "--profile-decay", code=1)
    assert invalid["status"] == "INVALID" and "metrics" not in invalid
