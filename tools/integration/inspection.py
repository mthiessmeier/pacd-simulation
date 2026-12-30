"""Reconstruct reserved PR scope from an independent bare mirror. Never grants access."""

from __future__ import annotations

import hashlib
import unicodedata

from .rules import MAIN, Object, require
from .scope import (
    _DECLARATION,
    POLICY,
    POLICY_HASH,
    Git,
    _workflow,
    digest,
    inventory,
    oid,
    transition,
)
from .trust import Trust, same, wire
from .validation import _owner_projection, _read

Tree = dict[str, tuple[bytes, str]]
OWNER_REFS = {
    50: "refs/heads/codex/stage-one-queue-20261222",
    51: "refs/heads/codex/quality-and-recovery-20261222",
}


def _tree(git: Git, revision: str) -> Tree:
    tree = git.tree(revision)
    names = {unicodedata.normalize("NFKC", name).casefold().rstrip(". ") for name in tree}
    require(
        len(names) == len(tree)
        and all(
            mode == b"100644"
            and "\\" not in name
            and not {"", ".", ".."}.intersection(name.split("/"))
            for name, (mode, _) in tree.items()
        ),
        "ambiguous owner input",
    )
    return tree


def _base_tests(git: Git, tree: Tree) -> Object:
    modules = {
        p: blob
        for p, (_, blob) in tree.items()
        if p.startswith("tests/")
        and p.endswith(".py")
        and (p.split("/")[-1].startswith("test_") or p.endswith("_test.py"))
    }
    sources = git.contents(sorted(set(modules.values())))
    tests = {}
    for name, blob in modules.items():
        functions = sorted(_DECLARATION.findall(sources[blob].decode("utf8")))
        require(bool(functions) and len(set(functions)) == len(functions), "ambiguous base tests")
        tests[name] = dict(blob=blob, functions=functions)
    return tests


# The exact pre-reconciliation lines are historical inputs, never new permission.
# Each archived merge is also measured against its second (integrated) parent.
_PREFIX = {
    50: (POLICY["workflow_predecessor"]["side"], POLICY["workflow_predecessor"]["merge"]),
    51: (
        "aa46a338c9b148f8f9d4c25ab8889b9718bf0866",
        "551374c667e96ac923b22b79bcf0d882d83fe3a8",
        "c3a21be092ca312ec88a937383f393c7cfd2119c",
    ),
}


EARLY = {
    50: {
        _PREFIX[50][0]: "6ec04e26aae97154e07bf5a0d5eeb25cbfd937a2fcd0d814566ded251c9917f1",
        _PREFIX[50][1]: "5b2ab563d7b4dc2b53c49fda28cfab6b235392eace9891da5cd3d07dc2ef87ad",
    },
    51: {
        _PREFIX[51][0]: "2942197c8a04daa746ea79dedf2ddb401b59097701f9f5d644b6a7e9c3bfa7d7",
        _PREFIX[51][1]: "9608942bbb90f167bedf38cd84f45cf9dee10ff9fdf11d7033c40cc517cac4ef",
        _PREFIX[51][2]: "114ba521aaad5c6c7ca69f26d0037a6c3605380e8044236387b72272bfbc71e7",
    },
}


def _archive(git: Git, pr: int) -> Object:
    """Hash every edge, including withdrawn files, in the immutable earlier range."""
    result: Object = {}
    for commit in _PREFIX[pr]:
        raw = git.read("cat-file", "commit", commit)
        header = raw.split(b"\n\n", 1)[0].splitlines()
        parents = [line[7:].decode() for line in header if line.startswith(b"parent ")]
        require(bool(parents) and all(oid(p) for p in parents), "missing historical parents")
        current = _tree(git, commit)
        edges: Object = {}
        for parent in parents:
            prior = _tree(git, parent)
            paths = sorted(
                p for p in current.keys() | prior.keys() if current.get(p) != prior.get(p)
            )
            blobs = sorted({view[p][1] for view in (prior, current) for p in paths if p in view})
            raw_blobs = git.contents(blobs)

            def identify(
                tree: Tree, name: str, evidence: dict[str, bytes] = raw_blobs
            ) -> Object | None:
                if name not in tree:
                    return None
                mode, blob = tree[name]
                return dict(
                    mode=mode.decode(), blob=blob, sha256=hashlib.sha256(evidence[blob]).hexdigest()
                )

            edges[parent] = [
                dict(path=name, before=identify(prior, name), after=identify(current, name))
                for name in paths
            ]
        result[commit] = dict(
            commit_sha256=hashlib.sha256(raw).hexdigest(), parents=parents, edges=edges
        )
    return result


