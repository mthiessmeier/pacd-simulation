"""Validate the canonical evidence packet behind PACD evidence and authorization.

This is a verifier, never a signing service. The caller must obtain live data
directly from protected sources and serialize publication through the journal.
"""

from __future__ import annotations

import hashlib
from datetime import datetime

from .bootstrap import custody
from .rules import ACTIONS, HOSTED, MAIN, REPOSITORY, REPOSITORY_ID, Object, number, require
from .scope import POLICY, POLICY_HASH, Git, digest, oid, route, sha
from .scope import inspect_change as inspect_change
from .trust import TECHNICAL, Trust, fields, instant, rehash, same, wire
from .validation import base_nodes, validation_scope, verify_validation


def hosted(run: Object, *, event: str, head: str, tree: str, base: str) -> None:
    """Check the entire trusted run, including integration checkout and job identities."""
    fields(
        run,
        "workflow",
        "workflow_sha256",
        "event",
        "run",
        "attempt",
        "jobs",
        "head",
        "base",
        "tree",
        "status",
        "conclusion",
        "tested",
        "app",
        "repository_id",
    )
    require(
        number(run["run"])
        and number(run["attempt"])
        and run["event"] == event
        and run["app"] == ACTIONS
        and run["repository_id"] == REPOSITORY_ID
        and run["workflow"] == POLICY["workflow"]
        and run["workflow_sha256"] == POLICY["workflow_sha256"]
        and run["status"] == "completed"
        and run["conclusion"] == "success",
        "untrusted or unsuccessful hosted run",
    )
    require(
        run["head"] == head and run["tree"] == tree and run["base"] == base and oid(run["tested"]),
        "hosted tree drift",
    )
    if event == "push":
        require(run["tested"] == head, "wrong post-merge run")
    else:
        require(
            event == "pull_request" and run["tested"] not in (base, head), "missing tested merge"
        )
    jobs = run["jobs"]
    require(type(jobs) is list and len(jobs) == len(HOSTED), "missing or duplicated job")
    names = set()
    ids = set()
    for job in jobs:
        fields(job, "id", "name", "app", "run", "attempt", "head", "conclusion", "status", "skips")
        require(
            number(job["id"])
            and job["name"] in HOSTED
            and job["app"] == ACTIONS
            and job["head"] == head
            and job["status"] == "completed"
            and job["conclusion"] == "success",
            "untrusted check",
        )
        same(
            [job["run"], job["attempt"], job["skips"]],
            [run["run"], run["attempt"], 0],
            "stale or skipped job",
        )
        ids.add(job["id"])
        names.add(job["name"])
    require(names == set(HOSTED) and len(ids) == len(HOSTED), "ambiguous hosted checks")


def trusted_reader(trust: Trust, git: Git) -> None:
    spec = trust.config()
    require(
        git.binary.is_absolute()
        and git.binary.resolve(strict=True) == git.binary
        and hashlib.sha256(git.binary.read_bytes()).hexdigest() == spec["git"],
        "untrusted Git executable",
    )


def subject(trust: Trust, git: Git, observation: Object, challenge: Object) -> Object:
    """Reconstruct state. Never copy scope, test identities or policy from a receipt."""
    trusted_reader(trust, git)
    spec = trust.config()
    same(
        [observation[k] for k in ("number", "head", "base")],
        [challenge[k] for k in ("number", "head", "base")],
        "challenge no longer current",
    )
    scope = inspect_change(git, observation["base"], observation["head"], pin=spec["policy"])
    binding = replay_subject(trust, observation, challenge, scope)
    data = observation
    preview = git.read("cat-file", "commit", data["merge_commit"]).split(b"\n\n", 1)[0].decode()
    require(
        [x[7:] for x in preview.splitlines() if x.startswith("parent ")] == scope["parents"]
        and [x[5:] for x in preview.splitlines() if x.startswith("tree ")] == [scope["head_tree"]],
        "wrong preview object",
    )
    return binding


