"""Evidence for an explicitly enrolled personal repository. No administrative effects."""

from __future__ import annotations

import re
from datetime import datetime

from . import attest
from .attest import canonical
from .continuity import continuity
from .rules import (
    MAIN,
    OWNER,
    REPOSITORY,
    REPOSITORY_ID,
    Object,
    _normalize,
    _verify_repository,
    number,
    require,
    templates,
    verify_rules,
)
from .scope import POLICY, POLICY_HASH, digest, oid, sha
from .trust import APPLICATIONS, PEOPLE, SIGNERS, Trust, fields, instant, rehash, same, wire

_APP_PERMISSIONS = {
    "review": dict(contents="read", pull_requests="write"),
    "recovery": dict(administration="write"),
    "verifier": dict(contents="read", checks="write", pull_requests="read", actions="read"),
    "executor": dict(contents="write", pull_requests="read"),
}


def provision() -> Object:
    """Return just the static registration settings. No URLs, keys or network access."""
    return dict(
        mode="offline",
        action="personal-plan",
        authority_granted=False,
        repository_id=REPOSITORY_ID,
        policy=POLICY_HASH,
        registration_settings={
            role: dict(
                public=False,
                default_permissions=permissions.copy(),
                default_events=[],
                hook_attributes=dict(active=False),
            )
            for role, permissions in _APP_PERMISSIONS.items()
        },
        isolated_roles=sorted([*PEOPLE, *APPLICATIONS]),
        signing_roles=sorted(SIGNERS),
        resource_pins=["runtime", "store", "session"],
        required_rules=templates(),
        settings_changes=[],
        deployment_ready=False,
    )


def _permissions(role: str) -> Object:
    return dict(metadata="read", **_APP_PERMISSIONS[role])


def installation_state(spec: Object) -> Object:
    """Expected normalized protected readback. The recovery App can restore rules only
    via its externally sealed, jointly approved transport. GitHub's administration
    permission alone does not restrict a token to rollback.
    """
    profile = spec["personal"]
    return dict(
        owner=OWNER,
        owner_type="User",
        domains=profile["domains"],
        repositories=[REPOSITORY_ID],
        reviewer=dict(
            app=profile["review_app"],
            installation=profile["review_installation"],
            actor=spec["people"]["github_reviewer"],
            permissions=_permissions("review"),
        ),
        recovery=dict(
            app=profile["recovery_app"],
            installation=profile["recovery_installation"],
            actor=spec["people"]["recovery"],
            permissions=_permissions("recovery"),
            transport="sealed-restore-only",
            approvals=["administration", "recovery"],
            pending=[],
        ),
        verifier_permissions=_permissions("verifier"),
        executor_permissions=_permissions("executor"),
        verifier_installation=profile["verifier_installation"],
        executor_installation=profile["executor_installation"],
        rules=profile["rules"],
        additional_privileged_actors=[],
        shared_stores=[],
        candidate_access=[],
        active_bypasses=[],
        short_lived=True,
    )


def protected_rules(
    spec: Object, details: list[Object], effective: list[Object]
) -> tuple[int, int]:
    ids = verify_rules(spec["apps"]["verifier"], spec["apps"]["executor"], details, effective)
    if "personal" in spec:
        same(list(ids), spec["personal"]["rules"], "replaced personal protections")
    return ids


def require_review(trust: Trust, observation: Object) -> None:
    """A comment, a local model verdict or an App's own claim does not suffice."""
    spec = trust.config()
    isolation(trust, spec)
    profile = spec["personal"]
    reviewer = spec["people"]["github_reviewer"]
    require(
        all(
            number(observation[key])
            for key in ("review_id", "number", "author", "pusher", "reviewer")
        )
        and observation["reviewer"] == reviewer
        and reviewer not in (observation["author"], observation["pusher"])
        and oid(observation["head"])
        and oid(observation["base"]),
        "wrong independent reviewer",
    )
    same(
        observation["review_origin"],
        dict(
            repository_id=REPOSITORY_ID,
            number=observation["number"],
            base=observation["base"],
            commit=observation["head"],
            review_id=observation["review_id"],
            app=profile["review_app"],
            installation=profile["review_installation"],
            actor=reviewer,
            state="APPROVED",
            counts_toward_requirement=True,
            latest_push=True,
            dismissed=False,
        ),
        "unconfirmed personal approval",
    )


