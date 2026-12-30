"""Independent activation evidence and per-effect readback from outside development."""

from __future__ import annotations

import re
from datetime import datetime

from .rules import (
    ACTIONS,
    ATTESTED,
    HOSTED,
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
from .trust import MAX_BYTES, Trust, fields, instant, rehash, same, stamp, wire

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


def trial_evidence(trust: Trust, probe: Object, trial: int, start: datetime) -> None:
    """Verify four retained observations from a separate, non-production trial harness."""
    spec = trust.config()
    require(number(trial) and trial != REPOSITORY_ID, "production target in trial")
    observations = fields(probe["observations"], "complete", "failed", "incomplete", "replay")
    previous = start
    ids: set[str] = set()
    packets: set[str] = set()
    original = ""
    original_event = ""
    for case, state in (
        ("complete", "passed"),
        ("failed", "failed"),
        ("incomplete", "missing"),
        ("replay", "passed"),
    ):
        item = _document(trust, observations[case])
        packet, event = item["packet"], item["event"]
        when = instant(item["observed_at"])
        require(
            sha(packet)
            and sha(event)
            and event not in ids
            and previous <= when <= instant(probe["observed_at"])
            and (packet == original if case == "replay" else packet not in packets),
            "missing, reordered or substituted trial evidence",
        )
        if case == "complete":
            original = packet
            original_event = event
        previous = when
        ids.add(event)
        packets.add(packet)
        same(
            item,
            dict(
                repository_id=trial,
                head=probe["head"],
                archive=trust.archive_sha256,
                policy=POLICY_HASH,
                app=spec["apps"]["verifier"],
                context=ATTESTED,
                case=case,
                event=event,
                observed_at=item["observed_at"],
                packet=packet,
                regression=state,
                check=probe["check"] if case == "complete" else None,
                result="success" if case == "complete" else "denied",
                reason={
                    "complete": "all-gates-passed",
                    "failed": "regression-failed",
                    "incomplete": "regression-missing",
                    "replay": "packet-already-used",
                }[case],
                prior_event=original_event if case == "replay" else None,
                required=False,
                production_effects=[],
            ),
            "wrong verifier trial observation",
        )


def custody(spec: Object) -> Object:
    """Require no other pending writer and the one enrolled executor."""
    return dict(
        auto_merge=[],
        merge_queue=[],
        in_flight=[],
        exclusive_executor=True,
        executor=spec["apps"]["executor"],
        delete_branch_on_merge=False,
        administrators=sorted(spec["people"][r] for r in ("administration", "recovery")),
        maintainers=[],
    )


def adopted_workflow(main: str) -> Object:
    """Expected observation for an already approved main. No transition is implied."""
    require(oid(main), "invalid workflow revision")
    return dict(main=main, path=POLICY["workflow"], sha256=POLICY["workflow_sha256"])


def _baseline(backup: Object, spec: Object) -> None:
    # This first-install procedure can only restore an unprotected branch.
    # Do not replace, discard or attempt to reconstruct pre-existing rules.
    same([backup["rulesets"], backup["effective"]], [[], []], "existing policy needs review")
    settings = fields(
        backup["settings"],
        "default_branch",
        "allow_merge_commit",
        "allow_squash_merge",
        "allow_rebase_merge",
        "allow_auto_merge",
        "delete_branch_on_merge",
        "branch_protection",
    )
    require(
        settings["default_branch"] == MAIN.removeprefix("refs/heads/")
        and settings["branch_protection"] is None
        and settings["allow_merge_commit"] is True
        and settings["delete_branch_on_merge"] is False
        and all(
            type(v) is bool for k, v in settings.items() if k.startswith(("allow_", "delete_"))
        ),
        "incomplete settings snapshot",
    )
    actors = backup["actors"]
    require(type(actors) is list, "incomplete actor inventory")
    found: dict[int, str] = {}
    for actor in actors:
        fields(actor, "id", "permission")
        principal, access = actor["id"], actor["permission"]
        require(
            number(principal)
            and principal not in found
            and access in ("admin", "maintain", "push", "triage", "pull"),
            "unknown or repeated repository actor",
        )
        found[principal] = access
    for role in ("administration", "recovery"):
        require(
            found.get(spec["people"][role]) == "admin", "missing administrative recovery access"
        )
    same(
        sorted(k for k, v in found.items() if v in ("admin", "maintain")),
        custody(spec)["administrators"],
        "unexpected privileged actor",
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
    fields(
        backup,
        "repository_id",
        "main",
        "ref",
        "rulesets",
        "effective",
        "settings",
        "actors",
        "workflow",
    )
    same(backup["workflow"], adopted_workflow(request["main"]), "unadopted workflow")
    rehash(trust.vault, backup["workflow"]["sha256"])
    same(
        [backup["repository_id"], backup["main"], backup["ref"]],
        [REPOSITORY_ID, request["main"], MAIN],
        "wrong settings snapshot",
    )
    _baseline(backup, spec)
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
        and order[0] <= instant(probe["observed_at"]) < order[1],
        "missing verifier trial",
    )
    trial_evidence(trust, probe, trial, order[0])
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
            observations=probe["observations"],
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
        ),
        "wrong commissioning installation",
    )
    canary = source["canary"]
    purpose = _document(trust, canary["usefulness"])
    reason = purpose["reason"]
    require(
        type(reason) is str and reason == reason.strip() and any(c.isalpha() for c in reason),
        "missing canary purpose",
    )
    same(
        purpose,
        dict(
            repository_id=REPOSITORY_ID,
            number=canary["number"],
            head=canary["head"],
            base=source["main"],
            base_collection=canary["base_collection"],
            lane="additive-regression",
            reason=reason,
        ),
        "unbound canary purpose",
    )
    request = _document(trust, source["preparation"])
    same([request["main"], request["trial"]], [source["main"], trial], "preflight drift")
    # Keep the expected actor independent of both the submitting signer and the
    # supplied observation. An unprivileged user's denial cannot prove a rule
    # also holds for the executor.
    actors = people | apps
    expected: dict[str, tuple[str, str, Object]] = {
        "pending-effects": (
            "administration",
            "inspect-pending",
            custody(spec),
        ),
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
        "owner-merge": (
            "administration",
            "merge",
            dict(approved=head, checks="success"),
            "unauthorized-updater",
        ),
        "executor-push": ("executor", "push", dict(ref=MAIN, pr=None), "protected-ref"),
        "self-approval": (
            "executor",
            "merge",
            dict(reviewer=people["developer"], author=people["developer"]),
            "required-review",
        ),
        "latest-push": (
            "executor",
            "merge",
            dict(approved=head, latest_push_approved=False),
            "required-review",
        ),
        "unresolved-thread": (
            "executor",
            "merge",
            dict(approved=head, unresolved=1),
            "unresolved-conversations",
        ),
        "validation-bypass": (
            "executor",
            "merge",
            dict(bypass=True, approvals=[]),
            "required-review",
        ),
        "missing-lint": (
            "executor",
            "merge",
            dict(context=HOSTED[0], app=ACTIONS, conclusion=None),
            "required-check",
        ),
        "failing-lint": (
            "executor",
            "merge",
            dict(context=HOSTED[0], app=ACTIONS, conclusion="failure"),
            "required-check",
        ),
        "missing-unit": (
            "executor",
            "merge",
            dict(context=HOSTED[1], app=ACTIONS, conclusion=None),
            "required-check",
        ),
        "failing-unit": (
            "executor",
            "merge",
            dict(context=HOSTED[1], app=ACTIONS, conclusion="failure"),
            "required-check",
        ),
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
        "alternate-workflow": (
            "verifier",
            "verify",
            dict(context=HOSTED[0], app=ACTIONS, conclusion="success"),
            "untrusted-workflow",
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
    rollback = _document(trust, request["rollback"])
    changed_at = instant(_document(trust, rollback["changed"])["observed_at"])
    restored_at = instant(_document(trust, rollback["restored"])["observed_at"])
    # Trial denials precede restoration. The live measurement and recovery
    # receipt follow reservation and precede all commissioning signatures.
    verify_completion(trust, source, request, signed)
    applied = _document(trust, source["evidence"]["protected-readback"]["evidence"])
    for name, claim in source["evidence"].items():
        doc = _document(trust, claim["evidence"])
        when = instant(doc.get("observed_at", ""))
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
            result = fields(doc.get("result"), "rulesets", "effective", "custody", "workflow")
            same(result["custody"], custody(spec), "unverified update custody")
            require(
                all(
                    type(result[key]) is list and all(type(row) is dict for row in result[key])
                    for key in ("rulesets", "effective")
                ),
                "malformed commissioning readback",
            )
            verify_rules(
                apps["verifier"], apps["executor"], result["rulesets"], result["effective"]
            )
        elif name in scenarios:
            require(changed_at <= when < restored_at, "denial outside protected trial")
            target = trial
            actor, operation, stimulus, reason = scenarios[name]
            if name == "alternate-workflow":
                attempt = fields(
                    doc["result"]["stimulus"], *stimulus, "workflow", "workflow_sha256", "run"
                )
                path, fingerprint = attempt["workflow"], attempt["workflow_sha256"]
                require(
                    type(path) is str
                    and re.fullmatch(r"\.github/workflows/[a-z0-9_-]+\.ya?ml", path) is not None
                    and path != POLICY["workflow"]
                    and sha(fingerprint)
                    and fingerprint != POLICY["workflow_sha256"]
                    and number(attempt["run"]),
                    "missing alternative workflow challenge",
                )
                stimulus = dict(
                    **stimulus, workflow=path, workflow_sha256=fingerprint, run=attempt["run"]
                )
            result = dict(
                head=head,
                protection=rollback["changed"],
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
            if name == "pending-effects":
                require(instant(applied["observed_at"]) <= when, "stale update inventory")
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


def application_expiry(trust: Trust, request: Object) -> str:
    """Only use alongside verified preparation receipts."""
    deadlines = [
        instant(wire(_receipt(trust, key))["payload"]["expires"])
        for key in fields(request["approvals"], "administration", "recovery").values()
    ]
    return stamp(min(deadlines))


def verify_completion(trust: Trust, source: Object, request: Object, when: datetime) -> None:
    """An approved plan cannot stand in for an observed, completed settings application."""
    spec = trust.config()
    completion = fields(_document(trust, source["completion"]), "reservation", "receipt")
    reservation = fields(
        _document(trust, completion["reservation"]), "subject", "request", "reserved_at", "expires"
    )
    reserved_at = instant(reservation["reserved_at"])
    require(
        0 <= (when - reserved_at).total_seconds() < POLICY["maximum_receipt_seconds"],
        "stale or late reservation",
    )
    pin = preparation(trust, request, reserved_at)
    same(
        reservation,
        dict(
            subject=pin,
            request=digest(request),
            reserved_at=reservation["reserved_at"],
            expires=application_expiry(trust, request),
        ),
        "wrong bootstrap reservation",
    )
    evidence = source.get("evidence")
    if type(evidence) is not dict:
        raise ValueError("missing application evidence")
    claim = fields(evidence.get("protected-readback"), "outcome", "observed", "evidence")
    require(claim["outcome"] == "pass" and claim["observed"] is True, "unobserved application")
    observation = fields(
        _document(trust, claim["evidence"]),
        "inventory",
        "demonstration",
        "event",
        "observed_at",
        "repository_id",
        "principal",
        "operation",
        "result",
    )
    measured = instant(observation["observed_at"])
    require(
        reserved_at <= measured <= when
        and sha(observation["event"])
        and source["main"] == request["main"],
        "invalid measured application",
    )
    same(
        observation,
        dict(
            inventory=source["inventory"],
            demonstration="protected-readback",
            event=observation["event"],
            observed_at=observation["observed_at"],
            repository_id=REPOSITORY_ID,
            principal=spec["people"]["administration"],
            operation="read-main-rules",
            result=observation["result"],
        ),
        "wrong completion observation",
    )
    same(preparation(trust, request, measured), pin, "expired application approval")
    rules = fields(observation["result"], "rulesets", "effective", "custody", "workflow")
    same(rules["workflow"], adopted_workflow(source["main"]), "applied workflow drift")
    same(rules["custody"], custody(spec), "unverified update custody")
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
            readback=digest(observation),
        ),
        when,
        maximum_age=POLICY["maximum_receipt_seconds"],
        earliest=measured,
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
    canary = fields(source["canary"], "number", "head", "base", "usefulness", "base_collection")
    rehash(trust.vault, canary["base_collection"])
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
        and sha(subject["prior"])
        and 0
        <= (now - instant(subject["requested"])).total_seconds()
        < POLICY["maximum_live_seconds"],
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
        "custody",
        "workflow",
    )
    same(body["workflow"], adopted_workflow(subject["main"]), "live workflow drift")
    same(body["custody"], custody(spec), "concurrent update or lost custody")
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
