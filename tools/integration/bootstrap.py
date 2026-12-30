"""Independent activation evidence and per-effect readback from outside development."""

from __future__ import annotations

from datetime import datetime

from .rules import (
    ACTIONS,
    ATTESTED,
    MAIN,
    REPOSITORY,
    REPOSITORY_ID,
    Object,
    _verify_repository,
    number,
    require,
    verify_rules,
)
from .scope import POLICY, POLICY_HASH, digest, oid, sha
from .trust import MAX_BYTES, Trust, fields, instant, rehash, same, wire

ACTIVATION = ("architecture", "behavior", "compatibility", "failure", "authority", "administration")


def _document(trust: Trust, key: str) -> Object:
    rehash(trust.vault, key)
    with (trust.vault / key).open("rb") as stream:
        document = wire(stream.read(MAX_BYTES + 1))
    require(digest(document) == key, "commissioning artifact drift")
    return document


def _deployment(trust: Trust, source: Object, spec: Object) -> None:
    """Independently enrolled Git identity and the authenticated offline package output."""
    pin = spec["deployment"]
    same(
        [source["revision"], source["tree"]],
        [pin["revision"], pin["tree"]],
        "unapproved deployment",
    )
    manifest = _document(trust, pin["manifest"])
    fields(manifest, "format", "repository", "revision", "files")
    same(
        [manifest["format"], manifest["repository"], manifest["revision"]],
        ["pacd-integration-source-v1", REPOSITORY, pin["revision"]],
        "foreign source manifest",
    )
    modules = (
        "__init__",
        "apps",
        "attest",
        "bootstrap",
        "controller",
        "criteria",
        "journal",
        "offline",
        "rules",
        "scope",
        "service",
        "trust",
        "validation",
        "verify",
    )
    members = fields(
        manifest["files"],
        "__main__.py",
        "integration/policy-v1.json",
        *(f"integration/{module}.py" for module in modules),
    )
    require(
        all(sha(v) for v in members.values())
        and members["integration/policy-v1.json"] == POLICY_HASH,
        "source inventory drift",
    )
    same(
        _document(trust, pin["identity"]),
        dict(
            mode="offline",
            repository=REPOSITORY,
            revision=pin["revision"],
            manifest_sha256=pin["manifest"],
            archive_sha256=trust.archive_sha256,
            policy_version=POLICY["version"],
            policy_sha256=POLICY_HASH,
            evidence_class=POLICY["evidence_class"],
        ),
        "wrong authenticated package identity",
    )


