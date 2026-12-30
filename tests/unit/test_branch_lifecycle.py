"""A cleanup proposal cannot establish authority or infer integration from a label."""

import importlib
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import REPO_ROOT


@pytest.fixture
def lifecycle(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    return importlib.import_module("branch_lifecycle")


def case() -> dict[str, Any]:
    return dict(
        name="codex/example",
        remote=True,
        integrated=True,
        protected=False,
        occupied=False,
        prs=[dict(number=5, state="closed")],
        note={},
        recovery=True,
    )


def test_same_commit_does_not_prove_branch_ownership(lifecycle: ModuleType) -> None:
    tip = "a" * 40
    name = "codex/example"
    upstream = dict(
        number=5, state="closed", sha=tip, head=name, repository=lifecycle.REPOSITORY, base="main"
    )
    fork = dict(upstream, number=7, repository="fixture/other", head="codex/alias")
    dependent = dict(upstream, number=9, state="open", head="codex/child", base=name, sha="b" * 40)
    remote = {"refs/heads/" + k: tip for k in (name, "codex/alias")}
    remote["refs/heads/codex/child"] = dependent["sha"]
    pulls = [upstream, fork, dependent]
    remote.update({f"refs/pull/{p['number']}/head": p["sha"] for p in pulls})
    refs, active = lifecycle.pull_bindings(remote, pulls)
    assert refs[name, tip] == [upstream]
    assert refs["codex/alias", tip] == []
    assert refs[name, "c" * 40] == []
    assert active[name] == [9] and active["codex/child"] == [9]
    assert (
        lifecycle.classify(**(case() | {"name": "codex/alias", "prs": refs["codex/alias", tip]}))[1]
        == lifecycle.HOLD
    )
    assert (
        lifecycle.classify(**(case() | {"prs": refs[name, tip], "occupied": bool(active[name])}))[1]
        == lifecycle.HOLD
    )
    with pytest.raises(ValueError, match="stale open"):
        lifecycle.pull_bindings(remote | {"refs/heads/codex/child": tip}, pulls)
    for invalid in (
        pulls[:-1],
        pulls + [upstream],
        [dict(upstream, sha="d" * 40), fork, dependent],
        [dict(upstream, base=""), fork, dependent],
        [dict(upstream, repository=None), fork, dependent],
    ):
        with pytest.raises(ValueError):
            lifecycle.pull_bindings(remote, invalid)


def test_exact_ancestry_is_a_proposal_only(lifecycle: ModuleType) -> None:
    label, action = lifecycle.classify(**case())
    assert (
        label == "Fully integrated into main" and action == "Include in consolidated owner decision"
    )


@pytest.mark.parametrize(
    ("scope", "dependency"),
    [
        ("origin", "codex/source"),
        ("local", 49),
        ("origin", "refs/heads/codex/source"),
        ("local", "refs/remotes/origin/codex/source"),
        ("local", "refs/heads/origin/heads/codex/source"),
    ],
)
def test_assessed_dependency_holds_its_prerequisite_without_an_open_pr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lifecycle: ModuleType,
    scope: str,
    dependency: str | int,
) -> None:
    main, tip, child = ("a" * 40, "b" * 40, "c" * 40)
    # Same commit, two separate closed PRs. Only one branch has a live dependent.
    heads = {"main": main, "codex/source": tip, "codex/other": tip}
    if scope == "origin":
        heads["codex/child"] = child
    local = {"refs/heads/codex/child": child} if scope == "local" else {}
    remote = {"refs/heads/" + name: head for name, head in heads.items()}
    refs = {"refs/heads/origin/heads/" + name: head for name, head in heads.items()}
    pulls = []
    for n, name in enumerate(("codex/source", "codex/other"), 49):
        remote[f"refs/pull/{n}/head"] = tip
        pulls.append(
            dict(
                number=n,
                state="closed",
                head=name,
                base="main",
                sha=tip,
                repository=lifecycle.REPOSITORY,
            )
        )
    key = f"refs/heads/{scope}/heads/codex/child"
    refs[key] = child
    inv = dict(
        start="2030-01-01T00:00:00Z",
        checkpoints=[],
        refs=refs,
        local=local,
        remote=remote,
        worktrees=[],
    )
    assessment = {
        "head": child,
        "class": lifecycle.DEPENDENT,
        "dependencies": [dependency],
        "residual": "Awaiting reconciliation",
        "hold": True,
    }
    data = dict(
        main=main,
        pulls=pulls,
        protection=[dict(name=k, head=v, protected=False) for k, v in heads.items()],
        assessments={key: assessment},
    )
    source = tmp_path / "observations.json"
    source.write_text(json.dumps(data), encoding="utf8")

    def read(repo: Path, operation: str, *args: str) -> str:
        if operation == "rev-list":
            return f"{main}\n{tip}"
        if operation == "log":
            return "\n".join(h + " " + "d" * 40 for h in (main, tip, child))
        assert operation == "cherry" and args == (main, child)
        return "+ " + child

    monkeypatch.setattr(lifecycle, "archive", lambda *args: (inv, "e" * 64))
    monkeypatch.setattr(lifecycle, "git", read)
    report = lifecycle.report(tmp_path, "f" * 64, tmp_path, source, lifecycle.sha(source))
    assert not report["authority"]
    assert [r["branch"] for r in report["cleanup"]] == ["codex/other"]
    (base,) = [r for r in report["branches"] if r["branch"] == "codex/source"]
    assert base["recommendation"] == lifecycle.HOLD and base["main_ancestor"]
    assert base["required_by"] == [key] and not base["open_dependencies"]


