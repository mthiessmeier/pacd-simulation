"""Sealed historical handoff and separately witnessed, current scheduling.

These checks do not take ownership, write records, or grant an effect.
"""

from __future__ import annotations

from datetime import datetime

from .rules import ACTIONS, HOSTED, REPOSITORY_ID, Object, number, require
from .scope import POLICY, POLICY_HASH, digest, oid, sha
from .trust import Trust, fields, instant, same, wire
from .validation import _read


def hosted(run: Object, *, event: str, head: str, tree: str, base: str) -> None:
    """Check the entire trusted run, including integration checkout and job identities."""
    _hosted(run, REPOSITORY_ID, event=event, head=head, tree=tree, base=base)


def trial_hosted(run: Object, trial: int, *, head: str, tree: str, base: str) -> None:
    """Only the separate non-production trial can use this reader."""
    require(number(trial) and trial != REPOSITORY_ID, "invalid trial repository")
    _hosted(run, trial, event="pull_request", head=head, tree=tree, base=base)
    require(len({base, head, tree, run["tested"]}) == 4, "ambiguous trial preview")


def _hosted(run: Object, repository: int, *, event: str, head: str, tree: str, base: str) -> None:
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
        and run["repository_id"] == repository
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


def _chain(rows: list[Object]) -> None:
    require(type(rows) is list and bool(rows), "missing coordination chain")
    previous = None
    for index, row in enumerate(rows, 1):
        body = {k: v for k, v in row.items() if k != "sha256"}
        require(
            number(row["sequence"])
            and row["sequence"] == index
            and row["previous_sha256"] == previous
            and row["sha256"] == digest(body)
            and row["campaign_id"] == rows[0]["campaign_id"]
            and (index == 1 or instant(rows[index - 2]["utc"]) <= instant(row["utc"])),
            "broken coordination chain",
        )
        previous = row["sha256"]


def handoff(proof: Object) -> Object:
    """Rehash both full chains. Require an actual acknowledgement followed by closure."""
    fields(proof, "engineering", "governance")
    eng, gov = proof["engineering"], proof["governance"]
    _chain(eng)
    _chain(gov)
    release, closed = eng[-1], gov[-1]
    require(len(gov) >= 2 and release["campaign_id"] != closed["campaign_id"], "missing handoff")
    acknowledged = [row for row in gov[:-1] if row.get("status") == "pr50-handoff-acknowledged"]
    require(len(acknowledged) == 1, "ambiguous acknowledgement")
    ack = acknowledged[0]
    window = gov[ack["sequence"] - 1 :]
    require(
        release["ownership"] == "INTEGRATION_OWNERSHIP_RELEASED"
        and release["activation"] == "PR50_ACTIVATION_WINDOW_AVAILABLE"
        # The historical release predates the explicit authority flag.
        and release.get("authority_granted", False) is False
        and release.get("exclusive_control", "closed") == "closed"
        and release.get("holder") is None
        and release.get("exclusive", False) is False
        and release["release_utc"] == release["utc"]
        and release["head"] == release["pr51_head"]
        and ack["acknowledged_release_utc"] == release["utc"]
        and ack["ownership"] == "PR50"
        and ack["exclusive_control"] == "held"
        and ack.get("holder", "PR50") == "PR50"
        and ack.get("exclusive", True) is True
        and closed["status"] == "delivered-stage-one"
        and closed["ownership"] == "NONE"
        and closed.get("holder") is None
        and closed.get("exclusive", False) is False
        and closed["exclusive_control"] == "closed"
        and closed["integration_suspended"] is True
        and instant(release["utc"]) <= instant(ack["utc"]) < instant(closed["utc"]),
        "incomplete release or closure",
    )
    # The retained handoff relinquished control before the closing checkpoint.
    # No resumption or transfer of ownership is valid inside this window.
    for row in window[1:-1]:
        require(
            row.get("status") == "pr50-suspended-no-administration"
            and row.get("ownership") == "NONE"
            and row.get("holder") is None
            and row.get("exclusive", False) is False
            and row.get("exclusive_control") == "relinquishing-on-close"
            and row.get("registry_tip") == ack["registry_tip"]
            and row.get("acknowledged_release_utc") == release["utc"],
            "inconsistent intervening handoff",
        )
    for row in window:
        require(
            row.get("acknowledged_release_digest") == release["sha256"]
            and row.get("acknowledged_release_utc", release["utc"]) == release["utc"]
            and row.get("pr51_observed_tip") == release["registry_tip"]
            and row.get("pr51_record_chain_complete") is True
            and row.get("head") == release["pr50_head"]
            and row.get("authority_granted") is False,
            "wrong handoff acknowledgement",
        )
    for row in (release, *window):
        require(
            sha(row.get("registry_tip"))
            and row.get("registry_checkpoint_digest") == row["registry_tip"]
            and row.get("integration_operations") == []
            and row.get("main") == POLICY["workflow_predecessor"]["base"]
            and row.get("public_main", row["main"]) == row["main"]
            and row.get("pr51_head") == "a96ebacb82d91dad9cb783e33e5537635344aa45"
            and row.get("pr50_head") == "227ab8d399f9104bcbf5ff0ce8ba52faee1242c3",
            "unverified historical checkpoint",
        )
    return dict(
        handoff=digest(proof),
        released=release["sha256"],
        closed=closed["sha256"],
        registries=[release["registry_tip"], closed["registry_tip"]],
        closed_at=closed["utc"],
    )


