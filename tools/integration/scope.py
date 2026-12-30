"""Read a complete linear change from trusted Git storage without checking out PR code."""

import hashlib
import io
import json
import os
import re
import subprocess
import tomllib
import unicodedata
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from . import criteria
from .attest import canonical
from .rules import MAIN, REPOSITORY, REPOSITORY_ID, Object, require

POLICY_BYTES = files(__package__).joinpath("policy-v1.json").read_bytes()
POLICY: Object = json.loads(POLICY_BYTES)
POLICY_HASH = hashlib.sha256(POLICY_BYTES).hexdigest()
_OID = re.compile(r"[0-9a-f]{40}")
_TEST = re.compile(r"tests/(?:unit|negative|scenario|reproducibility)/test_[a-z][a-z0-9_]*\.py")
_READER = re.compile(r"src/pacd_sim/analysis/read_[a-z][a-z0-9_]*\.py")
_GUIDE = re.compile(r"docs/examples/[a-z][a-z0-9_-]*\.md")


def digest(data: object) -> str:
    return hashlib.sha256(canonical(data)).hexdigest()


def oid(value: object) -> bool:
    return type(value) is str and _OID.fullmatch(value) is not None and value != "0" * 40


def sha(value: object) -> bool:
    return (
        type(value) is str
        and re.fullmatch(r"[0-9a-f]{64}", value) is not None
        and value != "0" * 64
    )


def route(path: str) -> str:
    """Upper bound only. Independent signed effect review is mandatory even for tests."""
    if _TEST.fullmatch(path):
        return "additive-regression"
    if _READER.fullmatch(path):
        return "offline-reader"
    if _GUIDE.fullmatch(path) and not re.fullmatch(
        r"docs/examples/(?:con|prn|aux|nul|com[0-9]|lpt[0-9])\.md", path
    ):
        return "diagnostic-guide"
    raise ValueError("owner disposition required")


def _text(raw: bytes) -> None:
    text = raw.decode("utf-8")
    require(
        bool(text.strip())
        and all(c in "\r\n\t" or unicodedata.category(c)[0] != "C" for c in text),
        "binary or ambiguous text",
    )