def _versions(
    git: Git, pr: int, base: str, head: str, baseline: Tree
) -> tuple[list[Object], Object]:
    """Follow the reviewed feature line, including integrations of earlier main.

    Import only changes contributed by the feature. Use the pinned target as
    the starting image so unrelated earlier main changes are never attributed
    to a side commit. Every emitted version binds the complete commit object.
    """
    lines = (
        git.read("rev-list", "--reverse", "--topo-order", "--parents", base + ".." + head)
        .decode("ascii")
        .splitlines()
    )
    require(0 < len(lines) <= POLICY["maximum_commits"], "missing or oversized owner history")
    prefix = _PREFIX[pr]
    same([line.split()[0] for line in lines[: len(prefix)]], list(prefix), "unrecognized prefix")
    image = baseline.copy()
    previous = ""
    absorbed = False
    changes: list[Object] = []
    side_images: Object = {}
    for line in lines[len(prefix) - 1 :]:
        commit, *parents = line.split()
        require(
            oid(commit)
            and len(parents) in (1, 2)
            and all(oid(p) for p in parents)
            and (not previous or parents[0] == previous),
            "ambiguous owner history",
        )
        if previous and len(parents) == 2:
            require(pr == 51 and not absorbed and parents[1] == base, "unexpected owner merge")
            absorbed = True
        if len(parents) == 2:
            require(
                git.read("merge-base", base, parents[1]).decode().strip() == parents[1],
                "unreviewed merge parent",
            )
        raw = git.read("cat-file", "commit", commit)
        header = raw.split(b"\n\n", 1)[0].splitlines()
        trees = [s[5:].decode() for s in header if s.startswith(b"tree ")]
        require(
            len(trees) == 1
            and oid(trees[0])
            and [s[7:].decode() for s in header if s.startswith(b"parent ")] == parents,
            "commit metadata mismatch",
        )
        reconciliation = not previous
        if reconciliation:
            same(
                parents,
                [prefix[-2], POLICY["workflow_predecessor"]["base"]],
                "wrong reconciliation",
            )
        before = _tree(git, parents[1] if reconciliation else parents[0])
        current = _tree(git, commit)
        require(before.keys() <= current.keys(), "deleted owner path")
        # A merge can import a version unchanged from its second parent.
        second = _tree(git, parents[1]) if len(parents) == 2 and not reconciliation else {}
        names = sorted(
            p
            for p, item in current.items()
            if item != before.get(p) and (item != second.get(p) or image.get(p) != baseline.get(p))
        )
        require(bool(names), "empty owner version")
        contents = git.contents(sorted({current[p][1] for p in names}))
        for name in names:
            mode, blob = current[name]
            prior = image.get(name)
            require(prior != current[name], "ambiguous repeated owner input")
            changes.append(
                dict(
                    commit=commit,
                    commit_sha256=hashlib.sha256(raw).hexdigest(),
                    tree=trees[0],
                    path=name,
                    mode=mode.decode(),
                    before=prior[1] if prior else None,
                    after=blob,
                    sha256=hashlib.sha256(contents[blob]).hexdigest(),
                )
            )
            image[name] = current[name]
        if current != image:
            # Before a branch absorbs main, retain its actual historical tree
            # as well as the changes projected onto today's reviewed base.
            side_images[commit] = {p: [mode.decode(), blob] for p, (mode, blob) in current.items()}
        previous = commit
    require(
        (pr == 50 or absorbed) and previous == head and image == _tree(git, head),
        "incomplete owner range",
    )
    return changes, side_images


