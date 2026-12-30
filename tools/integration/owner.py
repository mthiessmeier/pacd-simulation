"""Read-only audit of separately signed owner decisions for the two historical PRs.

Nothing from this module can become a challenge, permit, check or dispatch.
A matching archive still requires independent live verification under custody.
"""

from __future__ import annotations

import hashlib
import unicodedata
from datetime import datetime

from .attest import canonical
from .bootstrap import _deployment, _document, _receipt, custody
from .continuity import continuity
from .inspection import EARLY, OWNER_REFS
from .personal import protected_rules, require_review
from .rules import MAIN, OWNER, REPOSITORY, REPOSITORY_ID, Object, number, require
from .scope import POLICY, POLICY_HASH, digest, oid, sha
from .trust import TECHNICAL, Trust, fields, instant, same, stamp, wire
from .validation import (
    _base_collection,
    _collection,
    _detail,
    _read,
    _verify_validation,
    validation_scope,
)
from .verify import _attachment, hosted

_MATTERS = {
    50: {"governance": "adopt-governance-and-trust", "workflow": "adopt-pinned-workflow"},
    51: {
        "routine": "routine-engineering-only",
        "retired": "retain-retired-history-only",
        "archive": "adjudicate-engineering-note-only",
    },
}
_IDENTITIES = ("base", "head", "base_tree", "head_tree", "integration_tree", "parents")


def _git_id(kind: str, raw: bytes) -> str:
    return hashlib.sha1(f"{kind} {len(raw)}\0".encode() + raw).hexdigest()


def _tree_id(paths: Object) -> str:
    """Reconstruct the Git tree from the entire retained regular-file inventory."""
    root: Object = {}
    for path, entry in paths.items():
        node = root
        *parents, name = path.split("/")
        for part in parents:
            node = node.setdefault(part, {})
            require(type(node) is dict, "file and directory share a name")
        require(name not in node, "ambiguous tree name")
        node[name] = entry

    def encode(node: Object) -> str:
        records = {}
        for name, value in node.items():
            directory = type(value) is dict
            mode, identity = ("40000", encode(value)) if directory else value
            # Git sorts a directory as though its name ended with a slash.
            key = name.encode() + (b"/" if directory else b"")
            records[key] = f"{mode} {name}\0".encode() + bytes.fromhex(identity)
        return _git_id("tree", b"".join(records[k] for k in sorted(records)))

    return encode(root)


def _modules(paths: Object, tests: Object) -> None:
    expected = {
        p
        for p in paths
        if p.startswith("tests/")
        and p.endswith(".py")
        and (p.split("/")[-1].startswith("test_") or p.endswith("_test.py"))
    }
    require(bool(expected) and tests.keys() == expected, "incomplete module inventory")
    for path, module in tests.items():
        fields(module, "blob", "functions")
        names = module["functions"]
        require(
            module["blob"] == paths[path][1]
            and type(names) is list
            and bool(names)
            and all(type(n) is str and n.startswith("test_") for n in names)
            and len(set(names)) == len(names),
            "wrong test module",
        )