@dataclass(frozen=True)
class Git:
    """Admin-pinned Git and isolated bare object database, never a candidate checkout."""

    binary: Path
    database: Path

    def read(self, *args: str, batch: bytes | None = None) -> bytes:
        require(
            self.binary.is_absolute()
            and self.database.is_absolute()
            and self.binary.is_file()
            and self.database.is_dir(),
            "untrusted Git location",
        )
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() in {"SYSTEMROOT", "WINDIR", "TMP", "TEMP"}
        }
        env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_NO_LAZY_FETCH="1",
            GIT_ALLOW_PROTOCOL="",
            GIT_TERMINAL_PROMPT="0",
            GIT_OPTIONAL_LOCKS="0",
            GIT_NO_REPLACE_OBJECTS="1",
            LC_ALL="C",
        )
        try:
            return subprocess.run(
                [self.binary, "--no-pager", "--git-dir", self.database, *args],
                cwd=self.database,
                env=env,
                stdin=subprocess.DEVNULL if batch is None else None,
                input=batch,
                capture_output=True,
                timeout=20,
                check=True,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            raise ValueError("incomplete Git evidence") from None

    def tree(self, revision: str) -> dict[str, tuple[bytes, str]]:
        result = {}
        for raw in self.read("ls-tree", "--full-tree", "-r", "-z", revision).split(b"\0"):
            if not raw:
                continue
            meta, name = raw.split(b"\t", 1)
            mode, kind, blob = meta.split()
            path = name.decode("utf-8")
            require(
                path not in result
                and kind == b"blob"
                and mode in {b"100644", b"100755"}
                and oid(blob.decode("ascii")),
                "unsupported Git entry",
            )
            result[path] = (mode, blob.decode("ascii"))
        return result

    def blob(self, name: str) -> bytes:
        require(
            oid(name) and int(self.read("cat-file", "-s", name)) <= POLICY["maximum_blob_bytes"],
            "unreviewable blob",
        )
        data = self.read("cat-file", "blob", name)
        _text(data)
        return data

    def contents(self, objects: list[str]) -> dict[str, bytes]:
        """Batch bounded reads of exact blobs. No checkout, filters or imports."""
        require(bool(objects) and all(oid(o) for o in objects), "bad inventory objects")
        batch = "".join(o + "\n" for o in objects).encode("ascii")
        headers = self.read("cat-file", "--batch-check", batch=batch).splitlines()
        sizes: list[int] = []
        for expected, header in zip(objects, headers, strict=True):
            object_id, kind, size = header.split()
            require(
                object_id == expected.encode("ascii") and kind == b"blob" and size.isdigit(),
                "inventory object mismatch",
            )
            sizes.append(int(size))
        require(sum(sizes) <= POLICY["maximum_inventory_bytes"], "inventory too large")
        data = io.BytesIO(self.read("cat-file", "--batch", batch=batch))
        result = {}
        for name, header, length in zip(objects, headers, sizes, strict=True):
            require(data.readline() == header + b"\n", "inventory changed")
            raw = data.read(length)
            require(len(raw) == length and data.read(1) == b"\n", "truncated inventory")
            result[name] = raw
        require(data.read(1) == b"", "unexpected inventory data")
        return result


# The current package uses module-level tests. Unknown layouts require disposition.
_DECLARATION = re.compile(r"^(?:async +)?def +(test_[a-zA-Z0-9_]+) *\(", re.MULTILINE)


def inventory(git: Git, tree: dict[str, tuple[bytes, str]]) -> Object:
    """Determine required tests, package files and reconstruction inputs from Git."""
    fixed = ("uv.lock", "pyproject.toml", ".python-version")
    require(all(p in tree for p in fixed), "missing reconstruction inputs")
    tests = sorted(
        p
        for p in tree
        if p.startswith("tests/")
        and p.endswith(".py")
        and (p.split("/")[-1].startswith("test_") or p.endswith("_test.py"))
    )
    sources = sorted(p for p in tree if p.startswith("src/") and p.endswith(".py"))
    families = set(POLICY["families"])
    require(
        {p.split("/")[1] for p in tests} == families
        and all(re.fullmatch(r"tests/[a-z]+/test_[a-z][a-z0-9_]*\.py", p) for p in tests)
        and bool(sources)
        and all(p.startswith("src/pacd_sim/") for p in sources),
        "incomplete or unsupported inventory",
    )
    require(criteria.LEDGER in tree and criteria.DECISIONS in tree, "missing governed records")
    # The scan subject includes documentation and governance files too.
    # Read once under the aggregate cap and count physical lines per exact blob.
    raw = git.contents(sorted({blob for _, blob in tree.values()}))
    files = {p: raw[blob] for p, (_, blob) in tree.items()}
    evidence = criteria.observe(
        files[criteria.LEDGER], files[criteria.DECISIONS], POLICY["criterion_integrity"]
    )
    for p in fixed:
        _text(files[p])
    python = files[".python-version"].decode().strip()
    require(re.fullmatch(r"3\.\d+\.\d+", python) is not None, "unpinned interpreter")
    lock = tomllib.loads(files["uv.lock"].decode("utf8"))
    project = tomllib.loads(files["pyproject.toml"].decode("utf8"))
    require(
        project.get("tool", {}).get("uv", {}).get("prerelease") == "disallow"
        and lock.get("options", {}).get("prerelease-mode") == "disallow",
        "prereleases permitted",
    )
    versions: dict[str, str] = {}
    for package in lock.get("package", []):
        name, version = package["name"], package["version"]
        require(
            name not in versions
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+)*(?:\.post[0-9]+)?", version) is not None,
            "ambiguous or unstable dependency",
        )
        versions[name] = version
    require(set(POLICY["required_packages"]) <= versions.keys(), "missing locked tools")
    expected = {}
    for path in tests:
        names_found = _DECLARATION.findall(files[path].decode("utf8"))
        require(
            bool(names_found) and len(names_found) == len(set(names_found)),
            "empty or ambiguous test module",
        )
        expected[path] = dict(blob=tree[path][1], functions=sorted(names_found))
    return dict(
        tests=expected,
        criteria=evidence,
        sources={
            p: dict(blob=tree[p][1], lines=len(files[p].decode("utf8").splitlines()))
            for p in sources
        },
        lock=hashlib.sha256(files["uv.lock"]).hexdigest(),
        project=hashlib.sha256(files["pyproject.toml"]).hexdigest(),
        python=python,
        packages=versions,
        inputs=digest({p: [mode.decode("ascii"), blob] for p, (mode, blob) in tree.items()}),
        line_counts={p: len(blob.splitlines()) for p, blob in files.items()},
    )


def _workflow(git: Git, revision: str) -> str:
    files = git.tree(revision)
    workflow = POLICY["workflow"]
    require(
        [p for p in files if p.casefold().startswith(".github/workflows/")] == [workflow]
        and files[workflow][0] == b"100644",
        "unexpected workflow inventory",
    )
    return hashlib.sha256(git.blob(files[workflow][1])).hexdigest()


