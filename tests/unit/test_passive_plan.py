"""Prospective enrollment can be repeated without reusing invocation identifiers."""

import runpy

import pytest
from conftest import REPO_ROOT, IsolatedWorkspace


def test_clean_checkout_plan(isolated_workspace: IsolatedWorkspace) -> None:
    passive_plan = runpy.run_path(str(REPO_ROOT / "docs/work_orders/passive_plan.py"))[
        "passive_plan"
    ]
    repo = isolated_workspace.repo_root
    a, b = passive_plan(repo), passive_plan(repo)
    assert a.attempts[-1].expected == a.attempts[1].expected
    assert a.attempts[-1].seed == a.attempts[1].seed == 424242
    assert len({s.invocation_id for plan in (a, b) for s in plan.attempts}) == 2 * len(a.attempts)
    assert all(s.comparison_mode == "controlled" for s in a.attempts)
    (repo / "uncommitted-change.txt").write_text("fixture", encoding="utf-8")
    with pytest.raises(ValueError, match="clean"):
        passive_plan(repo)