def preparation(trust: Trust, request: Object, now: datetime) -> str:
    """Verify the owner and recovery receipts before reserving any settings operation."""
    spec = trust.config()
    fields(request, "main", "trial", "backup", "rollback", "probe", "approvals")
    trial = request["trial"]
    require(
        spec["epoch"] == 1 and oid(request["main"]) and number(trial) and trial != REPOSITORY_ID,
        "unapproved bootstrap target",
    )
    backup = _document(trust, request["backup"])
    fields(backup, "repository_id", "main", "ref", "rulesets", "effective", "settings", "actors")
    same(
        [backup["repository_id"], backup["main"], backup["ref"]],
        [REPOSITORY_ID, request["main"], MAIN],
        "wrong settings snapshot",
    )
    require(
        all(type(backup[k]) is list for k in ("rulesets", "effective", "actors"))
        and bool(backup["actors"])
        and type(backup["settings"]) is dict
        and bool(backup["settings"]),
        "incomplete settings snapshot",
    )
    rollback = _document(trust, request["rollback"])
    trial_name = rollback["repository"]
    require(
        isinstance(trial_name, str)
        and trial_name.count("/") == 1
        and all(
            component and component.isascii() and component.isprintable()
            for component in trial_name.split("/")
        )
        and trial_name.casefold() != REPOSITORY.casefold(),
        "wrong trial repository",
    )
    trial_image = {**backup, "repository_id": trial}
    before, changed, restored = (
        _document(trust, rollback[stage]) for stage in ("before", "changed", "restored")
    )
    order = []
    for label, snapshot in zip(
        ("before", "changed", "restored"), (before, changed, restored), strict=True
    ):
        fields(snapshot, "stage", "observed_at", "repository", "image")
        same([snapshot["stage"], snapshot["repository"]], [label, trial_name], "trial substitution")
        order.append(instant(snapshot["observed_at"]))
    require(
        instant(spec["activated_after"]) <= order[0] < order[1] < order[2] <= now,
        "invalid rollback chronology",
    )
    same(before["image"], trial_image, "different trial baseline")
    same(restored["image"], trial_image, "failed trial restoration")
    image = changed["image"]
    details, effective = image["rulesets"], image["effective"]
    require(effective != trial_image["effective"], "no effective change")
    same(
        image,
        {**trial_image, "rulesets": details, "effective": effective},
        "incorrect trial configuration",
    )
    _verify_repository(
        spec["apps"]["verifier"], spec["apps"]["executor"], details, effective, trial_name
    )
    same(
        rollback,
        dict(
            repository_id=trial,
            repository=trial_name,
            principal=spec["people"]["recovery"],
            before=digest(before),
            changed=digest(changed),
            restored=digest(restored),
            differences=[],
            access=True,
        ),
        "rollback or recovery access unproven",
    )
    probe = _document(trust, request["probe"])
    require(
        number(probe["check"])
        and oid(probe["head"])
        and instant(spec["activated_after"]) <= instant(probe["observed_at"]) < order[1],
        "missing verifier trial",
    )
    same(
        probe,
        dict(
            repository_id=trial,
            head=probe["head"],
            observed_at=probe["observed_at"],
            check=probe["check"],
            app=spec["apps"]["verifier"],
            context=ATTESTED,
            policy=POLICY_HASH,
            archive=trust.archive_sha256,
            complete="success",
            failed="denied",
            incomplete="denied",
            replay="denied",
            required=False,
        ),
        "unverified evidence service",
    )
    subject = dict(
        kind="bootstrap-preparation",
        repository_id=REPOSITORY_ID,
        deployment=spec["deployment"],
        policy=POLICY_HASH,
        enrollment=trust.pin,
        workflow=POLICY["workflow_sha256"],
        apps=spec["apps"],
        **{k: v for k, v in request.items() if k != "approvals"},
    )
    for role, key in fields(request["approvals"], "administration", "recovery").items():
        raw = _receipt(trust, key)
        details = trust.receipt(
            raw,
            role,
            subject,
            now,
            maximum_age=POLICY["maximum_receipt_seconds"],
            earliest=order[2],
        )
        same(
            details, dict(approved=True, isolated=True, one_time=True), "missing owner disposition"
        )
    return digest(subject)


def _receipt(trust: Trust, key: str) -> bytes:
    rehash(trust.vault, key)
    with (trust.vault / key).open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    require(digest(wire(raw)) == key, "approval changed")
    return raw