def _archived_scope(scope: Object) -> None:
    """Reject inconsistent retained metadata. Live verification still reads every Git object."""
    fields(
        scope,
        "base",
        "head",
        "base_tree",
        "head_tree",
        "integration_tree",
        "parents",
        "lane",
        "policy",
        "changes",
        "inventory",
    )
    changes = scope["changes"]
    require(
        scope["policy"] == POLICY_HASH
        and scope["lane"] in POLICY["allowed_lanes"]
        and all(oid(scope[k]) for k in ("base", "head", "base_tree", "head_tree"))
        and scope["base"] != scope["head"]
        and scope["head_tree"] != scope["base_tree"]
        and scope["integration_tree"] == scope["head_tree"]
        and scope["parents"] == [scope["base"], scope["head"]]
        and type(changes) is list
        and 0 < len(changes) <= POLICY["maximum_changed_versions"],
        "invalid archived scope",
    )
    commits: dict[str, tuple[str, str]] = {}
    blobs: dict[str, str] = {}
    prior = last_path = ""
    for item in changes:
        fields(item, "commit", "commit_sha256", "tree", "path", "mode", "before", "after", "sha256")
        commit, path = item["commit"], item["path"]
        require(
            oid(commit)
            and commit != scope["base"]
            and oid(item["tree"])
            and sha(item["commit_sha256"])
            and sha(item["sha256"])
            and type(path) is str
            and len(path) <= 160
            and route(path) == scope["lane"]
            and item["mode"] == "100644"
            and oid(item["after"])
            and item["before"] == blobs.get(path)
            and item["after"] != item["before"],
            "invalid archived version",
        )
        if commit != prior:
            require(commit not in commits, "noncontiguous commit")
            commits[commit] = item["tree"], item["commit_sha256"]
            prior, last_path = commit, ""
        require(
            path > last_path and commits[commit] == (item["tree"], item["commit_sha256"]),
            "inconsistent archived commit",
        )
        last_path = path
        blobs[path] = item["after"]
    require(
        len(commits) <= POLICY["maximum_commits"]
        and prior == scope["head"]
        and commits[prior][0] == scope["head_tree"],
        "archived range mismatch",
    )
    for path, blob in blobs.items():
        require(path in scope["inventory"]["line_counts"], "missing change in archived inventory")
        if scope["lane"] != "diagnostic-guide":
            group = "tests" if scope["lane"] == "additive-regression" else "sources"
            same(scope["inventory"][group][path]["blob"], blob, "wrong archived blob")


def replay_subject(trust: Trust, observation: Object, challenge: Object, scope: Object) -> Object:
    """Reproduce a witnessed decision without accessing live services or executing a checkout."""
    spec = trust.config()
    fields(challenge, "nonce", "issued", "epoch", "mode", "number", "head", "base")
    same(challenge["epoch"], spec["epoch"], "revoked epoch")
    require(
        sha(challenge["nonce"]) and challenge["mode"] in {"canary", "routine"}, "invalid challenge"
    )
    fields(
        observation,
        "repository",
        "repository_id",
        "number",
        "head_repository_id",
        "base_ref",
        "base_collection",
        "custody",
        "head",
        "base",
        "head_tree",
        "base_tree",
        "integration_tree",
        "parents",
        "merge_commit",
        "reviewer",
        "reviewed",
        "review_id",
        "review_state",
        "review_dismissed",
        "last_push_approved",
        "author",
        "pusher",
        "opened",
        "state",
        "draft",
        "blockers",
        "unresolved",
        "main_protected",
        "hosted",
        "permissions",
        "mergeable",
    )
    data = observation
    same(
        [
            data[k]
            for k in [
                "repository",
                "repository_id",
                "head_repository_id",
                "base_ref",
                "state",
                "draft",
                "main_protected",
                "mergeable",
                "blockers",
                "unresolved",
            ]
        ],
        [REPOSITORY, REPOSITORY_ID, REPOSITORY_ID, MAIN, "open", False, True, True, [], []],
        "ineligible pull request",
    )
    number_pr = data["number"]
    require(
        number(number_pr)
        and number_pr >= spec["first_pr"]
        and instant(spec["activated_after"])
        < instant(data["opened"])
        <= instant(challenge["issued"]),
        "historical or invalid pull request",
    )
    same(
        [challenge[k] for k in ("number", "head", "base")],
        [data[k] for k in ("number", "head", "base")],
        "challenge no longer current",
    )
    people = spec["people"]
    require(
        all(number(data[k]) for k in ("author", "pusher", "reviewer"))
        and data["author"] == data["pusher"] == people["developer"]
        and data["review_state"] == "APPROVED"
        and data["review_dismissed"] is False
        and data["last_push_approved"] is True
        and data["reviewer"] == people["github_reviewer"]
        and number(data["review_id"])
        and data["reviewed"] == data["head"],
        "missing independent approval",
    )
    # Normalized from installation and repository readback by the separate
    # administrator. The live signed readback must bind this same observation.
    same(
        data["permissions"],
        {
            "developer": {"admin": False, "bypass": False, "rules": False, "merge": False},
            "verifier": {
                "metadata": "read",
                "contents": "read",
                "checks": "write",
                "pull_requests": "read",
                "actions": "read",
            },
            "executor": {"metadata": "read", "contents": "write", "pull_requests": "read"},
            "repository_ids": [REPOSITORY_ID],
            "short_lived": True,
            "isolated": True,
        },
        "excessive access",
    )
    same(data["custody"], custody(spec), "concurrent update or lost custody")
    _archived_scope(scope)
    for key in ("head", "base", "head_tree", "base_tree", "integration_tree", "parents"):
        same(data[key], scope[key], "unreviewed integration tree")
    base_nodes(trust, observation["base_collection"], scope)
    hosted(
        data["hosted"],
        event="pull_request",
        head=data["head"],
        tree=scope["integration_tree"],
        base=data["base"],
    )
    require(
        oid(data["merge_commit"]) and data["merge_commit"] == data["hosted"]["tested"],
        "tested merge mismatch",
    )
    if challenge["mode"] == "canary":
        require(
            scope["lane"] == "additive-regression" and len(scope["changes"]) == 1,
            "canary must be one additive test file",
        )
    return dict(
        version=POLICY["version"],
        policy=POLICY_HASH,
        enrollment=trust.pin,
        repository=REPOSITORY,
        repository_id=REPOSITORY_ID,
        ref=MAIN,
        pr=number_pr,
        base=data["base"],
        head=data["head"],
        base_tree=data["base_tree"],
        head_tree=data["head_tree"],
        tested=data["merge_commit"],
        integration_tree=scope["integration_tree"],
        parents=scope["parents"],
        scope=digest(scope),
        lane=scope["lane"],
        versions=len(scope["changes"]),
        inventory=scope["inventory"],
        validation_scope=validation_scope(scope["inventory"]),
        observation=digest(data),
        challenge=challenge,
    )