def _engineering(git: Git, baseline: Tree, current: Tree, earlier: str) -> None:
    """Check actual source bytes as well as the frozen evidence identities."""
    ledger = "status/REMAINING_SCOPE_RECONCILIATION.csv"
    log = "status/DECISIONS.md"
    note = "docs/work_orders/PR51_ENGINEERING_NOTE.md"
    handoff = "status/SESSION_HANDOFF.md"
    original = _tree(git, earlier)
    predecessor = _tree(git, POLICY["workflow_predecessor"]["base"])
    _retained(predecessor, original, baseline, current, {log, handoff, ledger, note, "README.md"})
    require(
        {log, handoff, ledger} <= baseline.keys() & original.keys() & current.keys()
        and note in current
        and note not in baseline
        and baseline[log] == current[log],
        "lost engineering evidence",
    )
    blobs = git.contents(
        sorted(
            {
                baseline[handoff][1],
                original[handoff][1],
                original[log][1],
                current[handoff][1],
                current[note][1],
                current[ledger][1],
            }
        )
    )
    sections = blobs[original[log][1]].split(b"\n## ")
    require(
        len(sections) >= 3
        and blobs[current[note][1]] == b"## " + sections[2].rstrip() + b"\n"
        and blobs[current[handoff][1]]
        == blobs[baseline[handoff][1]] + b"\n" + blobs[original[handoff][1]]
        and hashlib.sha256(blobs[current[ledger][1]]).hexdigest()
        == "ca45792e1c19244c722f73ddabefb1b30f32dbc05387b6e561d8a4e49ed784df",
        "changed engineering evidence",
    )


def _retained(
    predecessor: Tree, released: Tree, baseline: Tree, current: Tree, resolved: set[str]
) -> None:
    """Preserve the complete released engineering delta and intervening main."""
    require(
        predecessor.keys() <= released.keys() and predecessor.keys() <= baseline.keys(),
        "deleted protected input",
    )
    require(
        current.keys() == (baseline.keys() | released.keys() | resolved),
        "unexpected refreshed files",
    )
    for path in current.keys() - resolved:
        before = predecessor.get(path)
        left = baseline.get(path)
        right = released.get(path)
        require(
            left == before or right == before or left == right, "unreviewed engineering conflict"
        )
        require(current[path] == (left if right == before else right), "changed retained file")


def history(git: Git, pr: int, base: str, head: str, *, pin: str) -> Object:
    """Provide private data for the offline owner preflight, separate from automatic lanes."""
    require(
        pin == POLICY_HASH
        and pr in (50, 51)
        and oid(base)
        and oid(head)
        and base != head
        and git.read("rev-parse", "--is-bare-repository").strip() == b"true"
        and git.read("rev-parse", "--is-shallow-repository").strip() == b"false"
        and git.read("merge-base", base, head).decode().strip() == base,
        "unverified owner range",
    )
    earlier = (
        "227ab8d399f9104bcbf5ff0ce8ba52faee1242c3"
        if pr == 50
        else "a96ebacb82d91dad9cb783e33e5537635344aa45"
    )
    same(git.read("merge-base", earlier, head).decode().strip(), earlier, "lost reviewed lineage")
    if pr == 50:
        workflow = transition(git, base, head, pin=pin)
    else:
        require(
            base != POLICY["workflow_predecessor"]["base"]
            and _workflow(git, base) == _workflow(git, head) == POLICY["workflow_sha256"],
            "unadopted workflow",
        )
        workflow = dict(main=base, path=POLICY["workflow"], sha256=POLICY["workflow_sha256"])
    baseline = _tree(git, base)
    current = _tree(git, head)
    archives = _archive(git, pr)
    early_history = {commit: digest(report) for commit, report in archives.items()}
    same(early_history, EARLY[pr], "unrecognized historical changes")
    changes, side_images = _versions(git, pr, base, head, baseline)
    measured = inventory(git, current)
    base_inputs = {p: [m.decode(), o] for p, (m, o) in baseline.items()}
    inputs = {p: [m.decode(), o] for p, (m, o) in current.items()}
    base_tree = git.read("rev-parse", "--verify", base + "^{tree}").decode().strip()
    head_tree = changes[-1]["tree"]
    require(oid(base_tree) and base_tree != head_tree, "invalid owner trees")
    scope = dict(
        policy=pin,
        base=base,
        head=head,
        base_tree=base_tree,
        head_tree=head_tree,
        integration_tree=head_tree,
        parents=[base, head],
        lane="owner-governance" if pr == 50 else "owner-engineering",
        base_inputs=digest(base_inputs),
        base_tests=_base_tests(git, baseline),
        workflow=digest(workflow),
        changes=changes,
        early_history=early_history,
        side_images={commit: digest(files) for commit, files in side_images.items()},
        inventory=measured,
    )
    if pr == 51:
        _engineering(git, baseline, current, earlier)
        _owner_projection(scope, base_inputs, inputs)
    return dict(
        mode="offline",
        action="owner-history",
        authority_granted=False,
        pr=pr,
        scope=scope,
        workflow=workflow,
        inputs=inputs,
        base_inputs=base_inputs,
        side_images=side_images,
        archives=archives,
    )