def _history(trust: Trust, data: Object, scope: Object) -> None:
    """Cross-check the two retained Git manifests and the ordered version history."""
    prior = _document(trust, scope["base_inputs"])
    inventory = fields(
        scope["inventory"],
        "tests",
        "criteria",
        "sources",
        "lock",
        "project",
        "python",
        "packages",
        "inputs",
        "line_counts",
    )
    current = _document(trust, inventory["inputs"])
    for paths, tree in ((prior, data["base_tree"]), (current, data["head_tree"])):
        aliases = {unicodedata.normalize("NFKC", p).casefold().rstrip(" .") for p in paths}
        require(len(aliases) == len(paths), "ambiguous file inventory")
        for path, entry in paths.items():
            require(
                type(entry) is list
                and len(entry) == 2
                and entry[0] == "100644"
                and oid(entry[1])
                and "\0" not in path
                and not ({"", ".", ".."} & set(path.split("/")))
                and "\\" not in path,
                "ambiguous Git entry",
            )
        same(_tree_id(paths), tree, "Git inventory differs from the reviewed tree")
        same(
            [p for p in paths if p.casefold().startswith(".github/workflows/")],
            [POLICY["workflow"]],
            "unexpected workflow",
        )
    _modules(prior, scope["base_tests"])
    _modules(current, inventory["tests"])
    same(sorted(inventory["line_counts"]), sorted(current), "incomplete source inventory")
    same(
        {p: v["blob"] for p, v in inventory["sources"].items()},
        {p: entry[1] for p, entry in current.items() if p.startswith("src/") and p.endswith(".py")},
        "package source drift",
    )
    criteria = POLICY["criterion_integrity"]
    latest = criteria["versions"][-1]
    same(
        inventory["criteria"],
        dict(
            version=latest["version"],
            criteria=latest["criteria"],
            accepted=latest["accepted"],
            state=latest["state"],
            source=criteria["source"],
            approval=digest(latest),
        ),
        "unapproved requirements state",
    )

    path = POLICY["workflow"]
    old = POLICY["workflow_predecessor"]
    active = POLICY["workflow_sha256"]
    same(current[path][1], _git_id("blob", _read(trust, active)), "workflow bytes changed")
    adoption = data["number"] == 50
    if adoption:
        require(data["base"] == old["base"], "wrong transition base")
        same(
            prior[path][1], _git_id("blob", _read(trust, old["sha256"])), "wrong predecessor bytes"
        )
        same(
            _document(trust, scope["workflow"]),
            dict(
                base=data["base"],
                head=data["head"],
                change=old["merge"],
                workflow=path,
                predecessor=old["sha256"],
                proposed=active,
                policy=POLICY_HASH,
                owner_disposition_required=True,
                authority_granted=False,
            ),
            "wrong workflow transition",
        )
    else:
        require(data["base"] != old["base"] and prior[path] == current[path], "unadopted workflow")
        same(
            _document(trust, scope["workflow"]),
            dict(main=data["base"], path=path, sha256=active),
            "wrong main workflow",
        )

    same(scope["early_history"], EARLY[data["number"]], "unreviewed historical prefix")
    sides = scope["side_images"]
    require(type(sides) is dict, "invalid side history")
    pending = sides.copy()
    touched: set[str] = set()
    changes = scope["changes"]
    require(type(changes) is list and bool(changes), "empty change history")
    workflow = []
    commits: dict[str, tuple[str, str]] = {}
    previous = last = ""
    for change in changes:
        fields(
            change, "commit", "commit_sha256", "tree", "path", "mode", "before", "after", "sha256"
        )
        commit, name = change["commit"], change["path"]
        if commit != previous:
            if previous:
                files = prior
                if previous in pending:
                    require(not adoption, "unexpected governance side history")
                    files = _document(trust, pending.pop(previous))
                    require(
                        files != prior and all(files.get(p) == prior[p] for p in touched),
                        "inconsistent feature projection",
                    )
                same(_tree_id(files), commits[previous][0], "wrong intermediate tree")
            require(
                oid(commit) and commit != data["base"] and commit not in commits,
                "invalid commit order",
            )
            previous, last = commit, ""
            commits[commit] = (change["tree"], change["commit_sha256"])
        require(
            oid(change["tree"])
            and sha(change["commit_sha256"])
            and sha(change["sha256"])
            and commits[commit] == (change["tree"], change["commit_sha256"])
            and name in current
            and name > last
            and change["mode"] == "100644"
            and oid(change["after"])
            and change["after"] != change["before"]
            and change["before"] == prior.get(name, [None, None])[1],
            "inconsistent historical version",
        )
        same(
            _git_id("blob", _read(trust, change["sha256"])),
            change["after"],
            "substituted historical blob",
        )
        if name == path:
            workflow.append([commit, change["sha256"]])
        if adoption:
            require(
                name in (path, "README.md", "AGENTS.md")
                or name.startswith(("docs/", "status/", "tests/unit/", "tools/")),
                "unrelated governance change",
            )
        else:
            require(
                name in ("README.md", "docs/CAMPAIGN_INDEX.md")
                or name.startswith(
                    (
                        "src/pacd_sim/",
                        "tests/",
                        "configs/",
                        "docs/work_orders/",
                        "docs/examples/",
                        "status/",
                    )
                )
                and not name.startswith(
                    (
                        "tests/unit/test_integration_",
                        "tests/unit/integration_",
                        "docs/work_orders/check_reconciliation.",
                        "status/owner_",
                    )
                ),
                "reserved engineering change",
            )
        touched.add(name)
        last = name
        prior[name] = [change["mode"], change["after"]]
    same(workflow, [[old["merge"], active]] if adoption else [], "wrong workflow history")
    require(
        previous == data["head"] and commits[previous][0] == data["head_tree"],
        "history does not reach head",
    )
    require(not pending, "unused side history")
    same(prior, current, "incomplete cumulative change")