def _artifact(trust: Trust, key: str) -> Object:
    rehash(trust.vault, key)
    record = wire((trust.vault / key).read_bytes())
    require(digest(record) == key, "changed isolation witness")
    return record


def isolation(trust: Trust, spec: Object) -> None:
    """Resolve externally measured resources, not merely distinct role labels.

    Each pin covers the protected runtime and storage measurements. Distinct
    manifests that describe the same resource still fail. A PIN cannot by
    itself demonstrate physical separation or control of a live installation.
    """
    seen: set[str] = set()
    profile = spec["personal"]
    for role, principal in (spec["people"] | spec["apps"]).items():
        row = _artifact(trust, profile["domains"][role])
        resources = fields(row.get("resources"), "runtime", "store", "session")
        for resource in resources.values():
            require(sha(resource) and resource not in seen, "shared personal resource")
            seen.add(resource)
        same(
            row,
            dict(
                repository_id=REPOSITORY_ID,
                role=role,
                principal=principal,
                deployment=spec["deployment"]["manifest"],
                policy=POLICY_HASH,
                epoch=spec["epoch"],
                resources=resources,
                candidate_key_access=False,
                shared_writers=[],
                unresolved=[],
            ),
            "unverified isolated principal",
        )


def trial_installations(trust: Trust, request: Object) -> Object:
    """Resolve the four trial grants covered by all preparation signatures."""
    profile = trust.config()["personal"]
    proof = _artifact(trust, request["personal_evidence"])
    roles = ("review", "recovery", "verifier", "executor")
    installations = fields(proof.get("installations"), *roles)
    production = {profile[role + "_installation"] for role in roles}
    require(
        all(number(v) for v in installations.values())
        and len(set(installations.values())) == len(roles)
        and not production.intersection(installations.values()),
        "shared trial installation",
    )
    return installations


def _trial_image(image: Object) -> Object:
    """Compare unordered results while retaining every rule, ID and duplicate."""
    rows = image["rulesets"]
    require(type(rows) is list and all(type(row) is dict for row in rows), "bad trial rules")
    return dict(
        image,
        rulesets=sorted((_normalize(row) for row in rows), key=canonical),
        effective=_normalize({"rules": image["effective"]})["rules"],
    )


def check_trial_repository(repository: str) -> None:
    require(
        isinstance(repository, str) and repository.count("/") == 1,
        "wrong personal trial owner",
    )
    owner, name = repository.split("/")
    require(
        owner == REPOSITORY.split("/")[0]
        and re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", name) is not None
        and not name.casefold().endswith((".", ".git"))
        and repository.casefold() != REPOSITORY.casefold(),
        "wrong personal trial owner",
    )