def verify_integration(git: Git, record: Object) -> None:
    """Match a signed closeout to independently obtained commit objects."""
    main, tree, parents = record["main"], record["tree"], record["parents"]
    require(
        oid(main)
        and oid(tree)
        and type(parents) is list
        and len(parents) == 2
        and all(oid(p) for p in parents)
        and parents == [record["base"], record["head"]],
        "invalid closeout identity",
    )
    raw = git.read("cat-file", "commit", main)
    header = raw.split(b"\n\n", 1)[0].splitlines()
    same(
        [s[7:].decode() for s in header if s.startswith(b"parent ")],
        parents,
        "different closeout parents",
    )
    same(
        [s[5:].decode() for s in header if s.startswith(b"tree ")],
        [tree],
        "different closeout tree",
    )
    same(
        git.read("rev-parse", "--verify", parents[1] + "^{tree}").decode().strip(),
        tree,
        "integration changed reviewed tree",
    )


def retained_history(trust: Trust, scope: Object) -> None:
    """Reopen original commits, early edges and changed blobs after PR refs move."""
    commits: dict[str, str] = {}
    for change in scope["changes"]:
        key = change["commit_sha256"]
        same(commits.setdefault(change["commit"], key), key, "inconsistent retained commit")
        raw = _read(trust, change["sha256"])
        same(
            hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest(),
            change["after"],
            "wrong retained feature blob",
        )
    for commit, address in scope["early_history"].items():
        archive = wire(_read(trust, address))
        key = archive["commit_sha256"]
        same(commits.setdefault(commit, key), key, "inconsistent retained archive")
        for edge in archive["edges"].values():
            for change in edge:
                for version in (change["before"], change["after"]):
                    if version is not None:
                        raw = _read(trust, version["sha256"])
                        same(
                            hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest(),
                            version["blob"],
                            "wrong retained edge",
                        )
    for commit, key in commits.items():
        content = _read(trust, key)
        same(
            hashlib.sha1(b"commit %d\0" % len(content) + content).hexdigest(),
            commit,
            "wrong retained commit",
        )


def retained_adoption(trust: Trust, address: str) -> str:
    """Independent custody check on the signed #50 packet, without consulting new refs."""
    adoption = wire(_read(trust, address))
    request = wire(_read(trust, adoption["request"]))
    observation = wire(_read(trust, request["observation"]))
    require(adoption["pr"] == observation["number"] == 50, "wrong retained PR")
    scope = wire(_read(trust, observation["scope"]))
    same(scope["early_history"], EARLY[50], "wrong retained prefix")
    same(
        [scope["head"], scope["head_tree"]],
        [adoption["head"], adoption["tree"]],
        "wrong retained subject",
    )
    require(bool(scope["changes"]), "empty adoption history")
    retained_history(trust, scope)
    return str(observation["scope"])


def compare(git: Git, observation: Object, trust: Trust) -> None:
    """Rebuild the entire witnessed scope. No private ref or checkout override."""
    pr = observation["number"]
    require(type(pr) is int and pr in (50, 51), "unrecognized PR")

    same(observation["head_ref"], OWNER_REFS[pr], "unexpected owner branch")

    def refs() -> None:
        for ref, field in (
            (MAIN, "base"),
            (OWNER_REFS[pr], "head"),
            (f"refs/pull/{pr}/head", "head"),
            (f"refs/pull/{pr}/merge", "merge_commit"),
        ):
            same(
                git.read("rev-parse", "--verify", ref + "^{commit}").decode().strip(),
                observation[field],
                "owner mirror changed",
            )

    refs()
    packet = history(git, pr, observation["base"], observation["head"], pin=POLICY_HASH)
    same(digest(packet["scope"]), observation["scope"], "incomplete owner history")
    commits = {c["commit"]: c["commit_sha256"] for c in packet["scope"]["changes"]}
    for commit, archive in packet["archives"].items():
        same(wire(_read(trust, digest(archive))), archive, "incomplete historical archive")
        commits[commit] = archive["commit_sha256"]
        for edge in archive["edges"].values():
            for change in edge:
                for version in (change["before"], change["after"]):
                    if version is not None:
                        _read(trust, version["sha256"])
    for commit, key in commits.items():
        require(
            _read(trust, key) == git.read("cat-file", "commit", commit), "missing commit object"
        )
    refs()