def transition(git: Git, base: str, head: str, *, pin: str) -> Object:
    """Audit a single proposed workflow transition. Never an automated eligibility route."""
    prior = POLICY["workflow_predecessor"]
    require(
        pin == POLICY_HASH
        and base == prior["base"]
        and all(oid(prior.get(key)) for key in ("base", "merge", "side", "fork"))
        and len({prior[k] for k in ("base", "merge", "side", "fork")}) == 4
        and oid(head)
        and git.read("rev-parse", "--is-bare-repository").strip() == b"true"
        and git.read("rev-parse", "--is-shallow-repository").strip() == b"false",
        "untrusted transition inputs",
    )
    active = POLICY["workflow_sha256"]
    require(_workflow(git, base) == prior["sha256"] != active, "unexpected predecessor")
    cursor = head
    history: list[tuple[str, str]] = []
    while cursor != base:
        require(len(history) < POLICY["maximum_commits"], "unexpected workflow ancestry")
        obj = git.read("cat-file", "commit", cursor).split(b"\n\n", 1)[0]
        parents = [
            line[7:].decode("ascii") for line in obj.splitlines() if line.startswith(b"parent ")
        ]
        history.append((cursor, _workflow(git, cursor)))
        if cursor == prior["merge"]:
            # The public proposal merged main into a single pinned governance commit.
            # Inspect both sides. Other merges require a new independent policy.
            side = prior["side"]
            fork = prior["fork"]
            headers = git.read("cat-file", "commit", side).split(b"\n\n", 1)[0]
            require(
                parents == [side, base]
                and [s[7:].decode() for s in headers.splitlines() if s.startswith(b"parent ")]
                == [fork]
                and git.read("merge-base", base, side).decode().strip() == fork
                and _workflow(git, fork) == _workflow(git, side) == prior["sha256"],
                "unexpected workflow ancestry",
            )
            cursor = base
        else:
            require(len(parents) == 1 and oid(parents[0]), "ambiguous workflow history")
            cursor = parents[0]
    current = prior["sha256"]
    changed = None
    for revision, observed in reversed(history):
        if observed != current:
            require(changed is None and observed == active, "unexpected workflow revision")
            changed, current = revision, observed
    require(changed == prior["merge"], "pinned workflow transition missing")
    return dict(
        base=base,
        head=head,
        change=changed,
        workflow=POLICY["workflow"],
        predecessor=prior["sha256"],
        proposed=active,
        policy=pin,
        owner_disposition_required=True,
        authority_granted=False,
    )


def inspect_change(git: Git, base: str, head: str, *, pin: str) -> Object:
    """Bind every commit, tree, path, mode and old/new object to one review scope.

    Only additions under one approved route are eligible. Updated versions of
    those new files are included. Deletions, including add-then-revert, stop.
    """
    require(
        sha(pin)
        and pin == POLICY_HASH
        and POLICY["repository"] == REPOSITORY
        and POLICY["repository_id"] == REPOSITORY_ID
        and POLICY["branch"] == MAIN,
        "policy drift",
    )
    require(oid(base) and oid(head) and base != head, "invalid candidate")
    require(git.read("rev-parse", "--is-bare-repository").strip() == b"true", "bare store required")
    require(
        git.read("rev-parse", "--is-shallow-repository").strip() == b"false", "incomplete store"
    )
    chain: list[tuple[str, str, str]] = []
    cursor = head
    while cursor != base:
        require(len(chain) < POLICY["maximum_commits"], "base is stale or review too broad")
        # Parse the actual object, not a revision walk subject to grafts or simplification.
        commit = git.read("cat-file", "commit", cursor)
        headers = commit.split(b"\n\n", 1)[0].decode("utf8").splitlines()
        parents = [line[7:] for line in headers if line.startswith("parent ")]
        trees = [line[5:] for line in headers if line.startswith("tree ")]
        require(
            len(parents) == len(trees) == 1 and oid(parents[0]) and oid(trees[0]),
            "nonlinear or stale history",
        )
        chain.append((cursor, trees[0], hashlib.sha256(commit).hexdigest()))
        cursor = parents[0]
    base_tree = git.read("rev-parse", "--verify", base + "^{tree}").decode("ascii").strip()
    require(oid(base_tree), "invalid base tree")
    original = git.tree(base_tree)
    require(_workflow(git, base_tree) == POLICY["workflow_sha256"], "unrecognized workflow")
    prior = original
    changes: list[Object] = []
    lanes = set()
    for commit_id, tree, commit_hash in reversed(chain):
        current = git.tree(tree)
        aliases = {unicodedata.normalize("NFKC", p).casefold().rstrip(" .") for p in current}
        require(
            len(aliases) == len(current) and prior.keys() <= current.keys(),
            "ambiguous or deleted paths",
        )
        paths = sorted(p for p, v in current.items() if prior.get(p) != v)
        require(
            0 < len(paths) <= POLICY["maximum_changed_versions"] - len(changes),
            "empty or oversized change",
        )
        for path in paths:
            mode, blob = current[path]
            lane = route(path)
            require(
                path not in original and mode == b"100644" and len(path) <= 160,
                "existing contract or nonstandard mode",
            )
            lanes.add(lane)
            before = prior[path][1] if path in prior else None
            data = git.blob(blob)
            changes.append(
                dict(
                    commit=commit_id,
                    commit_sha256=commit_hash,
                    tree=tree,
                    path=path,
                    mode=mode.decode("ascii"),
                    before=before,
                    after=blob,
                    sha256=hashlib.sha256(data).hexdigest(),
                )
            )
        prior = current
    require(len(lanes) == 1 and lanes <= set(POLICY["allowed_lanes"]), "mixed scope")
    # An exact main ancestor and a normal, unmodified merge must yield the head tree.
    return dict(
        base=base,
        head=head,
        base_tree=base_tree,
        head_tree=chain[0][1],
        integration_tree=chain[0][1],
        parents=[base, head],
        lane=lanes.pop(),
        policy=pin,
        changes=changes,
        inventory=inventory(git, prior),
    )