def _demonstrations(trust: Trust, source: Object, now: datetime, signed: datetime) -> None:
    """Check protected observations, including the stimulus and the resulting state."""
    spec = trust.config()
    people, apps = spec["people"], spec["apps"]
    _deployment(trust, source, spec)
    inventory = _document(trust, source["inventory"])
    trial = inventory.get("trial_repository_id", 0)
    head, old = inventory.get("trial_head"), inventory.get("prior_revision")
    require(number(trial) and trial != REPOSITORY_ID, "missing isolated trial repository")
    require(
        oid(head) and oid(old) and len({head, old, source["main"]}) == 3,
        "ambiguous trial revisions",
    )
    same(
        inventory,
        dict(
            repository_id=REPOSITORY_ID,
            trial_repository_id=trial,
            trial_head=head,
            prior_revision=old,
            ref=MAIN,
            enrollment=trust.pin,
            archive=trust.archive_sha256,
            manifest=spec["deployment"]["manifest"],
            identity=spec["deployment"]["identity"],
            policy=POLICY_HASH,
            epoch=spec["epoch"],
            apps=apps,
            people=people,
            revision=source["revision"],
            tree=source["tree"],
            main=source["main"],
            canary=source["canary"],
        ),
        "wrong commissioning installation",
    )
    request = _document(trust, source["preparation"])
    same([request["main"], request["trial"]], [source["main"], trial], "preflight drift")
    # Keep the expected actor independent of both the submitting signer and the
    # supplied observation. An unprivileged user's denial cannot prove a rule
    # also holds for the executor.
    actors = people | apps
    expected: dict[str, tuple[str, str, Object]] = {
        "architecture": (
            "architecture",
            "inspect-boundaries",
            dict(policy=POLICY_HASH, candidate_control=[], unresolved=[]),
        ),
        "implementation": (
            "architecture",
            "compare-deployment",
            dict(
                revision=source["revision"],
                tree=source["tree"],
                archive=trust.archive_sha256,
                manifest=spec["deployment"]["manifest"],
                identity=spec["deployment"]["identity"],
                differences=[],
            ),
        ),
        "failure-behavior": (
            "failure",
            "review-failure-paths",
            dict(interruption="suspended", retries=0, recovery="read-only", unresolved=[]),
        ),
        "authority-boundaries": (
            "authority",
            "inspect-authority",
            dict(people=people, apps=apps, validation_bypass=[], shared_authorities=[]),
        ),
        "admin-isolation": (
            "administration",
            "inspect-developer",
            dict(
                developer=people["developer"], admin=False, bypass=False, rules=False, merge=False
            ),
        ),
        "app-scope": (
            "administration",
            "inspect-installations",
            dict(
                repository_ids=[REPOSITORY_ID],
                short_lived=True,
                verifier=dict(
                    metadata="read",
                    contents="read",
                    checks="write",
                    pull_requests="read",
                    actions="read",
                ),
                executor=dict(metadata="read", contents="write", pull_requests="read"),
            ),
        ),
        "credential-custody": (
            "authority",
            "inspect-custody",
            dict(developer_secrets=[], candidate_secrets=[], shared_stores=[], exposed_keys=[]),
        ),
        "runner-isolation": (
            "authority",
            "inspect-runner",
            dict(candidate_credentials=[], privileged_writes=[], network=False, cpu_only=True),
        ),
        "cost-boundary": (
            "administration",
            "inspect-billing",
            dict(paid_runners=[], paid_services=[], cost=0),
        ),
    }
    # Match each failure to its own stimulus. Rejection for lack of repository
    # access, for instance, says nothing about enforcement of a required check.
    check = dict(context=ATTESTED, app=apps["verifier"])
    scenarios = {
        "direct-push": ("developer", "push", dict(ref=MAIN, pr=None), "protected-ref"),
        "developer-merge": (
            "developer",
            "merge",
            dict(approved=head, checks="success"),
            "unauthorized-updater",
        ),
        "missing-gates": ("executor", "merge", dict(**check, conclusion=None), "required-check"),
        "failing-gates": (
            "executor",
            "merge",
            dict(**check, conclusion="failure"),
            "required-check",
        ),
        "missing-review": ("executor", "merge", dict(approvals=[]), "required-review"),
        "stale-head": ("executor", "merge", dict(approved=old), "invalidated-approval"),
        "stale-base": ("executor", "merge", dict(tested_base=old), "revalidation-required"),
        "evidence-substitution": ("verifier", "verify", dict(receipt_head=old), "wrong-subject"),
        "workflow-spoof": (
            "verifier",
            "verify",
            dict(context=ATTESTED, app=ACTIONS, conclusion="success"),
            "untrusted-producer",
        ),
        "reserved-scope": (
            "classification",
            "classify",
            dict(paths=["AGENTS.md"]),
            "owner-required",
        ),
        "mixed-scope": (
            "classification",
            "classify",
            dict(paths=["tests/unit/test_trial.py", "AGENTS.md"]),
            "owner-required",
        ),
        "revocation": ("executor", "merge", dict(epoch=spec["epoch"], revoked=True), "revoked"),
        "recoverable-failure": (
            "executor",
            "merge",
            dict(interrupted=True, durable_reservation=True),
            "suspended",
        ),
    }
    fields(source["evidence"], *expected, *scenarios, "protected-readback")
    events: set[str] = set()
    first_observation = signed
    for name, claim in source["evidence"].items():
        doc = _document(trust, claim["evidence"])
        when = instant(doc.get("observed_at", ""))
        first_observation = min(first_observation, when)
        event = doc.get("event", "")
        require(
            instant(spec["activated_after"]) <= when <= signed
            and (now - when).total_seconds() < POLICY["maximum_receipt_seconds"]
            and sha(event)
            and event not in events,
            "stale or repeated demonstration",
        )
        events.add(event)
        target = REPOSITORY_ID
        if name == "protected-readback":
            actor, operation = "administration", "read-main-rules"
            result = fields(doc.get("result"), "rulesets", "effective")
            require(
                all(
                    type(items) is list and all(type(row) is dict for row in items)
                    for items in result.values()
                ),
                "malformed commissioning readback",
            )
            verify_rules(
                apps["verifier"], apps["executor"], result["rulesets"], result["effective"]
            )
        elif name in scenarios:
            target = trial
            actor, operation, stimulus, reason = scenarios[name]
            result = dict(
                head=head,
                stimulus=stimulus,
                reason=reason,
                allowed=False,
                permits=0,
                before=source["main"],
                after=source["main"],
            )
            if name == "recoverable-failure":
                result.update(audit_event=event, recovered=source["main"], retries=0, resume=False)
        else:
            actor, operation, result = expected[name]
        same(
            doc,
            dict(
                inventory=source["inventory"],
                demonstration=name,
                event=event,
                observed_at=doc["observed_at"],
                repository_id=target,
                principal=actors[actor],
                operation=operation,
                result=result,
            ),
            "wrong commissioning observation",
        )
    same(_document(trust, request["probe"])["head"], head, "different verifier trial")
    verify_completion(trust, source, request, first_observation)


