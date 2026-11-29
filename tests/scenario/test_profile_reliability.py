"""Score the same independently scripted estimates under verified sensing controls."""

import json
import subprocess
from pathlib import Path

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import PROFILE_BELIEFS_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command


@pytest.mark.parametrize(
    ("condition", "rollback", "applied"),
    [
        ("fixed", False, True),
        ("disabled", False, False),
        ("fixed", True, False),
    ],
)
def test_agreement_with_end_of_tick_truth(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    condition: str,
    rollback: bool,
    applied: bool,
) -> None:
    ws = isolated_workspace
    scenario = ws.config_root / "scenarios" / PROFILE_BELIEFS_FILE
    if rollback:
        s = scenario.read_text(encoding="utf8")
        assert s.count("rollback: false") == 1
        scenario.write_text(s.replace("rollback: false", "rollback: true"), encoding="utf8")
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=PACD Test",
                "-c",
                "user.email=pacd-test@example.invalid",
                "commit",
                "-qm",
                "Pin same-tick sensing restoration",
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
    earlier = command("metrics", run, "--switching-cost")
    assert "profile_reliability" not in earlier["metrics"]["guarded_review"]
    both = command("metrics", run, "--switching-cost", "--profile-reliability")
    assert both["metrics_sha256"] == canonical_sha256(both["metrics"])
    guarded = both["metrics"]["guarded_review"]
    money = guarded["switching_cost"]["operational_cost"]["value"]
    assert money == (0.25 if condition == "fixed" else 0)
    view = guarded.pop("profile_reliability")
    assert both["metrics"] == earlier["metrics"]
    assert (
        view
        == command("metrics", run, "--profile-reliability")["metrics"]["guarded_review"][
            "profile_reliability"
        ]
    )
    assert view["metric_id"] == "POL-005" and view["sample_count"] == 6
    assert view["missing_pair_count"] == 1 and view["stale_estimate_count"] == 2
    assert [row["tick"] for row in view["samples"]] == [0, 3, 4, 5, 6, 8]
    assert [row["age_ticks"] for row in view["samples"]] == [0, 0, 4, 0, 2, None]
    assert [row["actual_profile"] for row in view["samples"]] == ["default"] * 2 + [
        "alternate" if applied else "default"
    ] * 4
    assert [row["correct"] for row in view["samples"]] == [
        True,
        False,
        not applied,
        applied,
        applied,
        None,
    ]
    assert view["agreement"] == dict(
        numerator=3 if applied else 2,
        denominator=5,
        unit="fraction_of_comparable_probes",
        value=0.6 if applied else 0.4,
    )


def test_edited_retained_estimate_withholds_measurement(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    result = command(
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / PROFILE_BELIEFS_FILE),
        "--baseline",
        str(ws.config_root / "defenders/sensing_fixed.yaml"),
        "--seed",
        "424242",
    )
    path = Path(result["run_dir"]) / "canonical_config.json"
    config = json.loads(path.read_bytes())
    config["scenario"]["profile_beliefs"]["probes"][0]["estimate"]["profile"] = "alternate"
    path.write_bytes(canonical_json_bytes(config))
    rejected = command("metrics", result["run_dir"], "--profile-reliability", code=1)
    assert rejected["status"] == "INVALID" and "metrics" not in rejected
