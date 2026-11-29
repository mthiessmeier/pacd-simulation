"""Fail closed on false arbitration history and unbound matched condition names."""

import json
from pathlib import Path

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.defenders.observations import BaselineObservation
from pacd_sim.harness.matched_review import MatchedReviewTeam
from pacd_sim.harness.run import ConfigurationError, _load_condition_inputs
from pacd_sim.reproducibility.receipts import verify_execution_receipt

from .test_approval_burden import Command


def test_false_arbitration_record_with_real_receipt(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    original = MatchedReviewTeam.propose

    def corrupt(
        team: MatchedReviewTeam, reading: BaselineObservation, ordinal: int, protocol: str
    ) -> tuple[tuple[DefensiveAction, ...], dict[str, object]]:
        offers, ballot = original(team, reading, ordinal, protocol)
        if ordinal == 3:
            ballot["arbitration_suppressed_ids"] = []
        return offers, ballot

    with monkeypatch.context() as injected:
        injected.setattr(MatchedReviewTeam, "propose", corrupt)
        run = command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios/diagnostic_guarded_benign.yaml"),
            "--baseline",
            str(ws.config_root / "defenders/review_coordinated.yaml"),
        )["run_dir"]
    directory = Path(run)
    assert verify_execution_receipt(
        workspace_root=ws.root,
        run_dir=directory,
        manifest=json.loads((directory / "manifest.json").read_bytes()),
    ).identity_assured
    invalid = command("metrics", run, code=1)
    assert invalid["status"] == "INVALID" and "metrics" not in invalid


@pytest.mark.parametrize("case", ["unsupported", "alias", "swapped"])
def test_source_binding(isolated_workspace: IsolatedWorkspace, case: str) -> None:
    ws = isolated_workspace
    scenario = ws.config_root / "scenarios/diagnostic_guarded_benign.yaml"
    policy = ws.config_root / "policies/diagnostic_safety.yaml"
    baseline = ws.config_root / "defenders/review_coordinated.yaml"
    if case == "unsupported":
        scenario = ws.config_root / "scenarios/diagnostic_identity_smoke.yaml"
    elif case == "alias":
        alias = ws.config_root / "defenders/matched_alias.yaml"
        alias.write_bytes(baseline.read_bytes())
        baseline = alias
    else:
        baseline.write_bytes((ws.config_root / "defenders/review_independent.yaml").read_bytes())
    with pytest.raises(ConfigurationError, match="Matched review"):
        _load_condition_inputs(ws.repo_root, scenario, policy, baseline)