def _authorized_adoption(trust: Trust, record: Object, observed: datetime) -> set[str]:
    """Replay the complete owner packet at its original decision time without granting authority."""
    # The owner verifier calls continuity for its initial scheduling snapshot.
    # Only owner-50 has an empty post history. Reject other packets before reentry.
    from .owner import preflight

    request = fields(wire(_read(trust, record["request"])), "observation", "receipts", "decisions")
    data = wire(_read(trust, request["observation"]))
    require(number(data.get("number")) and data["number"] == 50, "not an adoption packet")
    approved = instant(record["authorized_at"])
    require(approved < observed, "invalid adoption approval window")
    result = preflight(trust, request, approved)
    same(
        [result[k] for k in ("mode", "action", "pr", "authority_granted", "retry")],
        ["offline", "owner-preflight", 50, False, False],
        "wrong historical preflight",
    )
    run = record["pull_request"]
    require(type(run) is dict and "tested" in run, "different authorized adoption")
    expected = dict(
        repository_id=REPOSITORY_ID,
        number=record["pr"],
        base=record["base"],
        head=record["head"],
        head_tree=record["tree"],
        integration_tree=record["tree"],
        parents=record["parents"],
        merge_commit=run["tested"],
        hosted=run,
        review_id=record["review"],
        challenge=record["challenge"],
    )
    same({k: data[k] for k in expected}, expected, "different authorized adoption")
    same(record["validation"], request["receipts"]["validation"], "different adoption validator")
    require(
        run["run"] != record["hosted"]["run"]
        and {j["id"] for j in run["jobs"]}.isdisjoint(j["id"] for j in record["hosted"]["jobs"]),
        "reused adoption hosted run or job",
    )
    original = wire(_read(trust, data["continuity"]))["current"]
    return set(original.values()) | {wire(_read(trust, key))["tip"] for key in original.values()}


def _post(record: Object, base: str, main: str, *, adoption: bool = False) -> None:
    fields(
        record,
        "base",
        "head",
        "parents",
        "tree",
        "tested_tree",
        "main",
        "hosted",
        "receipt",
        "pr",
        "review",
        "check",
        *(
            ("request", "authorized_at", "challenge", "pull_request", "validation")
            if adoption
            else ()
        ),
    )
    head, tree = record["head"], record["tree"]
    require(
        record["base"] == base
        and record["main"] == main
        and all(oid(x) for x in (main, head, tree, base))
        and len({main, head, base, tree}) == 4
        and record["parents"] == [base, head]
        and tree == record["tested_tree"]
        and sha(record["receipt"])
        and number(record["review"])
        and number(record["check"])
        and number(record["pr"]),
        "wrong post-merge identity",
    )
    hosted(record["hosted"], event="push", head=main, tree=tree, base=base)


