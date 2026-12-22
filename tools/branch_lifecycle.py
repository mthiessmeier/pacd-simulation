"""Render a private retirement proposal from a verified offline Git inventory.

This reader never changes refs or connects to a service. Callers supply a
separately witnessed receipt hash and reviewed PR and protection observations.
Retirement is a recommendation only. Re-observe all inputs before any decision.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

type Item = dict[str, Any]

INTEGRATED = "Fully integrated into main"
ACTIVE = "Active engineering"
GOVERNANCE = "Active governance"
DEPENDENT = "Dependent or stacked development"
PARTIAL = "Partially integrated"
SUPERSEDED = "Superseded"
ARCHIVE = "Historical evidence or archival material"
CONFLICT = "Unresolved or conflicting"
UNKNOWN = "Unknown ownership or purpose"
LABELS = {ACTIVE, GOVERNANCE, DEPENDENT, PARTIAL, SUPERSEDED, ARCHIVE, CONFLICT, UNKNOWN}
HOLD = "Retain"
PROPOSE = "Include in consolidated owner decision"


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def sha(path: Path) -> str:
    require(path.is_file() and not path.is_symlink() and not path.is_junction(), "indirect input")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def unique(pairs: list[tuple[str, Any]]) -> Item:
    require(len(dict(pairs)) == len(pairs), "duplicate key")
    return dict(pairs)


def read(path: Path) -> Any:
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def git(repo: Path, *command: str) -> str:
    return (
        subprocess.check_output(
            ["git", "--no-optional-locks", "--no-replace-objects", *command],
            cwd=repo,
            stdin=subprocess.DEVNULL,
        )
        .decode()
        .strip()
    )


def oid(value: str) -> bool:
    return bool(re.fullmatch("[0-9a-f]{40}", value))


def archive(folder: Path, expected: str) -> tuple[Item, str]:
    proof = folder / "verified.json"
    require(sha(proof) == expected, "wrong archive receipt")
    meta = read(proof)
    index, bundle = folder / "inventory.json", folder / "recovery.bundle"
    require(sha(index) == meta["inventory"] and sha(bundle) == meta["bundle"], "archive drift")
    inv = read(index)
    store = folder / "verify.git"
    listing = git(store, "bundle", "list-heads", str(bundle.resolve()))
    contents = {line.split()[1]: line.split()[0] for line in listing.splitlines()}
    require(
        len(contents) == len(listing.splitlines()) == meta["verified"]
        and contents == inv["refs"]
        and not inv["unresolved"],
        "incomplete archive",
    )
    require(not (store / "objects/info/alternates").exists(), "dependent restore")
    restored = git(store, "for-each-ref", "--format=%(objectname) %(refname)")
    require(
        {line.split()[1]: line.split()[0] for line in restored.splitlines()} == contents,
        "wrong restore",
    )
    git(store, "fsck", "--strict", "--full", "--no-dangling")
    return inv, meta["bundle"]


def campaigns(root: Path, inv: Item) -> dict[str, list[str]]:
    """Compare every witnessed checkpoint. Later appends do not rewrite history."""
    by_subject: dict[str, set[str]] = defaultdict(set)
    seq: dict[str, int] = defaultdict(int)
    for record in inv["checkpoints"]:
        name, head = record["id"], record["head"]
        require(re.fullmatch("[a-z0-9][a-z0-9-]*", name) is not None and oid(head), "bad campaign")
        seq[name] += 1
        require(record["sequence"] == seq[name], "missing checkpoint")
        path = root / name / f"{seq[name]:08d}" / "record.json"
        require(
            path.resolve().is_relative_to(root.resolve()) and sha(path) == record["record_digest"],
            "checkpoint drift",
        )
        data = read(path)
        require(
            data["sha256"] == record["sha256"]
            and data["sequence"] == seq[name]
            and all(
                data["entry"][k] == record[k]
                for k in ("id", "head", "base", "branch", "stage", "utc")
            )
            and inv["refs"]["refs/heads/recorded/" + head] == head,
            "checkpoint substitution",
        )
        by_subject[head].add(name)
        by_subject[record["branch"]].add(name)
    return {k: sorted(v) for k, v in by_subject.items()}


def classify(
    *,
    name: str,
    remote: bool,
    integrated: bool,
    protected: bool,
    occupied: bool,
    prs: list[Item],
    note: Item,
    recovery: bool,
) -> tuple[str, str]:
    """Only known, retired upstream work with exact ancestry can be nominated."""
    label = note.get("class", UNKNOWN)
    require(label in LABELS, "bad class")
    if integrated:
        label = INTEGRATED
    active = any(p["state"] != "closed" for p in prs)
    reviewed = bool(prs) and all(p["state"] == "closed" for p in prs)
    eligible = (
        integrated
        and remote
        and reviewed
        and not active
        and name != "main"
        and protected is False
        and not occupied
        and recovery
        and label == INTEGRATED
        and not note
        and name.startswith("codex/")
    )
    return label, PROPOSE if eligible else HOLD


REPOSITORY = "mthiessmeier/pacd-simulation"


def pull_bindings(
    remote: dict[str, str], pulls: list[Item]
) -> tuple[dict[tuple[str, str], list[Item]], dict[str, list[int]]]:
    """Use repository, branch name and observed tip. Keep open stack bases."""
    seen: set[int] = set()
    related: dict[tuple[str, str], list[Item]] = defaultdict(list)
    active: dict[str, list[int]] = defaultdict(list)
    for pr in pulls:
        n = pr.get("number", 0)
        require(
            type(n) is int
            and n > 0
            and n not in seen
            and pr.get("state") in ("open", "closed")
            and all(
                type(pr.get(k)) is str and pr[k].strip() and pr[k] == pr[k].strip()
                for k in ("head", "base", "sha", "repository")
            )
            and oid(pr["sha"])
            and remote.get(f"refs/pull/{n}/head") == pr["sha"],
            "invalid PR identity",
        )
        seen.add(n)
        if pr["state"] == "open":
            active[pr["base"]].append(n)
        if pr["repository"] != REPOSITORY:
            continue
        if pr["state"] == "open":
            require(remote.get("refs/heads/" + pr["head"]) == pr["sha"], "stale open PR")
            active[pr["head"]].append(n)
        related[pr["head"], pr["sha"]].append(pr)
    require(
        seen
        == {
            int(k.split("/")[2])
            for k in remote
            if k.endswith("/head") and k.startswith("refs/pull/")
        },
        "incomplete PR roster",
    )
    return related, active


def dependency_holds(inv: Item, notes: Item, pulls: list[Item]) -> dict[str, set[str]]:
    """Resolve reviewed dependencies even when the dependent has no open PR."""
    aliases: dict[str | int, set[str]] = defaultdict(set)
    for kind, scope in (("remote", "origin"), ("local", "local")):
        for ref in inv[kind]:
            if ref.startswith("refs/heads/"):
                name = ref[11:]
                for key in (name, ref, f"refs/heads/{scope}/heads/{name}"):
                    aliases[key].add(name)
                if kind == "remote":
                    aliases["refs/remotes/origin/" + name].add(name)
    for pr in pulls:
        if pr["repository"] == REPOSITORY and "refs/heads/" + pr["head"] in inv["remote"]:
            aliases[pr["number"]].add(pr["head"])
    holds: dict[str, set[str]] = defaultdict(set)
    for dependent, note in notes.items():
        deps = note.get("dependencies")
        require(
            type(deps) is list and (note.get("class") != DEPENDENT or bool(deps)),
            "missing assessment dependencies",
        )
        for dependency in deps:
            require(
                type(dependency) in (str, int) and len(aliases[dependency]) == 1,
                "unknown or ambiguous assessment dependency",
            )
            (name,) = aliases[dependency]
            holds[name].add(dependent)
    return holds


def report(folder: Path, expected: str, registry: Path, inputs: Path, input_digest: str) -> Item:
    inv, bundle = archive(folder, expected)
    repo = folder / "verify.git"
    index = campaigns(registry, inv)
    require(sha(inputs) == input_digest, "observation drift")
    observations = read(inputs)
    main = inv["remote"]["refs/heads/main"]
    require(main == observations["main"] and oid(main), "stale main")
    heads = {r[11:]: h for r, h in inv["remote"].items() if r.startswith("refs/heads/")}
    protections = observations["protection"]
    require(
        {p["name"]: p["head"] for p in protections} == heads
        and len(protections) == len(heads)
        and all(type(p["protected"]) is bool for p in protections),
        "wrong branch inventory",
    )
    flags = {p["name"]: p["protected"] for p in protections}
    related, active = pull_bindings(inv["remote"], observations["pulls"])
    ancestors = set(git(repo, "rev-list", main).splitlines())
    trees: dict[str, str] = {}
    for line in git(repo, "log", "--all", "--format=%H %T").splitlines():
        head, tree = line.split()
        trees[head] = tree
    named = {w.get("branch"): w for w in inv["worktrees"] if w.get("branch")}
    held = {
        w["HEAD"]
        for w in inv["worktrees"]
        if w.get("unavailable")
        or w.get("changes")
        or w.get("unfinished")
        or "locked" in w
        or "prunable" in w
    }
    notes = observations["assessments"]
    required_by = dependency_holds(inv, notes, observations["pulls"])
    branches = []
    for kind in ("remote", "local"):
        for ref, head in sorted(inv[kind].items()):
            if not ref.startswith("refs/heads/"):
                continue
            name = ref[11:]
            require(oid(head) and head in trees, "missing branch object")
            upstream = kind == "remote"
            key = "refs/heads/" + ("origin" if upstream else "local") + "/heads/" + name
            require(inv["refs"][key] == head, "unrecoverable branch")
            note = notes.get(key, {})
            require(
                key not in notes or (note.get("head") == head and bool(note.get("residual"))),
                "stale review",
            )
            reached = head in ancestors
            patch = [] if reached else git(repo, "cherry", main, head).splitlines()
            prs = related[name, head]
            occupied = bool(active[name] or required_by[name] or head in held or ref in named)
            protected = flags[name] if upstream else True
            label, action = classify(
                name=name,
                remote=upstream,
                integrated=reached,
                protected=protected,
                occupied=occupied,
                prs=prs,
                note=note,
                recovery=True,
            )
            branches.append(
                dict(
                    scope=kind,
                    branch=name,
                    head=head,
                    tree=trees[head],
                    classification=label,
                    pull_requests=[p["number"] for p in prs],
                    open_dependencies=sorted(set(active[name])),
                    required_by=sorted(required_by[name]),
                    campaigns=sorted(set(index.get(head, []) + index.get(name, []))),
                    main_ancestor=reached,
                    tree_equal=trees[head] == trees[main],
                    patch_equivalent=[p[2:] for p in patch if p.startswith("- ")],
                    unmatched_patches=[p[2:] for p in patch if p.startswith("+ ")],
                    occupied=occupied,
                    protected=protected if upstream else None,
                    recovery=key,
                    dependencies=note.get("dependencies", []),
                    unique=note.get("residual", "None outside main" if reached else "Unresolved"),
                    recommendation=action,
                )
            )
    require(set(notes) <= {b["recovery"] for b in branches}, "unmatched assessment")
    require(sha(inputs) == input_digest, "changed observations")
    return dict(
        version=2,
        observed=inv["start"],
        main=main,
        authority=False,
        archive=bundle,
        receipt=expected,
        observations_sha256=sha(inputs),
        branches=branches,
        checkpoints=len(inv["checkpoints"]),
        worktrees=len(inv["worktrees"]),
        cleanup=[b for b in branches if b["recommendation"] == PROPOSE],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--receipt-sha256", required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--observations", type=Path, required=True)
    parser.add_argument("--observations-sha256", required=True)
    args = parser.parse_args()
    result = report(
        args.archive,
        args.receipt_sha256,
        args.registry,
        args.observations,
        args.observations_sha256,
    )
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