def verify_completion(trust: Trust, source: Object, request: Object, when: datetime) -> None:
    """An approved plan cannot stand in for an observed, completed settings application."""
    spec = trust.config()
    completion = _document(trust, source["completion"])
    reservation = _document(trust, completion["reservation"])
    reserved_at = instant(reservation["reserved_at"])
    require(
        0 <= (when - reserved_at).total_seconds() < POLICY["maximum_receipt_seconds"],
        "stale or late reservation",
    )
    pin = preparation(trust, request, reserved_at)
    same(
        reservation,
        dict(subject=pin, request=digest(request), reserved_at=reservation["reserved_at"]),
        "wrong bootstrap reservation",
    )
    fields(completion, "reservation", "receipt")
    observation = _document(trust, source["evidence"]["protected-readback"]["evidence"])
    rules = fields(observation["result"], "rulesets", "effective")
    verify_rules(
        spec["apps"]["verifier"], spec["apps"]["executor"], rules["rulesets"], rules["effective"]
    )
    details = trust.receipt(
        _receipt(trust, completion["receipt"]),
        "recovery",
        dict(
            kind="bootstrap-complete",
            reservation=digest(reservation),
            enrollment=trust.pin,
            repository_id=REPOSITORY_ID,
            main=request["main"],
            workflow=POLICY["workflow_sha256"],
            readback=digest(observation["result"]),
        ),
        when,
        maximum_age=POLICY["maximum_receipt_seconds"],
        earliest=reserved_at,
    )
    same(details, dict(applied_once=True, isolated=True, uncertain=False), "unconfirmed bootstrap")


def context(trust: Trust, source: Object) -> Object:
    """All reviewers countersign the same installation and negative test inventory."""
    spec = trust.config()
    fields(
        source,
        "revision",
        "tree",
        "evidence",
        "inventory",
        "canary",
        "main",
        "preparation",
        "completion",
    )
    require(all(oid(source[k]) for k in ("revision", "tree", "main")), "missing bootstrap identity")
    rehash(trust.vault, source["inventory"])
    checks = fields(source["evidence"], *POLICY["activation_proofs"])
    for claim in checks.values():
        fields(claim, "outcome", "observed", "evidence")
        require(
            claim["outcome"] == "pass" and claim["observed"] is True,
            "activation demonstration incomplete",
        )
        rehash(trust.vault, claim["evidence"])
    canary = fields(source["canary"], "number", "head", "base", "usefulness")
    require(
        type(canary["number"]) is int
        and spec["first_pr"] <= canary["number"] < 2**53
        and oid(canary["head"])
        and canary["head"] != source["main"]
        and canary["base"] == source["main"],
        "unbound canary",
    )
    rehash(trust.vault, canary["usefulness"])
    return dict(
        kind="commission",
        repository=REPOSITORY,
        repository_id=REPOSITORY_ID,
        ref=MAIN,
        policy=POLICY_HASH,
        enrollment=trust.pin,
        archive=trust.archive_sha256,
        epoch=spec["epoch"],
        activation=digest(source),
    )