def continuity(
    trust: Trust, key: str, *, stage: str, main: str, target: str, now: datetime
) -> None:
    """Check a private observation within the signed preparation or reserved packet."""
    spec = trust.config()
    historical = wire(_read(trust, spec["personal"]["handoff"]))
    proof = handoff(historical)
    row = wire(_read(trust, key))
    active = fields(row["current"], "coordination", "registry", "reservation")
    observed = instant(row["observed_at"])
    require(
        instant(proof["closed_at"]) < observed <= now
        and instant(spec["activated_after"]) <= observed
        and (now - observed).total_seconds() < POLICY["maximum_live_seconds"]
        and all(sha(k) for k in active.values())
        and len(set(active.values())) == 3
        and not set(active.values()).intersection(
            [*proof["registries"], proof["released"], proof["closed"]]
        ),
        "stale or reused coordination",
    )
    same(
        row,
        dict(
            **proof,
            repository_id=REPOSITORY_ID,
            enrollment=trust.pin,
            policy=POLICY_HASH,
            epoch=spec["epoch"],
            stage=stage,
            main=main,
            target=target,
            holder=spec["people"]["administration"],
            exclusive=True,
            other_holders=[],
            current=active,
            observed_at=row["observed_at"],
            operations=[],
            unresolved=[],
            post=row["post"],
        ),
        "missing exclusive owner session",
    )
    # Keep the underlying private records and their bindings. These are
    # observations, never a lock. Recheck the latest tips outside this process.
    used = {
        *proof["registries"],
        proof["released"],
        proof["closed"],
        proof["handoff"],
        *active.values(),
    }
    for label in ("engineering", "governance"):
        for old in historical[label]:
            used.add(old["sha256"])
            if sha(old.get("registry_tip")):
                used.add(old["registry_tip"])
    for kind, address in active.items():
        record = wire(_read(trust, address))
        require(sha(record["tip"]) and record["tip"] not in used, "retired or reused custody tip")
        used.add(record["tip"])
        same(
            record,
            dict(
                kind=kind,
                tip=record["tip"],
                repository_id=REPOSITORY_ID,
                enrollment=trust.pin,
                handoff=proof["handoff"],
                holder=row["holder"],
                stage=stage,
                main=main,
                target=target,
                unresolved=[],
                operations=[],
            ),
            "unverified current custody",
        )
    # Only protected readback can prove newest tips, live exclusion or registry access.
    predecessor = POLICY["workflow_predecessor"]["base"]
    post = row["post"]
    if stage == "owner-50":
        require(post == [] and main == predecessor, "premature adoption")
        return
    require(
        stage in ("commission", "owner-51")
        and type(post) is list
        and len(post) == (1 if stage == "commission" else 2),
        "missing adoption or canary",
    )
    adoption = wire(_read(trust, post[0]))
    _post(adoption, predecessor, adoption["main"], adoption=True)
    require(
        adoption["pr"] == 50
        and adoption["head"] == spec["deployment"]["revision"]
        and adoption["tree"] == spec["deployment"]["tree"],
        "unadopted deployment",
    )
    prior = _authorized_adoption(trust, adoption, observed)
    require(prior.isdisjoint(used), "reused original owner custody")
    used.update(prior)
    for index, pin in enumerate(post):
        summary = wire(_read(trust, pin))
        if index:
            _post(summary, adoption["main"], main)
            require(
                summary["pr"] >= spec["first_pr"]
                and summary["review"] != adoption["review"]
                and summary["check"] != adoption["check"]
                and {summary["head"], summary["main"], summary["tree"]}.isdisjoint(
                    {target, predecessor, adoption["head"], adoption["main"], adoption["tree"]}
                )
                and target
                not in (predecessor, adoption["head"], adoption["main"], adoption["tree"])
                and summary["hosted"]["run"] != adoption["hosted"]["run"]
                and summary["hosted"]["run"] != adoption["pull_request"]["run"]
                and not {j["id"] for j in summary["hosted"]["jobs"]}.intersection(
                    j["id"] for j in adoption["pull_request"]["jobs"]
                )
                and not {j["id"] for j in summary["hosted"]["jobs"]}.intersection(
                    j["id"] for j in adoption["hosted"]["jobs"]
                ),
                "wrong commissioning canary",
            )
        else:
            require(stage != "commission" or main == summary["main"], "stale adoption")
        witness = wire(_read(trust, summary["receipt"]))
        same(
            witness,
            dict(
                repository_id=REPOSITORY_ID,
                enrollment=trust.pin,
                kind="verified-canary" if index else "governance-and-workflow-adopted",
                result={k: v for k, v in summary.items() if k != "receipt"},
                unresolved=[],
                journal=witness["journal"],
                registry=witness["registry"],
            ),
            "wrong verified closeout",
        )
        require(
            sha(witness["journal"])
            and sha(witness["registry"])
            and witness["journal"] != witness["registry"],
            "unverified adoption evidence",
        )
        for name in ("journal", "registry"):
            close = wire(_read(trust, witness[name]))
            require(
                sha(close["tip"]) and close["tip"] not in used, "missing or reused verified tip"
            )
            used.add(close["tip"])
            same(
                close,
                dict(
                    kind=name,
                    tip=close["tip"],
                    enrollment=trust.pin,
                    result=digest(witness["result"]),
                    event="verified",
                    unresolved=[],
                    retry=False,
                ),
                "missing verified closeout",
            )
