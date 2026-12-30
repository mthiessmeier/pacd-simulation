"""Independent activation evidence and per-effect readback from outside development."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .continuity import trial_hosted
from .personal import (
    check_trial_repository,
    installation_state,
    isolation,
    protected_rules,
    protected_trial,
    rehearsal,
    trial_installations,
)
from .rules import (
    ACTIONS,
    ATTESTED,
    HOSTED,
    MAIN,
    OWNER,
    REPOSITORY,
    REPOSITORY_ID,
    Object,
    _verify_repository,
    number,
    require,
)
from .scope import POLICY, POLICY_HASH, digest, oid, sha
from .trust import MAX_BYTES, Trust, fields, instant, rehash, same, stamp, wire

ACTIVATION = ("architecture", "behavior", "compatibility", "failure", "authority", "administration")


def _document(trust: Trust | TrialCollector, key: str) -> Object:
    rehash(trust.vault, key)
    with (trust.vault / key).open("rb") as stream:
        document = wire(stream.read(MAX_BYTES + 1))
    require(digest(document) == key, "commissioning artifact drift")
    return document


@dataclass(frozen=True)
class TrialCollector:
    """Separate external pins and evidence store. No production enrollment or authority."""

    pin: str
    archive_sha256: str
    vault: Path

    def read(self) -> Object:
        spec = fields(
            _document(self, self.pin), "kind", "activated_after", "trial", "apps", "installations"
        )
        instant(spec["activated_after"])
        roles = ("review", "recovery", "verifier", "executor")
        apps = fields(spec["apps"], *roles)
        installations = fields(spec["installations"], *roles)
        trial = fields(
            spec["trial"],
            "owner",
            "owner_type",
            "visibility",
            "private",
            "repository",
            "repository_id",
            "number",
            "base_ref",
            "base",
            "tree",
            "head",
            "policy",
            "workflow",
            "archive",
            "epoch",
            "actor",
            "app",
            "installation",
        )
        ids = [OWNER, ACTIONS, trial["actor"], *apps.values(), *installations.values()]
        check_trial_repository(trial["repository"])
        require(
            spec["kind"] == "personal-trial-v1"
            and all(number(i) for i in ids)
            and len(set(ids)) == len(ids)
            and number(trial["repository_id"])
            and trial["repository_id"] != REPOSITORY_ID
            and number(trial["number"])
            and sha(self.archive_sha256)
            and all(oid(trial[k]) for k in ("base", "tree", "head"))
            and len({trial["base"], trial["tree"], trial["head"]}) == 3,
            "invalid trial collector",
        )
        same(
            trial,
            dict(
                trial,
                owner=OWNER,
                owner_type="User",
                visibility="private",
                private=True,
                base_ref=MAIN,
                policy=POLICY_HASH,
                workflow=POLICY["workflow_sha256"],
                archive=self.archive_sha256,
                epoch=1,
                app=apps["review"],
                installation=installations["review"],
            ),
            "wrong trial collector scope",
        )
        return spec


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
        "continuity",
        "controller",
        "criteria",
        "inspection",
        "journal",
        "offline",
        "owner",
        "personal",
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


def trial_evidence(
    trust: Trust | TrialCollector,
    probe: Object,
    trial: int,
    start: datetime,
) -> None:
    """Verify four retained observations from a separate, non-production trial harness."""
    require(number(trial) and trial != REPOSITORY_ID, "production target in trial")
    scope: Object = {}
    if isinstance(trust, TrialCollector):
        spec = trust.read()
        require(probe.get("collector") == trust.pin, "wrong trial collector")
        trial_pr = spec["trial"]
        require(
            trial_pr["repository_id"] == trial and trial_pr["head"] == probe["head"],
            "invalid verifier trial installation",
        )
        scope = dict(
            trial=trial_pr, installation=spec["installations"]["verifier"], collector=trust.pin
        )
    else:
        spec = trust.config()
        require("personal" not in spec, "separate trial collector required")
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
            and (not scope or not ids or previous < when)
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
                **scope,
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
        administrators=(
            [spec["people"]["administration"]]
            if "personal" in spec
            else sorted(spec["people"][r] for r in ("administration", "recovery"))
        ),
        **({"personal": installation_state(spec)} if "personal" in spec else {}),
        maintainers=[],
    )


def adopted_workflow(main: str) -> Object:
    """Expected observation for an already approved main. No transition is implied."""
    require(oid(main), "invalid workflow revision")
    return dict(main=main, path=POLICY["workflow"], sha256=POLICY["workflow_sha256"])


def _baseline(backup: Object, spec: Object) -> None:
    # The original installation only accepts an unprotected branch. Personal
    # commissioning adopts an already protected owner route without replacing
    # either rule or opening an interval of unprotected operation.
    personal = "personal" in spec
    if personal:
        protected_rules(spec, backup["rulesets"], backup["effective"])
        same(backup["personal"], installation_state(spec), "unverified personal installations")
    else:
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
    if personal:
        require(settings["allow_auto_merge"] is False, "pending merge capability")
        require(
            spec["people"]["recovery"] not in found
            and spec["people"]["github_reviewer"] not in found,
            "unexpected personal collaborator",
        )
        same(
            sorted(actor for actor, access in found.items() if access == "push"),
            [spec["people"]["developer"]],
            "unexpected or missing personal writer",
        )
    for role in ("administration",) if personal else ("administration", "recovery"):
        require(
            found.get(spec["people"][role]) == "admin", "missing administrative recovery access"
        )
    same(
        sorted(k for k, v in found.items() if v in ("admin", "maintain")),
        custody(spec)["administrators"],
        "unexpected privileged actor",
    )


def _preparation_roles(spec: Object) -> tuple[str, ...]:
    if "personal" in spec:
        return ("administration", "recovery", "authority", "failure")
    return ("administration", "recovery")


def preparation(trust: Trust, request: Object, now: datetime) -> str:
    """Verify the owner and recovery receipts before reserving any settings operation."""
    spec = trust.config()
    personal = "personal" in spec
    if personal:
        _deployment(trust, spec["deployment"], spec)
    fields(
        request,
        "main",
        "trial",
        "backup",
        "rollback",
        "probe",
        "approvals",
        *(("personal_evidence",) if personal else ()),
    )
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
        *(("personal",) if personal else ()),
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
    if personal:
        installations = trial_installations(trust, request)
        trial_pr = _document(trust, request["personal_evidence"])["trial"]
        protected_trial(
            spec, trial_name, trial, installations, trial_pr, backup, before, changed, restored
        )
    else:
        trial_image = {**backup, "repository_id": trial}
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
    # On a fresh personal trial prove the issuer before enabling its required
    # check. The rollback rehearsal then starts and finishes fully protected.
    first, last = order[0], order[1]
    if personal:
        first = max(
            instant(spec["activated_after"]),
            now - timedelta(seconds=POLICY["maximum_receipt_seconds"]),
        )
        last = order[0]
    require(
        number(probe["check"])
        and oid(probe["head"])
        and first <= instant(probe["observed_at"]) < last,
        "missing verifier trial",
    )
    source: Trust | TrialCollector = trust
    if personal:
        # Rejoin the pre-production pin to the four signed trial grants and
        # enrolled App identities before replaying any retained events.
        profile = spec["personal"]
        source = TrialCollector(probe.get("collector", ""), trust.archive_sha256, trust.vault)
        same(
            source.read(),
            dict(
                kind="personal-trial-v1",
                activated_after=spec["activated_after"],
                trial=trial_pr,
                installations=installations,
                apps=dict(
                    spec["apps"], review=profile["review_app"], recovery=profile["recovery_app"]
                ),
            ),
            "unmatched trial collector",
        )
    trial_evidence(source, probe, trial, first)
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
            **({"collector": probe["collector"]} if personal else {}),
        ),
        "unverified evidence service",
    )
    earliest = order[2]
    if personal:
        observed = rehearsal(trust, request, rollback, probe, order[1], order[2], now)
        # Witness timestamps have whole-second precision. A tie cannot prove ordering.
        earliest = max(earliest, observed) + timedelta(seconds=1)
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
    for role, key in fields(request["approvals"], *_preparation_roles(spec)).items():
        raw = _receipt(trust, key)
        details = trust.receipt(
            raw,
            role,
            subject,
            now,
            maximum_age=POLICY["maximum_receipt_seconds"],
            earliest=earliest,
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
    head, old = inventory.get("trial_head", ""), inventory.get("prior_revision", "")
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
    installations = trial_installations(trust, request) if "personal" in spec else {}
    trial_main = spec["deployment"]["revision"] if installations else source["main"]
    trial_inventory = source["inventory"]
    if installations:
        trial_identity = _document(trust, request["personal_evidence"])["trial"]
        trial_inventory = digest(trial_identity)
        same(_document(trust, trial_inventory), trial_identity, "wrong trial inventory")
        require(trial_main not in (head, old), "ambiguous trial base")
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
    reviewed_run: Object | None = None
    alternate_run: int | None = None
    if installations:
        # Application and the final arm transition each need an unexpired
        # grant. Historical replay supplies the recorded transition time.
        require(now < instant(application_expiry(trust, request)), "expired personal commissioning")
        # Each claimed effect needs its own event, even across evidence groups.
        personal = _document(trust, request["personal_evidence"])
        probe = _document(trust, request["probe"])
        for key in (*personal["evidence"].values(), *probe["observations"].values()):
            recorded = _document(trust, key)["event"]
            require(sha(recorded) and recorded not in events, "reused personal trial event")
            events.add(recorded)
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
        if installations and name not in scenarios:
            require(when >= instant(applied["observed_at"]), "premature production observation")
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
            protected_rules(spec, result["rulesets"], result["effective"])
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
                alternate_run = attempt["run"]
                stimulus = dict(
                    **stimulus, workflow=path, workflow_sha256=fingerprint, run=attempt["run"]
                )
            if installations and name in ("owner-merge", "developer-merge"):
                approved = _document(trust, personal["evidence"]["review-counted"])
                withdrawn = _document(trust, personal["evidence"]["review-withdrawn"])
                require(
                    instant(approved["observed_at"]) < when < instant(withdrawn["observed_at"]),
                    "update denial outside counted review",
                )
                observed = fields(
                    doc["result"]["stimulus"],
                    *stimulus,
                    "number",
                    "base",
                    "tree",
                    "hosted",
                    "review",
                    "review_active",
                    "latest_push_approved",
                    "unresolved",
                    "evidence",
                )
                tree = observed["tree"]
                require(oid(tree) and tree != trial_identity["tree"], "invalid reviewed trial tree")
                trial_hosted(observed["hosted"], trial, head=head, tree=tree, base=trial_main)
                if reviewed_run is not None:
                    same(observed["hosted"], reviewed_run, "inconsistent reviewed trial")
                reviewed_run = observed["hosted"]
                stimulus = dict(
                    **stimulus,
                    number=trial_identity["number"],
                    base=trial_main,
                    tree=tree,
                    hosted=observed["hosted"],
                    review=personal["review_id"],
                    review_active=True,
                    latest_push_approved=True,
                    unresolved=0,
                    evidence=dict(
                        app=apps["verifier"],
                        installation=installations["verifier"],
                        check=probe["check"],
                        context=ATTESTED,
                        head=head,
                        conclusion="success",
                    ),
                )
            result = dict(
                head=head,
                protection=rollback["changed"],
                **({"installation": installations[actor]} if actor in installations else {}),
                stimulus=stimulus,
                reason=reason,
                allowed=False,
                permits=0,
                before=trial_main,
                after=trial_main,
            )
            if name == "recoverable-failure":
                result.update(audit_event=event, recovered=trial_main, retries=0, resume=False)
        else:
            if name == "pending-effects":
                require(instant(applied["observed_at"]) <= when, "stale update inventory")
            actor, operation, result = expected[name]
        same(
            doc,
            dict(
                inventory=trial_inventory if target == trial else source["inventory"],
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
    if installations:
        if reviewed_run is None or alternate_run is None:
            raise ValueError("missing trial workflows")
        session = _document(trust, personal["continuity"])
        adoption = _document(trust, session["post"][0])
        runs = [adoption["pull_request"], adoption["hosted"], reviewed_run]
        require(
            len({alternate_run, *(run["run"] for run in runs)}) == 4, "reused trial workflow run"
        )
        jobs = [job["id"] for run in runs for job in run["jobs"]]
        require(len(set(jobs)) == len(jobs), "reused trial hosted job")
    same(_document(trust, request["probe"])["head"], head, "different verifier trial")


def application_expiry(trust: Trust, request: Object) -> str:
    """Only use alongside verified preparation receipts."""
    deadlines = [
        instant(wire(_receipt(trust, key))["payload"]["expires"])
        for key in fields(request["approvals"], *_preparation_roles(trust.config())).values()
    ]
    if "personal" in trust.config():
        proof = _document(trust, request["personal_evidence"])
        session = _document(trust, proof["continuity"])
        first = _document(trust, proof["grants"]["trial"])
        grant = _document(trust, first["observation"])
        deadlines.extend(
            [
                instant(session["observed_at"]) + timedelta(seconds=POLICY["maximum_live_seconds"]),
                instant(grant["observed_at"])
                + timedelta(seconds=POLICY["maximum_receipt_seconds"]),
            ]
        )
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
    protected_rules(spec, rules["rulesets"], rules["effective"])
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
    ids = protected_rules(spec, observed["rulesets"], observed["effective"])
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
    if "personal" in spec:
        isolation(trust, spec)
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
    return protected_rules(spec, body["rulesets"], body["effective"])