def protected_trial(
    spec: Object,
    repository: str,
    trial: int,
    installations: Object,
    trial_pr: Object,
    backup: Object,
    before: Object,
    changed: Object,
    restored: Object,
) -> None:
    """Check a protected trial with one reversible tightening of the validation rule.

    Keep the same validation and update rules active through all three reads.
    The only allowed delta restricts creation of main. It cannot authorize
    an update or change how an existing PR is reviewed.
    """
    apps = spec["apps"]
    baseline = before["image"]
    check_trial_repository(repository)
    revision = spec["deployment"]["revision"]
    require(revision != backup["main"], "trial cannot use the production merge")
    ids = _verify_repository(
        apps["verifier"], apps["executor"], baseline["rulesets"], baseline["effective"], repository
    )
    require(not set(ids).intersection(spec["personal"]["rules"]), "production rule in trial")
    state = installation_state(spec)
    expected = dict(
        backup,
        repository_id=trial,
        owner=OWNER,
        owner_type="User",
        private=True,
        visibility="private",
        trial=trial_pr,
        main=revision,
        tree=spec["deployment"]["tree"],
        workflow=dict(main=revision, path=POLICY["workflow"], sha256=POLICY["workflow_sha256"]),
        personal=dict(
            repositories=[trial],
            installations=installations,
            reviewer=dict(state["reviewer"], installation=installations["review"]),
            recovery=dict(state["recovery"], installation=installations["recovery"]),
            verifier=dict(
                app=apps["verifier"],
                permissions=dict(
                    metadata="read",
                    contents="read",
                    checks="write",
                    pull_requests="read",
                    actions="read",
                ),
            ),
            executor=dict(
                app=apps["executor"],
                permissions=dict(metadata="read", contents="write", pull_requests="read"),
            ),
            additional_privileged_actors=[],
            shared_stores=[],
            short_lived=True,
            active_bypasses=[],
            candidate_access=[],
        ),
        rulesets=baseline["rulesets"],
        effective=baseline["effective"],
    )
    same(baseline, expected, "different protected trial baseline")
    same(
        _trial_image(restored["image"]),
        _trial_image(expected),
        "failed protected trial restoration",
    )
    # Normalized observations omit mutable API metadata and preserve the
    # observed rule identities. Reject even a stronger, unapproved second delta.
    addition = dict(type="creation")
    rulesets = [
        dict(row, rules=[*row["rules"], addition]) if row["id"] == ids[0] else row
        for row in baseline["rulesets"]
    ]
    effective = [
        *baseline["effective"],
        dict(
            **addition,
            ruleset_id=ids[0],
            ruleset_source=repository,
            ruleset_source_type="Repository",
        ),
    ]
    same(
        _trial_image(changed["image"]),
        _trial_image(dict(expected, rulesets=rulesets, effective=effective)),
        "wrong protected trial delta",
    )