def _subject(trust: Trust, key: str, now: datetime) -> tuple[Object, tuple[str, ...]]:
    spec = trust.config()
    require("personal" in spec, "protected personal enrollment required")
    _deployment(trust, spec["deployment"], spec)
    data = fields(
        _document(trust, key),
        "repository",
        "repository_id",
        "head_repository_id",
        "base_ref",
        "head_ref",
        "number",
        *_IDENTITIES,
        "merge_commit",
        "preview",
        "merge_base",
        "reviewer",
        "reviewed",
        "review_id",
        "review_state",
        "review_dismissed",
        "last_push_approved",
        "author",
        "pusher",
        "review_origin",
        "opened",
        "state",
        "draft",
        "blockers",
        "unresolved",
        "main_protected",
        "mergeable",
        "permissions",
        "hosted",
        "base_collection",
        "custody",
        "rulesets",
        "effective",
        "automation",
        "continuity",
        "scope",
        "challenge",
    )
    n = data["number"]
    require(number(n) and n in OWNER_REFS, "not an owner-reserved PR")
    base, head = data["base"], data["head"]
    required = dict(
        repository=REPOSITORY,
        repository_id=REPOSITORY_ID,
        head_repository_id=REPOSITORY_ID,
        base_ref=MAIN,
        head_ref=OWNER_REFS[n],
        state="open",
        draft=False,
        main_protected=True,
        mergeable=True,
        blockers=[],
        unresolved=[],
        author=OWNER,
        reviewed=head,
        review_state="APPROVED",
        review_dismissed=False,
        last_push_approved=True,
    )
    same({k: data[k] for k in required}, required, "ineligible owner candidate")
    require(data["pusher"] in (OWNER, spec["people"]["developer"]), "unknown pusher")
    require_review(trust, data)
    identities = [base, head, data["head_tree"], data["base_tree"], data["merge_commit"]]
    require(
        all(oid(x) for x in identities)
        and len(set(identities)) == len(identities)
        and data["merge_base"] == base
        and data["parents"] == [base, head]
        and data["head_tree"] == data["integration_tree"],
        "stale base or wrong integration identity",
    )
    if n == 50:
        same(
            [head, data["head_tree"]],
            [spec["deployment"]["revision"], spec["deployment"]["tree"]],
            "different proposed deployment",
        )
    preview = _read(trust, data["preview"])
    header = preview.split(b"\n\n", 1)[0].splitlines()
    require(
        _git_id("commit", preview) == data["merge_commit"]
        and [s[7:].decode() for s in header if s.startswith(b"parent ")] == [base, head]
        and [s[5:].decode() for s in header if s.startswith(b"tree ")]
        == [data["integration_tree"]],
        "wrong prospective merge",
    )
    hosted(
        data["hosted"], event="pull_request", head=head, base=base, tree=data["integration_tree"]
    )
    same(data["hosted"]["tested"], data["merge_commit"], "untested preview")
    protected_rules(spec, data["rulesets"], data["effective"])
    same(data["custody"], custody(spec), "unsafe custody")
    same(
        data["permissions"],
        dict(
            developer=dict(admin=False, bypass=False, rules=False, merge=False),
            verifier=dict(
                metadata="read",
                contents="read",
                checks="write",
                pull_requests="read",
                actions="read",
            ),
            executor=dict(metadata="read", contents="write", pull_requests="read"),
            repository_ids=[REPOSITORY_ID],
            short_lived=True,
            isolated=True,
        ),
        "unsafe permissions",
    )
    same(
        data["automation"],
        dict(
            paused=True,
            revoked=True,
            drained=True,
            outstanding=[],
            prior_checks=[],
            uncertain_effects=[],
            reconciled=True,
        ),
        "automatic authority still outstanding",
    )

    challenge = fields(
        data["challenge"], "nonce", "issued", "epoch", "mode", "number", "base", "head"
    )
    issued = instant(challenge["issued"])
    same(
        [challenge[k] for k in ("epoch", "mode", "number", "base", "head")],
        [spec["epoch"], "owner-preflight", n, base, head],
        "wrong owner challenge",
    )
    require(
        sha(challenge["nonce"])
        and instant(data["opened"]) <= issued
        and instant(spec["activated_after"]) <= issued
        and 0 <= (now - issued).total_seconds() < POLICY["maximum_receipt_seconds"],
        "stale owner challenge",
    )
    scope = fields(
        _document(trust, data["scope"]),
        *_IDENTITIES,
        "policy",
        "lane",
        "changes",
        "early_history",
        "side_images",
        "inventory",
        "base_inputs",
        "base_tests",
        "workflow",
    )
    lane = "owner-governance" if n == 50 else "owner-engineering"
    same(
        [scope[k] for k in (*_IDENTITIES, "policy", "lane")],
        [*(data[k] for k in _IDENTITIES), POLICY_HASH, lane],
        "wrong owner scope",
    )
    # Measure initial scheduling at the challenge. Independent live re-reads
    # are due again after validation, inside the much shorter decision window.
    continuity(trust, data["continuity"], stage=f"owner-{n}", main=base, target=head, now=issued)
    if n == 51:
        previous = _document(trust, data["continuity"])["post"]
        prior_runs = [_document(trust, ref) for ref in previous]
        require(
            data["review_id"] not in {prior["review"] for prior in prior_runs},
            "reused prior review",
        )
        same(prior_runs[-1]["tree"], data["base_tree"], "contradictory canary tree")
        used_jobs = {job["id"] for row in prior_runs for job in row["hosted"]["jobs"]}
        require(
            data["hosted"]["run"] not in {row["hosted"]["run"] for row in prior_runs}
            and used_jobs.isdisjoint(job["id"] for job in data["hosted"]["jobs"]),
            "reused prior hosted evidence",
        )
    _history(trust, data, scope)
    legacy = _base_collection(trust, data["base_collection"], scope)
    _collection(legacy, scope["base_tests"])
    return dict(
        version=POLICY["version"],
        policy=POLICY_HASH,
        enrollment=trust.pin,
        repository=REPOSITORY,
        repository_id=REPOSITORY_ID,
        ref=MAIN,
        pr=n,
        **{k: data[k] for k in _IDENTITIES},
        tested=data["merge_commit"],
        scope=data["scope"],
        lane=lane,
        versions=len(scope["changes"]),
        inventory=scope["inventory"],
        validation_scope=validation_scope(scope["inventory"]),
        observation=key,
        challenge=challenge,
    ), tuple(legacy)


