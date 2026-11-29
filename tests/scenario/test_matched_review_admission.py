"""The evaluator must reject a valid-shaped but ineligible role before governance."""

import subprocess
from typing import Any

import pytest
from conftest import IsolatedWorkspace, controlled_config_files

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.defenders.observations import BaselineObservation
from pacd_sim.governance.governor import SafetyGovernor
from pacd_sim.harness.matched_review import MatchedReviewTeam
from pacd_sim.harness.run import _run_diagnostic_in_process


@pytest.mark.parametrize("tied", [True, False])
@pytest.mark.parametrize("arm", ["coordinated", "independent"])
def test_wrong_role_or_arbitration_winner_cannot_reach_governor(
    isolated_workspace: IsolatedWorkspace, monkeypatch: pytest.MonkeyPatch, tied: bool, arm: str
) -> None:
    ws = isolated_workspace
    scenario = ws.config_root / "scenarios/diagnostic_guarded_benign.yaml"
    if tied:
        original = scenario.read_text(encoding="utf8")
        assert original.count("\n    tick: 2\n") == 1
        scenario.write_text(original.replace("\n    tick: 2\n", "\n    tick: 1\n"), encoding="utf8")
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=PACD Test",
                "-c",
                "user.email=pacd-test@example.invalid",
                "commit",
                "-qm",
                "Pin tied specialist inputs",
                "--",
                str(scenario.relative_to(ws.repo_root)),
            ],
            cwd=ws.repo_root,
            check=True,
        )
    real_propose = MatchedReviewTeam.propose

    def forged(
        team: MatchedReviewTeam, reading: BaselineObservation, ordinal: int, protocol: str
    ) -> tuple[tuple[DefensiveAction, ...], dict[str, object]]:
        offers, ballot = real_propose(team, reading, ordinal, protocol)
        if ordinal == 3:
            expected, replacement = ("static", "pacd") if tied else ("pacd", "static")
            assert offers[0].id == f"action-{expected}-review-3"
            foreign = offers[0].model_copy(update={"id": f"action-{replacement}-review-3"})
            ballot["forwarded_action_ids"] = [foreign.id]
            if tied and arm == "independent":
                # Even a consistent forged ballot cannot supply a previous distinct tick.
                ballot["role_action_ids"] = {"static": None, "pacd": foreign.id}
                ballot["offered_action_ids"] = [foreign.id]
            return (foreign,), ballot
        return offers, ballot

    evaluated = []
    original_evaluate = SafetyGovernor.evaluate

    def observe(self: SafetyGovernor, action: DefensiveAction, *args: Any, **kwargs: Any) -> Any:
        evaluated.append(action.id)
        return original_evaluate(self, action, *args, **kwargs)

    monkeypatch.setattr(MatchedReviewTeam, "propose", forged)
    monkeypatch.setattr(SafetyGovernor, "evaluate", observe)
    _, policy, seeds, _, metrics = controlled_config_files(ws.config_root)
    with pytest.raises(ValueError, match="eligible role sequence"):
        _run_diagnostic_in_process(
            scenario,
            policy,
            seeds,
            ws.output_root,
            workspace_root=ws.root,
            repo_root=ws.repo_root,
            seed=424242,
            baseline_path=ws.config_root / f"defenders/review_{arm}.yaml",
            metric_path=metrics,
        )
    assert all("review-3" not in a for a in evaluated)