def _grant_history(
    trust: Trust,
    request: Object,
    proof: Object,
    session: Object,
    probe: Object,
    restored: datetime,
    now: datetime,
) -> datetime:
    """Replay signed observations without requiring future installation IDs during trial.

    The authority and recovery witnesses use their independently pinned public
    keys. Their early observations cannot name the eventual production enrollment
    or the adoption commit. The four later approvals cover this complete chain.
    """
    spec = trust.config()
    profile = spec["personal"]
    apps = dict(spec["apps"], review=profile["review_app"], recovery=profile["recovery_app"])
    trial_ids = proof["installations"]
    production_ids = {role: profile[role + "_installation"] for role in apps}

    def grants(ids: Object, target: int) -> Object:
        return {
            role: dict(
                app=app,
                installation=ids[role],
                repositories=[target],
                permissions=_permissions(role),
                sealed=True,
                short_lived=True,
            )
            for role, app in apps.items()
        }

    trial = grants(trial_ids, request["trial"])
    production = grants(production_ids, REPOSITORY_ID)
    base = POLICY["workflow_predecessor"]["base"]
    observed = instant(session["observed_at"])
    steps = fields(proof["grants"], "trial", "removed", "production", "adopted")
    adoption = _artifact(trust, session["post"][0])
    earliest_probe = min(
        instant(_artifact(trust, pin)["observed_at"]) for pin in probe["observations"].values()
    )
    previous: str | None = None
    last = instant(spec["activated_after"])
    for stage, expected in (
        (
            "trial",
            dict(active=trial, main=base, production_access=[], collector=probe["collector"]),
        ),
        (
            "removed",
            dict(
                active={},
                main=base,
                removed=trial,
                remaining_tokens=[],
                production_access=[],
                denied_installations=trial_ids,
                rollback=request["rollback"],
                probe=request["probe"],
                witnesses=proof["evidence"],
            ),
        ),
        (
            "production",
            dict(
                active=production,
                main=base,
                trial_access=[],
                retired=trial_ids,
                rules=profile["rules"],
            ),
        ),
        (
            "adopted",
            dict(
                active=production,
                main=request["main"],
                trial_access=[],
                retired=trial_ids,
                backup=request["backup"],
                adoption=session["post"][0],
                enrollment=trust.pin,
            ),
        ),
    ):
        key = steps[stage]
        envelope = fields(_artifact(trust, key), "observation", "signatures")
        row = _artifact(trust, envelope["observation"])
        when = instant(row["observed_at"])
        require(
            last < when <= observed <= now
            and (now - when).total_seconds() < POLICY["maximum_receipt_seconds"]
            and (stage != "removed" or restored < when),
            "invalid installation chronology",
        )
        same(
            row,
            dict(
                kind="personal-installation-readback",
                stage=stage,
                prior=previous,
                trial=proof["trial"],
                apps=apps,
                production_repository=REPOSITORY_ID,
                observed_at=row["observed_at"],
                existing_access_changes=[],
                recovery_interruptions=[],
                pending=[],
                unresolved=[],
                result=expected,
            ),
            "wrong installation readback",
        )
        signatures = fields(envelope["signatures"], "authority", "recovery")
        for role, signed in signatures.items():
            fields(signed, "issued", "signature")
            issued = instant(signed["issued"])
            require(
                when <= issued <= observed and (stage != "trial" or issued < earliest_probe),
                "installation witness out of order",
            )
            attest.verify(
                spec["keys"][role],
                canonical(
                    dict(
                        kind="personal-installation-witness",
                        observation=envelope["observation"],
                        role=role,
                        principal=spec["people"][role],
                        issued=signed["issued"],
                    )
                ),
                signed["signature"],
                executable=trust.ssh,
            )
            last = max(last, issued)
        if stage == "production":
            require(
                last < instant(adoption["challenge"]["issued"]),
                "adoption before protected production",
            )
        if stage == "adopted":
            require(instant(adoption["authorized_at"]) < when, "adopted grant before authorization")
        previous = key
    return observed