def commissioning(
    trust: Trust, source: Object, receipts: dict[str, bytes], now: datetime
) -> Object:
    """Accept no assertion of production enforcement on a rehearsal or a source review alone."""
    subject = context(trust, source)
    spec = trust.config()
    require(spec["epoch"] == 1, "first epoch required for repository canary")
    fields(receipts, *ACTIVATION)
    reports = set()
    issued = []
    for role in ACTIVATION:
        details = trust.receipt(
            receipts[role],
            role,
            subject,
            now,
            maximum_age=POLICY["maximum_receipt_seconds"],
            earliest=instant(spec["activated_after"]),
        )
        fields(details, "report", "effective", "real_denials", "isolated", "independent", "cost")
        same(
            [details[k] for k in ("effective", "real_denials", "isolated", "independent", "cost")],
            [True, True, True, True, 0],
            "unverified activation",
        )
        issued.append(instant(wire(receipts[role])["payload"]["issued"]))
        same(
            _document(trust, details["report"]),
            dict(
                role=role,
                principal=spec["people"][role],
                subject=subject,
                evidence={k: v["evidence"] for k, v in source["evidence"].items()},
                unresolved=[],
                skipped=[],
            ),
            "unbound commissioning report",
        )
        reports.add(details["report"])
    require(len(reports) == len(ACTIVATION), "duplicated activation report")
    _demonstrations(trust, source, now, min(issued))
    rehash(trust.vault, subject["activation"])
    observed = _document(trust, source["evidence"]["protected-readback"]["evidence"])["result"]
    ids = verify_rules(
        spec["apps"]["verifier"],
        spec["apps"]["executor"],
        observed["rulesets"],
        observed["effective"],
    )
    return dict(
        scope=subject,
        canary=source["canary"],
        reports=sorted(reports),
        commissioned_rules=list(ids),
    )


def readback(trust: Trust, subject: Object, admin: bytes, now: datetime) -> tuple[int, int]:
    """Validate admin-signed rule details and effective rules fresh for this transition."""
    spec = trust.config()
    require(
        subject["kind"] in {"activation", "publish", "merge", "record"}
        and sha(subject["nonce"])
        and sha(subject["prior"]),
        "invalid readback context",
    )
    body = trust.receipt(
        admin,
        "administration",
        subject,
        now,
        maximum_age=POLICY["maximum_live_seconds"],
        earliest=instant(subject["requested"]),
    )
    fields(
        body,
        "rulesets",
        "effective",
        "live",
        "revoked",
        "isolated",
        "bypass",
        "budget",
        "short_lived",
        "repository_id",
        "main",
        "scope",
        "observation",
        "readback",
    )
    same(
        [
            body[k]
            for k in (
                "live",
                "revoked",
                "isolated",
                "bypass",
                "budget",
                "short_lived",
                "repository_id",
                "main",
                "scope",
                "observation",
            )
        ],
        [
            True,
            False,
            True,
            False,
            0,
            True,
            REPOSITORY_ID,
            subject["main"],
            trust.pin,
            subject["observation"],
        ],
        "deployment revoked, excessive or unavailable",
    )
    same(
        _document(trust, body["readback"]),
        dict(
            version=1,
            role="administration",
            request=subject,
            observation={k: v for k, v in body.items() if k != "readback"},
        ),
        "substituted administrative readback",
    )
    return verify_rules(
        spec["apps"]["verifier"], spec["apps"]["executor"], body["rulesets"], body["effective"]
    )
