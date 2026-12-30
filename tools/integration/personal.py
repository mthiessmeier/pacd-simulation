"""Evidence for an explicitly enrolled personal repository. No administrative effects."""

from __future__ import annotations

from datetime import datetime

from .attest import canonical
from .continuity import continuity
from .rules import (
    OWNER,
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


def protected_trial(
    spec: Object,
    repository: str,
    trial: int,
    installations: Object,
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
    ids = _verify_repository(
        apps["verifier"], apps["executor"], baseline["rulesets"], baseline["effective"], repository
    )
    require(not set(ids).intersection(spec["personal"]["rules"]), "production rule in trial")
    state = installation_state(spec)
    expected = dict(
        backup,
        repository_id=trial,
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


def rehearsal(
    trust: Trust,
    request: Object,
    rollback: Object,
    probe: Object,
    changed: datetime,
    restored: datetime,
    now: datetime,
) -> None:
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
    readback = dict(
        continuity=proof["continuity"],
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
    previous = changed
    events: set[str] = set()
    for name, (role, operation, result) in cases.items():
        row = _artifact(trust, observations[name])
        event = row.get("event", "")
        measured = instant(row["observed_at"])
        require(
            sha(event)
            and event not in events
            and previous <= measured <= restored
            and (measured == restored) == (name == "recovery-exercised"),
            "stale or repeated personal observation",
        )
        same(
            row,
            dict(
                event=event,
                observed_at=row["observed_at"],
                subject=digest(readback),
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