@pytest.mark.negative
@pytest.mark.parametrize("dependencies", [[], None, "codex/work", [True], [2], ["missing"]])
def test_unresolved_assessment_cannot_produce_cleanup(
    lifecycle: ModuleType, dependencies: object
) -> None:
    inv = dict(remote={"refs/heads/codex/work": "a" * 40}, local={})
    pulls = [
        dict(number=1, head="codex/work", repository=lifecycle.REPOSITORY),
        dict(number=2, head="codex/work", repository="example/fork"),
    ]
    notes = {"child": {"class": lifecycle.DEPENDENT, "dependencies": dependencies}}
    with pytest.raises(ValueError, match="assessment dependenc"):
        lifecycle.dependency_holds(inv, notes, pulls)


def test_ambiguous_short_and_full_dependency_names_fail_closed(lifecycle: ModuleType) -> None:
    name = "refs/heads/codex/work"
    remote = {name: "a" * 40, "refs/heads/" + name: "b" * 40}
    notes = {"child": {"class": lifecycle.ACTIVE, "dependencies": [name]}}
    with pytest.raises(ValueError, match="ambiguous assessment dependency"):
        lifecycle.dependency_holds(dict(local={}, remote=remote), notes, [])


@pytest.mark.negative
@pytest.mark.parametrize(
    "change",
    [
        {"name": "main"},
        {"name": "unrecognized/branch"},
        {"occupied": True},
        {"recovery": False},
        {"prs": []},
        {"prs": [{"state": "open"}]},
        {"prs": [{"state": "closed"}, {"state": "open"}]},
        {"protected": True},
        {"protected": None},
        {"integrated": False},
        {"remote": False},
        {"note": {"dependencies": [12]}},
        {"note": {"hold": True}},
        {"note": {"residual": "Unresolved attribution"}},
        {"note": {"hold": False, "residual": "Unique remaining work"}},
        {"note": {"class": "Active governance"}},
    ],
)
def test_ineligible_or_ambiguous_branches_stay(
    lifecycle: ModuleType, change: dict[str, Any]
) -> None:
    assert lifecycle.classify(**(case() | change))[1] == lifecycle.HOLD


@pytest.mark.negative
def test_supersession_does_not_authorize_deletion(lifecycle: ModuleType) -> None:
    for label in lifecycle.LABELS:
        assert lifecycle.classify(**(case() | dict(integrated=False, note={"class": label}))) == (
            label,
            lifecycle.HOLD,
        )
    with pytest.raises(ValueError):
        lifecycle.classify(**(case() | dict(note={"class": lifecycle.INTEGRATED})))
    with pytest.raises(ValueError):
        lifecycle.unique([("head", "one"), ("head", "two")])


def test_registry_reconciliation_preserves_the_witnessed_prefix(
    tmp_path: Path, lifecycle: ModuleType
) -> None:
    entry = dict(
        id="trial-1",
        branch="codex/work",
        head="a" * 40,
        base="b" * 40,
        stage="checkpoint",
        utc="2026-12-22T01:00:00Z",
    )
    folder = tmp_path / "trial-1" / "00000001"
    folder.mkdir(parents=True)
    path = folder / "record.json"
    path.write_text(json.dumps(dict(entry=entry, sequence=1, sha256="c" * 64)), encoding="utf8")
    receipt = dict(entry, sequence=1, sha256="c" * 64, record_digest=lifecycle.sha(path))
    inv = dict(checkpoints=[receipt], refs={"refs/heads/recorded/" + entry["head"]: entry["head"]})
    assert lifecycle.campaigns(tmp_path, inv)[entry["head"]] == ["trial-1"]
    assert lifecycle.campaigns(tmp_path, inv)[entry["branch"]] == ["trial-1"]
    (folder.parent / "00000002").mkdir()
    assert lifecycle.campaigns(tmp_path, inv)[entry["head"]] == ["trial-1"]
    for key, value in (
        ("head", "c" * 40),
        ("branch", "main"),
        ("record_digest", "a" * 64),
        ("sequence", 2),
    ):
        with pytest.raises(ValueError):
            lifecycle.campaigns(tmp_path, inv | dict(checkpoints=[receipt | {key: value}]))
    path.write_bytes(b"{}")
    with pytest.raises(ValueError):
        lifecycle.campaigns(tmp_path, inv)


def test_rejects_unmatched_inventory_or_changed_protection_observation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lifecycle: ModuleType
) -> None:
    main = "a" * 40
    partial = dict(remote={"refs/heads/main": main}, refs={}, checkpoints=[])
    monkeypatch.setattr(lifecycle, "archive", lambda *args: (partial, "a" * 64))
    source = tmp_path / "input.json"
    source.write_text(json.dumps(dict(main=main, protection=[])), encoding="utf8")
    with pytest.raises(ValueError, match="branch inventory"):
        lifecycle.report(tmp_path, "a" * 64, tmp_path, source, lifecycle.sha(source))
    with pytest.raises(ValueError, match="observation drift"):
        lifecycle.report(tmp_path, "a" * 64, tmp_path, source, "b" * 64)