def _attachment(trust: Trust, key: str, expected: Object) -> None:
    """Bind the referenced canonical record, not just its presence, to the signed packet."""
    rehash(trust.vault, key)
    require(digest(expected) == key, "mismatched evidence attachment")


def _attachments(trust: Trust, binding: Object, bodies: Object) -> None:
    people = trust.config()["people"]
    for role, body in bodies.items():
        if role == "validation":
            continue
        header = dict(
            version=1,
            role=role,
            principal=people[role],
            subject=digest(binding),
            policy=POLICY_HASH,
        )
        if role == "classification":
            _attachment(
                trust,
                body["contract"],
                dict(
                    **header,
                    kind="reviewed-change",
                    scope=binding["scope"],
                    lane=binding["lane"],
                    versions=binding["versions"],
                    history_complete=True,
                    reserved_effects=dict.fromkeys(POLICY["reserved_effects"], False),
                ),
            )
        _attachment(
            trust,
            body["artifact"],
            dict(
                **header,
                kind="independent-review",
                disposition="pass",
                unresolved=[],
                skipped=[],
                details=digest({k: v for k, v in body.items() if k != "artifact"}),
            ),
        )


def verify_packet(trust: Trust, binding: Object, receipts: dict[str, bytes], now: datetime) -> str:
    """Check all named issuers on one exact release. No exception for a mandatory skip."""
    start = instant(binding["challenge"]["issued"])
    limit = POLICY["maximum_receipt_seconds"]
    require(0 <= (now - start).total_seconds() < limit, "expired challenge")
    fields(receipts, *TECHNICAL)
    reports = set()
    bodies = {}
    issued = {}
    for role in TECHNICAL:
        body = trust.receipt(receipts[role], role, binding, now, maximum_age=limit, earliest=start)
        bodies[role] = body
        issued[role] = instant(wire(receipts[role])["payload"]["issued"])
        if role == "validation":
            continue
        if role == "classification":
            fields(body, "artifact", "effects", "versions", "lane", "full_history", "contract")
            same(
                body["effects"],
                dict.fromkeys(POLICY["reserved_effects"], False),
                "reserved, unknown or mixed effect",
            )
            same(
                [body["versions"], body["full_history"], body["lane"]],
                [binding["versions"], True, binding["lane"]],
                "incomplete change review",
            )
            rehash(trust.vault, body["contract"])
        else:
            fields(
                body,
                "artifact",
                "positive",
                "negative",
                "compatibility",
                "isolated",
                "skipped",
                "rerun",
                "reviewed_coverage",
                "builder_claims_only",
                "unexecuted",
                "challenges",
            )
            same(
                [
                    body["positive"],
                    body["negative"],
                    body["compatibility"],
                    body["isolated"],
                    body["skipped"],
                ],
                [True, True, True, True, 0],
                "incomplete technical review",
            )
        rehash(trust.vault, body["artifact"])
        reports.add(body["artifact"])
    require(len(reports) == 3, "shared review report")
    verify_validation(trust, binding, bodies, issued)
    _attachments(trust, binding, bodies)
    return digest({r: hashlib.sha256(receipts[r]).hexdigest() for r in TECHNICAL})
