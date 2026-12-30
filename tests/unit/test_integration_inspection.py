"""A tiny reconciled graph exercises the reserved history reader without live refs."""

import hashlib
import importlib
from pathlib import Path
from types import ModuleType

import pytest

from .integration_fixtures import Fixture


class Mirror:
    def __init__(self, module: ModuleType):
        self.prefix = module._PREFIX[51]
        self.early = module.POLICY["workflow_predecessor"]["base"]
        self.base, self.head = "2" * 40, "3" * 40
        self.entries = {
            self.early: {"README.md": (b"100644", "4" * 40)},
            self.prefix[-1]: {"README.md": (b"100644", "5" * 40)},
            self.base: {"README.md": (b"100644", "6" * 40), "canary": (b"100644", "7" * 40)},
            self.head: {"README.md": (b"100644", "8" * 40), "canary": (b"100644", "7" * 40)},
        }
        self.parents = {
            self.prefix[-1]: [self.prefix[-2], self.early],
            self.head: [self.prefix[-1], self.base],
        }
        self.metadata = {k: list(v) for k, v in self.parents.items()}

    def tree(self, ref: str) -> dict[str, tuple[bytes, str]]:
        return self.entries[ref]

    def contents(self, items: list[str]) -> dict[str, bytes]:
        return {name: name.encode() for name in items}

    def read(self, *args: str) -> bytes:
        if args[0] == "rev-list":
            assert args[1:] == (
                "--reverse",
                "--topo-order",
                "--parents",
                self.base + ".." + self.head,
            )
            return "\n".join(
                [
                    *self.prefix[:-1],
                    *(" ".join([k, *parents]) for k, parents in self.parents.items()),
                ]
            ).encode()
        if args[0] == "merge-base":
            return args[-1].encode()
        assert args[:2] == ("cat-file", "commit")
        return (
            "tree "
            + "9" * 40
            + "\n"
            + "".join("parent " + v + "\n" for v in self.metadata[args[-1]])
            + "\ntest\n"
        ).encode()


@pytest.mark.parametrize(
    "fault",
    [
        "valid",
        "replaced",
        "retargeted",
        "extra-parent",
        "deleted",
        "mode",
        "alias",
        "metadata",
        "stale",
        "empty",
    ],
)
def test_inspection_keeps_intermediate_tree_and_rejects_substitution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    Fixture(tmp_path, monkeypatch)
    module = importlib.import_module("integration.inspection")
    g = Mirror(module)
    if fault == "replaced":
        g.prefix = ("b" * 40, *g.prefix[1:])
    if fault == "retargeted":
        g.parents[g.head][1] = g.early
        g.metadata[g.head][1] = g.early
    if fault == "extra-parent":
        g.parents[g.head].append(g.base)
    if fault == "deleted":
        del g.entries[g.head]["README.md"]
    if fault == "mode":
        g.entries[g.head]["README.md"] = (b"100755", "8" * 40)
    if fault == "alias":
        g.entries[g.head]["ReadMe.md"] = (b"100644", "9" * 40)
    if fault == "metadata":
        g.metadata[g.head].reverse()
    if fault == "stale":
        g.parents[g.head] = [g.prefix[-1]]
        g.metadata[g.head] = [g.prefix[-1]]
    if fault == "empty":
        g.entries[g.head]["README.md"] = g.entries[g.prefix[-1]]["README.md"]
    args = (g, 51, g.base, g.head, g.tree(g.base))
    if fault == "valid":
        changes, side = module._versions(*args)
        assert [(v["before"], v["after"]) for v in changes] == [
            ("6" * 40, "5" * 40),
            ("5" * 40, "8" * 40),
        ]
        assert side == {g.prefix[-1]: {"README.md": ["100644", "5" * 40]}}
        return
    with pytest.raises(ValueError):
        module._versions(*args)


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault", ["source", "report", "new", "retained", "lost", "extra", "conflict"]
)
def test_refresh_keeps_the_released_delta_and_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    Fixture(tmp_path, monkeypatch)
    verify = importlib.import_module("integration.inspection")._retained
    source, report = "src/pacd_sim/sample.py", "status/VALIDATION_REPORT.md"
    first, second, third = [(b"100644", v * 40) for v in "123"]
    prior = {source: first, report: first}
    released = {source: second, report: second, "new": third}
    protected = {**prior, "retained": second}
    joined = protected | released
    verify(prior, released, protected, joined, set())
    if fault == "lost":
        del joined[report]
    elif fault == "conflict":
        protected[source] = third
    else:
        joined[{"source": source, "report": report}.get(fault, fault)] = first
    with pytest.raises(
        ValueError, match="unexpected refreshed|unreviewed engineering|changed retained"
    ):
        verify(prior, released, protected, joined, set())


@pytest.mark.parametrize(
    "fault",
    [
        "control",
        "archive",
        "edge",
        "early-commit",
        "commit",
        "identity",
        "conflict",
        "feature",
        "feature-missing",
        "feature-identity",
    ],
)
def test_retained_source_reader_reopens_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    f = Fixture(tmp_path, monkeypatch)
    inspector = importlib.import_module("integration.inspection")

    def identity(kind: str, body: str) -> str:
        return hashlib.sha1(f"{kind} {len(body)}\0{body}".encode()).hexdigest()

    first = "early synthetic commit"
    last = "synthetic feature commit"
    early = identity("commit", first)
    head = identity("commit", last)
    blob = "synthetic content"
    version = dict(sha256=f.save(blob), blob=identity("blob", blob))
    if fault == "identity":
        version["blob"] = "4" * 40
    archive = f.store(
        dict(commit_sha256=f.save(first), edges={"3" * 40: [dict(before=None, after=version)]})
    )
    feature = "later synthetic feature"
    changed = dict(
        commit=head,
        commit_sha256=f.save(last),
        after=identity("blob", feature),
        sha256=f.save(feature),
    )
    changes = [changed]
    scope = dict(early_history={early: archive}, changes=changes)
    if fault == "control":
        inspector.retained_history(f.trust, scope)
        return
    if fault == "conflict":
        changes.append(dict(commit=head, commit_sha256=f.save(first)))
    elif fault == "feature-identity":
        changed["after"] = "4" * 40
    elif fault == "feature-missing":
        (f.vault / changed["sha256"]).unlink()
    elif fault != "identity":
        key = {
            "archive": archive,
            "early-commit": f.save(first),
            "commit": f.save(last),
            "edge": f.save(blob),
            "feature": changed["sha256"],
        }[fault]
        (f.vault / key).write_bytes(b"substituted synthetic bytes")
    with pytest.raises((OSError, ValueError)):
        inspector.retained_history(f.trust, scope)