def _technical(
    trust: Trust, binding: Object, legacy: tuple[str, ...], keys: Object, now: datetime
) -> datetime:
    """Keep reserved effects explicit. Never pass these receipts to the automatic verifier."""
    controls = ("architecture", "failure", "authority") if binding["pr"] == 50 else ()
    fields(keys, *TECHNICAL, *controls, *(["archive"] if binding["pr"] == 51 else []))
    people = trust.config()["people"]
    bodies, issued = {}, {}
    for role in TECHNICAL:
        raw = _receipt(trust, keys[role])
        body = trust.receipt(
            raw,
            role,
            binding,
            now,
            maximum_age=POLICY["maximum_receipt_seconds"],
            earliest=instant(binding["challenge"]["issued"]),
        )
        issued[role] = instant(wire(raw)["payload"]["issued"])
        bodies[role] = body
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
            fields(body, "artifact", "effects", "versions", "lane", "full_history", "contract")
            effects = dict.fromkeys(POLICY["reserved_effects"], False)
            if binding["pr"] == 50:
                for name in (
                    "trust-or-architecture",
                    "integration-or-validation",
                    "standing-authority",
                ):
                    effects[name] = True
            same(
                [body["versions"], body["lane"], body["full_history"], body["effects"]],
                [binding["versions"], binding["lane"], True, effects],
                "unresolved reserved scope",
            )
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
                    reserved_effects=effects,
                ),
            )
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
                [body[k] for k in ("positive", "negative", "compatibility", "isolated", "skipped")],
                [True, True, True, True, 0],
                "incomplete independent review",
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
    require(issued["classification"] >= issued["validation"], "classification predates validation")
    _verify_validation(trust, binding, bodies, issued, legacy)
    if binding["pr"] == 51:
        # Neither a general compatibility review nor the retired workflow
        # disposition resolves the two original history refusals.
        raw = _receipt(trust, keys["archive"])
        archival = trust.receipt(
            raw,
            "compatibility",
            dict(
                action="review-archived-note",
                subject=digest(binding),
                validation=keys["validation"],
                compatibility=keys["compatibility"],
            ),
            now,
            maximum_age=POLICY["maximum_receipt_seconds"],
            earliest=max(issued.values()),
        )
        same(
            archival,
            dict(
                revisions=list(EARLY[51])[:2],
                decisions="22453a03ec36a3742d078156233a3be3c9d2a556724d23fc94c14167d3799ba8",
                additional_note="ad123add6cabff7f6ea2ed87a4383c385ed3222c2c4902de17110d07ec25d020",
                original_refusal="unreviewed historical decision log",
                retained=True,
                changed_decisions=[],
                recheck="pass",
            ),
            "unresolved historical refusal",
        )
        issued["archive"] = instant(wire(raw)["payload"]["issued"])
    for role in controls:
        raw = _receipt(trust, keys[role])
        body = trust.receipt(
            raw,
            role,
            binding,
            now,
            maximum_age=POLICY["maximum_receipt_seconds"],
            earliest=issued["validation"],
        )
        fields(body, "review")
        report = _document(trust, body["review"])
        same(
            report,
            dict(
                role=role,
                principal=people[role],
                subject=digest(binding),
                history=binding["scope"],
                validation=keys["validation"],
                independent=True,
                unresolved=[],
                skipped=[],
                disposition="pass",
                counterexample=report["counterexample"],
                consequence=report["consequence"],
            ),
            "incomplete independent control review",
        )
        for name in ("counterexample", "consequence"):
            _detail(report[name])
        issued[role] = instant(wire(raw)["payload"]["issued"])
    return max(issued.values())