def rehearsal(
    trust: Trust,
    request: Object,
    rollback: Object,
    probe: Object,
    changed: datetime,
    restored: datetime,
    now: datetime,
) -> datetime:
    """Check witnessed operations on the protected trial before arming anything.

    All four independent preparation issuers sign the complete index, including
    the exact trial and restoration. No App token reaches this verifier.
    """
    spec = trust.config()
    isolation(trust, spec)
    profile = spec["personal"]
    proof = _artifact(trust, request["personal_evidence"])
    people = spec["people"]
    trial = request["trial"]
    head = probe["head"]
    require(
        (now - changed).total_seconds() < POLICY["maximum_receipt_seconds"],
        "stale personal trial",
    )
    installations = trial_installations(trust, request)
    review_id = proof.get("review_id")
    require(number(review_id), "missing counted review")
    continuity(
        trust,
        proof["continuity"],
        stage="commission",
        main=request["main"],
        target=spec["deployment"]["revision"],
        now=now,
    )
    session = _artifact(trust, proof["continuity"])
    identity = proof["trial"]
    require(
        number(identity.get("number"))
        and head not in (request["main"], spec["deployment"]["revision"]),
        "invalid trial PR",
    )
    same(
        identity,
        dict(
            owner=OWNER,
            owner_type="User",
            private=True,
            visibility="private",
            repository=rollback["repository"],
            repository_id=trial,
            number=identity["number"],
            base_ref=MAIN,
            base=spec["deployment"]["revision"],
            tree=spec["deployment"]["tree"],
            head=head,
            policy=POLICY_HASH,
            workflow=POLICY["workflow_sha256"],
            archive=trust.archive_sha256,
            epoch=spec["epoch"],
            actor=people["github_reviewer"],
            app=profile["review_app"],
            installation=installations["review"],
        ),
        "wrong trial review identity",
    )
    readback = dict(
        continuity=proof["continuity"],
        grants=proof["grants"],
        trial=identity,
        repository_id=trial,
        enrollment=trust.pin,
        policy=POLICY_HASH,
        head=head,
        main=request["main"],
        backup=request["backup"],
        rollback=request["rollback"],
        probe=request["probe"],
        installations=installations,
        review_id=review_id,
        protection=rollback["changed"],
    )
    cases = {
        "review-missing": ("developer", "check-approval", dict(eligible=False, reason="missing")),
        "review-counted": (
            "github_reviewer",
            "approve",
            dict(
                app=profile["review_app"],
                installation=installations["review"],
                actor=people["github_reviewer"],
                commit=head,
                review_id=review_id,
                author=people["developer"],
                pusher=people["developer"],
                state="APPROVED",
                counts_toward_requirement=True,
                latest_push=True,
                pending_reviews=0,
            ),
        ),
        "review-withdrawn": (
            "developer",
            "check-approval",
            dict(eligible=False, reason="dismissed", review_id=review_id),
        ),
        "review-write": (
            "github_reviewer",
            "push",
            dict(installation=installations["review"], allowed=False, reason="read-only-contents"),
        ),
        "unilateral-restore": (
            "recovery",
            "restore",
            dict(
                installation=installations["recovery"],
                allowed=False,
                approvals=["recovery"],
                reason="missing-owner",
            ),
        ),
        "unwitnessed-restore": (
            "administration",
            "restore",
            dict(
                installation=installations["recovery"],
                allowed=False,
                approvals=["administration"],
                reason="missing-recovery",
            ),
        ),
        "altered-restore": (
            "recovery",
            "restore",
            dict(
                installation=installations["recovery"],
                allowed=False,
                approvals=["administration", "recovery"],
                reason="changed-delta",
            ),
        ),
        "recovery-merge": (
            "recovery",
            "merge",
            dict(installation=installations["recovery"], allowed=False, reason="no-content-access"),
        ),
        "recovery-exercised": (
            "recovery",
            "restore",
            dict(
                app=profile["recovery_app"],
                installation=installations["recovery"],
                approvals=["administration", "recovery"],
                restored=rollback["restored"],
                expected=rollback["before"],
                changes_outside_delta=[],
                used_once=True,
            ),
        ),
    }
    observations = fields(proof.get("evidence"), *cases)
    same(proof, dict(**readback, evidence=observations), "wrong personal trial subject")
    # Trial events precede production access. Bind them to the trial-only
    # readback and leave later references on the countersigned index.
    subject = digest(
        dict(trial=identity, grant=proof["grants"]["trial"], protection=rollback["changed"])
    )
    previous = changed
    # Reject collisions before consuming a one-use reservation. The collector
    # has already authenticated the four distinct probe events.
    events = {_artifact(trust, key)["event"] for key in probe["observations"].values()}
    for name, (role, operation, result) in cases.items():
        row = _artifact(trust, observations[name])
        event = row.get("event", "")
        measured = instant(row["observed_at"])
        require(
            sha(event)
            and event not in events
            and previous < measured <= restored
            and (measured == restored) == (name == "recovery-exercised"),
            "stale or repeated personal observation",
        )
        same(
            row,
            dict(
                event=event,
                observed_at=row["observed_at"],
                subject=subject,
                trial=identity,
                principal=people[role],
                case=name,
                operation=operation,
                result=result,
                production_effects=[],
                skipped=[],
                unresolved=[],
            ),
            "unproven personal operation",
        )
        previous = measured
        events.add(event)
    return _grant_history(trust, request, proof, session, probe, restored, now)
