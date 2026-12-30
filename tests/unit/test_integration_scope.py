"""Check every object version, including changes hidden from the final diff."""

import hashlib
import importlib
import shutil
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import REPO_ROOT


@pytest.fixture
def scope(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    return importlib.import_module("integration.scope")


@pytest.mark.negative
@pytest.mark.parametrize(
    "path",
    [
        "AGENTS.md",
        "docs/AUTONOMOUS_PHASES.md",
        "uv.lock",
        "pyproject.toml",
        "configs/metrics/diagnostic.yaml",
        "src/pacd_sim/metrics/calibration.py",
        "src/pacd_sim/governance/governor.py",
        "src/pacd_sim/execution/broker.py",
        "tests/conftest.py",
        "tests/unit/test_../x.py",
        "TESTS/unit/test_x.py",
        "tests/unit/test_x.py. ",
        "tests/unit/test_x.py:alt",
        "tests/unit/test_x.py\n",
        "tests/unit/test_х.py",
        "tests/unit/test_x.py/.github/workflows/a.yml",
        "src/pacd_sim/analysis/__init__.py",
        "tools/integration/policy-v1.json",
        "status/DECISIONS.md",
        "status/REMAINING_SCOPE_RECONCILIATION.csv",
        "docs/examples/AGENTS.md",
        "docs/examples/con.md",
        "docs/examples/prn.md",
        "docs/examples/aux.md",
        "docs/examples/nul.md",
        "docs/examples/com1.md",
        "docs/examples/lpt9.md",
        "tests/unit/test_x.py.exe",
        ".github/workflows/pacd-validation.yml",
        ".gitattributes",
        ".gitmodules",
    ],
)
def test_reserved_and_ambiguous_routes(scope: ModuleType, path: str) -> None:
    with pytest.raises(ValueError):
        scope.route(path)


def test_inspect_real_git(
    scope: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Only a private, synthetic bare store. No working tree, hooks, or remote.
    binary = shutil.which("git")
    assert binary
    store = tmp_path / "isolated.git"

    def git(*args: str, data: bytes = b"") -> str:
        return (
            subprocess.run(
                [
                    binary,
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=fixture@example.invalid",
                    *args,
                ],
                check=True,
                input=data,
                cwd=tmp_path,
                capture_output=True,
            )
            .stdout.decode()
            .strip()
        )

    git("init", "-q", "--bare", "--object-format=sha1", str(store))

    def write(*args: str, data: bytes = b"") -> str:
        return git("--git-dir", str(store), *args, data=data)

    trees: dict[tuple[tuple[str, tuple[str, bytes]], ...], str] = {}

    def tree(objects: dict[str, tuple[str, bytes]]) -> str:
        key = tuple(sorted(objects.items()))
        if key in trees:
            return trees[key]
        lines = []
        for name in sorted({p.split("/")[0] for p in objects}):
            if name in objects:
                mode, raw = objects[name]
                blob = write("hash-object", "-w", "--stdin", data=raw)
                lines.append(f"{mode} blob {blob}\t{name}\n")
            else:
                child = tree(
                    {p.split("/", 1)[1]: v for p, v in objects.items() if p.startswith(name + "/")}
                )
                lines.append(f"040000 tree {child}\t{name}\n")
        trees[key] = write("mktree", data="".join(lines).encode())
        return trees[key]

    workflow = scope.POLICY["workflow"]
    wf = (REPO_ROOT / workflow).read_bytes().replace(b"\r\n", b"\n")
    original = {
        workflow: ("100644", wf),
        "src/pacd_sim/demo.py": ("100644", b"def action():\n    return 1\n"),
        **{
            p: ("100644", (REPO_ROOT / p).read_bytes())
            for p in (
                ".python-version",
                "pyproject.toml",
                "uv.lock",
                "status/REMAINING_SCOPE_RECONCILIATION.csv",
                "status/DECISIONS.md",
            )
        },
        **{
            f"tests/{family}/test_example.py": ("100644", b"def test_one(): pass\n")
            for family in scope.POLICY["families"]
        },
    }
    path = "tests/unit/test_public_trace.py"
    added = original | {path: ("100644", b"def test_a(): assert True\n")}
    second = original | {path: ("100644", b"def test_b(): assert True\n")}

    def commit(content: dict[str, tuple[str, bytes]], *parents: str) -> str:
        args = [part for parent in parents for part in ["-p", parent]]
        return write("commit-tree", tree(content), *args, "-m", "synthetic improvement")

    base = commit(original)
    first = commit(added, base)
    head = commit(second, first)
    snapshot = scope.Git(Path(binary).resolve(), store.resolve())

    def inspect(h: str, b: str = base, pin: str = scope.POLICY_HASH) -> dict[str, Any]:
        result: dict[str, Any] = scope.inspect_change(snapshot, b, h, pin=pin)
        return result

    # A proposal is audited separately. Its predecessor cannot satisfy active admission.
    old = b"name: prior\n"
    previous = {**original, workflow: ("100644", old)}
    fork = commit(previous)
    prior = commit({**previous, "README.md": ("100644", b"main\n")}, fork)
    side = commit({**previous, "README.md": ("100644", b"proposal\n")}, fork)
    transition = commit(original, side, prior)
    projected = commit(added, transition)
    with monkeypatch.context() as isolated:
        isolated.setitem(
            scope.POLICY,
            "workflow_predecessor",
            dict(
                base=prior,
                fork=fork,
                side=side,
                merge=transition,
                sha256=hashlib.sha256(old).hexdigest(),
            ),
        )
        report = scope.transition(snapshot, prior, projected, pin=scope.POLICY_HASH)
        assert report["authority_granted"] is False and report["owner_disposition_required"]
        assert report["change"] == transition
        # Same active content without the approved merge cannot prove provenance.
        shortcut = commit(original, prior)
        with pytest.raises(ValueError, match="pinned workflow transition missing"):
            scope.transition(snapshot, prior, commit(added, shortcut), pin=scope.POLICY_HASH)
        reversed_merge = commit(original, prior, side)
        with pytest.raises(ValueError, match="ambiguous workflow history"):
            scope.transition(snapshot, prior, reversed_merge, pin=scope.POLICY_HASH)
        with pytest.raises(ValueError, match="unrecognized workflow"):
            inspect(shortcut, prior)
        hidden = commit({**original, workflow: ("100644", b"name: unexpected\n")}, prior)
        reverted = commit({**original, workflow: ("100644", old)}, transition)
        extra = commit({**original, ".github/workflows/extra.yml": ("100644", old)}, prior)
        for parent in (hidden, reverted, extra):
            with pytest.raises(ValueError):
                scope.transition(snapshot, prior, commit(original, parent), pin=scope.POLICY_HASH)
        with pytest.raises(ValueError):
            scope.transition(snapshot, prior, projected, pin="f" * 64)
    result = inspect(head)
    inv = result["inventory"]
    assert inv["lock"] == hashlib.sha256(original["uv.lock"][1]).hexdigest()
    assert inv["packages"]["coverage"]
    assert inv["python"] == original[".python-version"][1].decode().strip()
    assert inv["sources"]["src/pacd_sim/demo.py"]["lines"] == 2
    assert inv["tests"][path]["functions"] == ["test_b"]
    assert inv["line_counts"] == {p: len(blob.splitlines()) for p, (_, blob) in second.items()}
    assert inv["tests"][path]["blob"] == result["changes"][1]["after"]
    assert set(inv["tests"]) == {p for p in second if p.startswith("tests/")}
    assert result["parents"] == [base, head]
    assert result["head_tree"] == result["integration_tree"] == tree(second)
    assert result["lane"] == "additive-regression"
    assert [x["commit"] for x in result["changes"]] == [first, head]
    assert result["changes"][1]["before"] == result["changes"][0]["after"]
    assert result["changes"][1]["sha256"] != result["changes"][0]["sha256"]
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "wrong.git"))
    assert scope.digest(inspect(head)) == scope.digest(result)
    monkeypatch.delenv("GIT_DIR")
    with pytest.raises(ValueError, match="policy drift"):
        inspect(head, pin="f" * 64)
    with pytest.raises(ValueError):
        inspect(head, first)  # Existing test replacement.
    with pytest.raises(ValueError):
        inspect(first, head)  # A later baseline.
    changed = commit({workflow: ("100644", wf + b"# changed\n")}, base)
    with pytest.raises(ValueError):
        inspect(commit(added, changed))
    with pytest.raises(ValueError):
        inspect(commit(added, changed), changed)
    with pytest.raises(ValueError):
        inspect(commit(added, first, changed))
    with pytest.raises(ValueError):
        inspect(commit(original, first))
    for mode, value in [
        ("100755", b"one"),
        ("120000", b"link"),
        ("100644", b"\0"),
        ("100644", b"\xff"),
        ("100644", b" " * 262145),
    ]:
        with pytest.raises(ValueError):
            inspect(commit(original | {path: (mode, value)}, base))
    example = "docs/examples/fixture.md"
    guide = {example: ("100644", b"diagnostic exercise\n")}
    assert inspect(commit(original | guide, base))["lane"] == "diagnostic-guide"
    reader = {"src/pacd_sim/analysis/read_example.py": ("100644", b"def read(): return 1\n")}
    assert inspect(commit(original | reader, base))["lane"] == "offline-reader"
    with pytest.raises(ValueError, match="mixed scope"):
        inspect(commit(added | guide, base))


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "pin",
        "lock",
        "duplicate-test",
        "empty-module",
        "source",
        "family",
        "unstable",
        "tool",
        "unclassified",
        "missing-ledger",
        "narrowing",
        "missing-clarification",
    ],
)
def test_git_inventory_refuses_incomplete_inputs(scope: ModuleType, case: str) -> None:
    raw = {
        "uv.lock": (REPO_ROOT / "uv.lock").read_bytes(),
        "pyproject.toml": (REPO_ROOT / "pyproject.toml").read_bytes(),
        ".python-version": b"3.13.15\n",
        "status/REMAINING_SCOPE_RECONCILIATION.csv": (
            REPO_ROOT / "status/REMAINING_SCOPE_RECONCILIATION.csv"
        ).read_bytes(),
        "status/DECISIONS.md": (REPO_ROOT / "status/DECISIONS.md").read_bytes(),
        "src/pacd_sim/sample.py": b"x=1\n",
        **{f"tests/{f}/test_sample.py": b"def test_a(): pass\n" for f in scope.POLICY["families"]},
    }
    match case:
        case "missing-ledger":
            del raw["status/REMAINING_SCOPE_RECONCILIATION.csv"]
        case "narrowing":
            raw["status/REMAINING_SCOPE_RECONCILIATION.csv"] = raw[
                "status/REMAINING_SCOPE_RECONCILIATION.csv"
            ].replace(
                b"prospectively specified scenario or condition",
                b"prospectively specified condition",
            )
        case "missing-clarification":
            raw["status/DECISIONS.md"] = b"unavailable"
        case "pin":
            raw[".python-version"] = b"latest"
        case "lock":
            del raw["uv.lock"]
        case "duplicate-test":
            raw["tests/unit/test_sample.py"] *= 2
        case "empty-module":
            raw["tests/unit/test_sample.py"] = b"# pass\n"
        case "source":
            del raw["src/pacd_sim/sample.py"]
        case "family":
            del raw["tests/property/test_sample.py"]
        case "unstable":
            raw["uv.lock"] += b'\n[[package]]\nname="synthetic"\nversion="0.2.1a1"\n'
        case "tool":
            raw["uv.lock"] = raw["uv.lock"].replace(b'name = "pytest"', b'name = "missing"')
        case "unclassified":
            raw["tests/extra/test_unknown.py"] = b"def test_b(): pass\n"

    class Storage:
        def contents(self, names: list[str]) -> dict[str, bytes]:
            return {k: raw[k] for k in names}

    with pytest.raises(ValueError):
        scope.inventory(Storage(), {path: (b"100644", path) for path in raw})