def preflight(trust: Trust, request: Object, now: datetime) -> Object:
    """Rehash and replay private observations. Freshness cannot establish live state."""
    stamp(now)
    request = fields(wire(canonical(request)), "observation", "receipts", "decisions")
    binding, legacy = _subject(trust, request["observation"], now)
    receipts = request["receipts"]
    earliest = _technical(trust, binding, legacy, receipts, now)
    matters = _MATTERS[binding["pr"]]
    decisions = fields(request["decisions"], *matters)
    people = trust.config()["people"]
    limit = POLICY["maximum_live_seconds"]
    initial = _document(trust, _document(trust, binding["observation"])["continuity"])
    for matter, decision in matters.items():
        subject = dict(
            action="owner-preflight", matter=matter, subject=digest(binding), receipts=receipts
        )
        for role, key in fields(decisions[matter], "administration", "recovery").items():
            raw = _receipt(trust, key)
            body = trust.receipt(raw, role, subject, now, maximum_age=limit, earliest=earliest)
            fields(body, "decision", "readback", "observed_at", "continuity")
            same(
                _document(trust, body["continuity"]),
                dict(initial, observed_at=body["observed_at"]),
                "coordination changed during validation",
            )
            observed = instant(body["observed_at"])
            require(
                body["decision"] == decision
                and instant(initial["observed_at"]) < observed
                and earliest < observed <= instant(wire(raw)["payload"]["issued"])
                and (now - observed).total_seconds() < limit,
                "stale or incomplete owner decision",
            )
            _attachment(
                trust,
                body["readback"],
                dict(
                    **subject,
                    role=role,
                    principal=people[role],
                    observed_at=body["observed_at"],
                    observation=binding["observation"],
                    continuity=body["continuity"],
                ),
            )
    return dict(
        mode="offline",
        action="owner-preflight",
        pr=binding["pr"],
        subject=digest(binding),
        authority_granted=False,
        retry=False,
        outstanding=[
            "live-git-and-github",
            "independent-review-and-custody",
            "live-evidence-check",
            *(["independent-historical-recheck"] if binding["pr"] == 51 else []),
            "one-time-owner-reservation",
            "post-merge-verification",
        ],
    )
