"""Synthetic actors and independently pinned personal-repository observations."""

import importlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .integration_fixtures import Fixture, Store

if TYPE_CHECKING:
    from .test_integration_owner import OwnerWorld

TRIAL_INSTALLATIONS = dict(review=801, recovery=802, verifier=803, executor=804)


def trial_spec(trial: int, tree: str = "6" * 40) -> dict[str, Any]:
    """Synthetic trial-only pins. No Trust, production installations or rulesets."""
    rules = importlib.import_module("integration.rules")
    scope = importlib.import_module("integration.scope")
    people = importlib.import_module("integration.trust").PEOPLE
    return dict(
        kind="personal-trial-v1",
        activated_after="2030-01-01T00:00:00Z",
        apps=dict(review=71, recovery=72, verifier=10, executor=11),
        installations=TRIAL_INSTALLATIONS.copy(),
        trial=dict(
            owner=rules.OWNER,
            owner_type="User",
            visibility="private",
            private=True,
            repository="mthiessmeier/isolated-trial",
            repository_id=trial,
            number=314,
            base_ref=rules.MAIN,
            base="5" * 40,
            tree=tree,
            head="4" * 40,
            policy=scope.POLICY_HASH,
            workflow=scope.POLICY["workflow_sha256"],
            archive="d" * 64,
            epoch=1,
            actor=100 + people.index("github_reviewer"),
            app=71,
            installation=801,
        ),
    )


def trial_collector(vault: Path, spec: dict[str, Any]) -> Any:
    service = importlib.import_module("integration.service")
    pin = service.digest(spec)
    (vault / pin).write_bytes(service.canonical(spec))
    return service.TrialCollector(pin, "d" * 64, vault)


def probe_observation(
    case: str, trial: int, now: datetime, archive: str, enrollment: dict[str, Any] | None
) -> bytes:
    service = importlib.import_module("integration.service")
    age = 56
    scope = {}
    if enrollment is not None:
        age = {"complete": 90, "failed": 89, "incomplete": 88, "replay": 87}[case]
        scope = dict(
            collector=service.digest(enrollment),
            installation=TRIAL_INSTALLATIONS["verifier"],
            trial=enrollment["trial"],
        )
    record: bytes = service.canonical(
        dict(
            repository_id=trial,
            head="4" * 40,
            observed_at=service.stamp(now - timedelta(seconds=age)),
            app=10,
            **scope,
            context=service.ATTESTED,
            policy=service.POLICY_HASH,
            archive=archive,
            case=case,
            packet=service.digest("complete" if case == "replay" else case),
            event=service.digest("verification " + case),
            regression={"failed": "failed", "incomplete": "missing"}.get(case, "passed"),
            result="success" if case == "complete" else "denied",
            reason={
                "complete": "all-gates-passed",
                "failed": "regression-failed",
                "incomplete": "regression-missing",
                "replay": "packet-already-used",
            }[case],
            prior_event=service.digest("verification complete") if case == "replay" else None,
            check=99 if case == "complete" else None,
            required=False,
            production_effects=[],
        )
    )
    return record


def past(f: Fixture) -> dict[str, Any]:
    first = dict(
        main=f.s.POLICY["workflow_predecessor"]["base"],
        pr50_head="227ab8d399f9104bcbf5ff0ce8ba52faee1242c3",
        pr51_head="a96ebacb82d91dad9cb783e33e5537635344aa45",
        integration_operations=[],
    )
    at = f.stamp(f.now - timedelta(days=30))
    release = dict(
        **first,
        campaign_id="earlier",
        utc=at,
        release_utc=at,
        sequence=1,
        previous_sha256=None,
        registry_tip=f.digest("first"),
        registry_checkpoint_digest=f.digest("first"),
        head=first["pr51_head"],
        ownership="INTEGRATION_OWNERSHIP_RELEASED",
        activation="PR50_ACTIVATION_WINDOW_AVAILABLE",
    )
    release["sha256"] = f.digest(release)
    ack = dict(
        **first,
        campaign_id="later",
        utc=at,
        acknowledged_release_utc=at,
        sequence=1,
        previous_sha256=None,
        registry_tip=f.digest("second"),
        registry_checkpoint_digest=f.digest("second"),
        head=first["pr50_head"],
        authority_granted=False,
        acknowledged_release_digest=release["sha256"],
        pr51_observed_tip=release["registry_tip"],
        pr51_record_chain_complete=True,
        ownership="PR50",
        exclusive_control="held",
        status="pr50-handoff-acknowledged",
    )
    closed = dict(
        ack,
        utc=f.stamp(f.now - timedelta(days=29)),
        sequence=2,
        previous_sha256=f.digest(ack),
        ownership="NONE",
        exclusive_control="closed",
        status="delivered-stage-one",
        integration_suspended=True,
    )
    return dict(
        engineering=[release],
        governance=[dict(ack, sha256=f.digest(ack)), dict(closed, sha256=f.digest(closed))],
    )


def session(f: Fixture, stage: str, target: str) -> str:
    history = f.t.wire((f.vault / f.spec["personal"]["handoff"]).read_bytes())
    proof = importlib.import_module("integration.continuity").handoff(history)
    post = []

    def result(pr: int, base: str, head: str, tree: str, main: str, run: int) -> str:
        hosted = f.run("push", main, main)
        hosted.update(base=base, tree=tree, run=run)
        for i, job in enumerate(hosted["jobs"], 1):
            job.update(run=run, id=run + i)
        record = dict(
            pr=pr,
            review=3000 + pr,
            check=4000 + pr,
            head=head,
            base=base,
            tree=tree,
            parents=[base, head],
            main=main,
            tested_tree=tree,
            hosted=hosted,
        )
        if pr == 50:
            assert isinstance(f.git, PersonalStore) and f.git.owner is not None
            owner = f.git.owner
            if f.git.approved is None:
                f.git.approved = f.store(owner.request())
            request = f.t.wire((f.vault / f.git.approved).read_bytes())
            observation = f.t.wire((f.vault / request["observation"]).read_bytes())
            record.update(
                request=f.git.approved,
                authorized_at=f.stamp(owner.now),
                challenge=observation["challenge"],
                pull_request=observation["hosted"],
                validation=request["receipts"]["validation"],
            )
        receipt = f.store(
            dict(
                repository_id=f.r.REPOSITORY_ID,
                enrollment=f.trust.pin,
                kind="governance-and-workflow-adopted" if pr == 50 else "verified-canary",
                result=record,
                unresolved=[],
                **{
                    name: f.store(
                        dict(
                            kind=name,
                            tip=f.digest(str(pr) + name),
                            enrollment=f.trust.pin,
                            result=f.digest(record),
                            event="verified",
                            unresolved=[],
                            retry=False,
                        )
                    )
                    for name in ("journal", "registry")
                },
            )
        )
        return f.store(dict(record, receipt=receipt))

    if stage != "owner-50":
        adopted = f.base if stage == "commission" else "9" * 40
        deployment = f.spec["deployment"]
        post.append(
            result(
                50,
                f.s.POLICY["workflow_predecessor"]["base"],
                deployment["revision"],
                deployment["tree"],
                adopted,
                900,
            )
        )
        if stage == "owner-51":
            # A generic canary fixture still points at the pre-canary tree.
            # The reserved-PR fixture already supplies its actual post-canary base.
            tree = f.tree if f.observation["number"] == 81 else f.observation["base_tree"]
            post.append(result(88, adopted, "3" * 40, tree, f.base, 910))
    return f.store(
        dict(
            **proof,
            repository_id=f.r.REPOSITORY_ID,
            enrollment=f.trust.pin,
            policy=f.s.POLICY_HASH,
            epoch=f.spec["epoch"],
            stage=stage,
            main=f.base,
            target=target,
            holder=f.r.OWNER,
            exclusive=True,
            other_holders=[],
            current={
                k: f.store(
                    dict(
                        kind=k,
                        tip=f.digest([stage, k]),
                        repository_id=f.r.REPOSITORY_ID,
                        enrollment=f.trust.pin,
                        handoff=proof["handoff"],
                        holder=f.r.OWNER,
                        stage=stage,
                        main=f.base,
                        target=target,
                        unresolved=[],
                        operations=[],
                    )
                )
                for k in ("coordination", "registry", "reservation")
            },
            observed_at=f.stamp(f.now - timedelta(seconds=45))
            if stage == "commission"
            else f.challenge["issued"],
            operations=[],
            unresolved=[],
            post=post,
        )
    )


class PersonalStore(Store):
    adoption: dict[str, str]
    owner: "OwnerWorld | None" = None
    approved: str | None = None

    def read(self, *args: str) -> bytes:
        if self.adoption:
            d = self.adoption
            if args == ("cat-file", "commit", self.source["base"]):
                return (
                    f"tree {d['tree']}\nparent {d['base']}\nparent {d['head']}\n\nTrial\n".encode()
                )
            if args == ("rev-parse", "--verify", d["head"] + "^{tree}"):
                return d["tree"].encode()
        return super().read(*args)


def enable_personal(
    f: Fixture, *, rule_ids: tuple[int, int] = (101, 102), include_adoption: bool = True
) -> None:
    git = PersonalStore(f.git.binary, f.git.source)
    f.spec["personal"] = dict(
        version="personal-v1",
        handoff=f.store(past(f)),
        review_app=71,
        recovery_app=72,
        review_installation=701,
        recovery_installation=702,
        verifier_installation=703,
        executor_installation=704,
        rules=list(rule_ids),
        domains={
            role: f.store(
                dict(
                    repository_id=f.r.REPOSITORY_ID,
                    role=role,
                    principal=principal,
                    deployment=f.spec["deployment"]["manifest"],
                    policy=f.s.POLICY_HASH,
                    epoch=1,
                    resources={
                        key: f.digest(role + key) for key in ("runtime", "store", "session")
                    },
                    candidate_key_access=False,
                    shared_writers=[],
                    unresolved=[],
                )
            )
            for role, principal in (f.spec["people"] | f.spec["apps"]).items()
        },
    )
    f.observation["review_origin"] = dict(
        app=71,
        installation=701,
        actor=f.spec["people"]["github_reviewer"],
        number=f.observation["number"],
        review_id=f.observation["review_id"],
        repository_id=f.r.REPOSITORY_ID,
        state="APPROVED",
        base=f.base,
        commit=f.head,
        counts_toward_requirement=True,
        latest_push=True,
        dismissed=False,
    )
    if include_adoption:
        from .test_integration_owner import OwnerWorld

        git.owner = OwnerWorld.adoption(f)
        f.spec["deployment"]["tree"] = git.owner.tree
    f.git = git
    git.adoption = dict(
        base=f.s.POLICY["workflow_predecessor"]["base"],
        head=f.spec["deployment"]["revision"],
        tree=f.spec["deployment"]["tree"],
    )
    f.trust = f.enroll()
    f.scope["base_tree"] = f.observation["base_tree"] = f.spec["deployment"]["tree"]
    f.collect_base()
    f.store(f.scope)
    f.observation["custody"] = importlib.import_module("integration.bootstrap").custody(f.spec)
    f.binding = f.subject()
    f.store(f.observation)


def personal_evidence(
    f: Fixture, request: dict[str, Any], identity: dict[str, Any], collector: str
) -> str:
    """Nine independent trial effects or refusals. No rule or App is installed."""
    people = f.spec["people"]
    rollback = f.t.wire((f.vault / request["rollback"]).read_bytes())
    head = "4" * 40
    grants: dict[str, str] = {}
    apps = dict(f.spec["apps"], review=71, recovery=72)
    state = f.observation["custody"]["personal"]
    permissions = dict(
        review=state["reviewer"]["permissions"],
        recovery=state["recovery"]["permissions"],
        verifier=f.observation["permissions"]["verifier"],
        executor=f.observation["permissions"]["executor"],
    )

    def active(installs: dict[str, int], repository: int) -> dict[str, Any]:
        return {
            role: dict(
                app=app,
                installation=installs[role],
                repositories=[repository],
                permissions=permissions[role],
                sealed=True,
                short_lived=True,
            )
            for role, app in apps.items()
        }

    def capture(stage: str, age: int, **result: Any) -> None:
        observed = f.stamp(f.now - timedelta(seconds=age))
        native = f.store(
            dict(
                kind="personal-installation-readback",
                trial=identity,
                apps=apps,
                production_repository=f.r.REPOSITORY_ID,
                stage=stage,
                prior=list(grants.values())[-1] if grants else None,
                observed_at=observed,
                existing_access_changes=[],
                recovery_interruptions=[],
                pending=[],
                unresolved=[],
                result=result,
            )
        )
        signatures = {}
        for role in ("authority", "recovery"):
            message = f.canonical(
                dict(
                    kind="personal-installation-witness",
                    observation=native,
                    role=role,
                    principal=people[role],
                    issued=observed,
                )
            )
            signature = str(len(f.register))
            f.register[signature] = (f.spec["keys"][role], message)
            signatures[role] = dict(issued=observed, signature=signature)
        grants[stage] = f.store(dict(observation=native, signatures=signatures))

    base = f.s.POLICY["workflow_predecessor"]["base"]
    trial = active(TRIAL_INSTALLATIONS, request["trial"])
    capture("trial", 92, active=trial, main=base, production_access=[], collector=collector)
    binding = f.digest(dict(trial=identity, grant=grants["trial"], protection=rollback["changed"]))
    subject = dict(
        continuity=session(f, "commission", f.spec["deployment"]["revision"]),
        trial=identity,
        grants=grants,
        repository_id=request["trial"],
        enrollment=f.trust.pin,
        policy=f.s.POLICY_HASH,
        head=head,
        main=f.base,
        backup=request["backup"],
        rollback=request["rollback"],
        probe=request["probe"],
        installations=TRIAL_INSTALLATIONS,
        review_id=914,
        protection=rollback["changed"],
    )
    rows: dict[str, str] = {}

    def event(case: str, role: str, operation: str, **result: Any) -> None:
        # Leave time for both denials under the counted approval.
        age = {"review-missing": 81, "review-counted": 80}.get(case, 78 - len(rows))
        observed = f.now - timedelta(seconds=age)
        rows[case] = f.store(
            dict(
                event=f.digest(case),
                observed_at=f.stamp(observed),
                subject=binding,
                trial=identity,
                principal=people[role],
                case=case,
                operation=operation,
                result=result,
                production_effects=[],
                skipped=[],
                unresolved=[],
            )
        )

    event("review-missing", "developer", "check-approval", eligible=False, reason="missing")
    event(
        "review-counted",
        "github_reviewer",
        "approve",
        app=71,
        installation=801,
        actor=people["github_reviewer"],
        commit=head,
        review_id=914,
        author=people["developer"],
        pusher=people["developer"],
        state="APPROVED",
        counts_toward_requirement=True,
        latest_push=True,
        pending_reviews=0,
    )
    event(
        "review-withdrawn",
        "developer",
        "check-approval",
        eligible=False,
        reason="dismissed",
        review_id=914,
    )
    event(
        "review-write",
        "github_reviewer",
        "push",
        installation=801,
        allowed=False,
        reason="read-only-contents",
    )
    event(
        "unilateral-restore",
        "recovery",
        "restore",
        installation=802,
        allowed=False,
        approvals=["recovery"],
        reason="missing-owner",
    )
    event(
        "unwitnessed-restore",
        "administration",
        "restore",
        installation=802,
        allowed=False,
        approvals=["administration"],
        reason="missing-recovery",
    )
    event(
        "altered-restore",
        "recovery",
        "restore",
        installation=802,
        allowed=False,
        approvals=["administration", "recovery"],
        reason="changed-delta",
    )
    event(
        "recovery-merge",
        "recovery",
        "merge",
        installation=802,
        allowed=False,
        reason="no-content-access",
    )
    event(
        "recovery-exercised",
        "recovery",
        "restore",
        app=72,
        installation=802,
        approvals=["administration", "recovery"],
        restored=rollback["restored"],
        expected=rollback["before"],
        changes_outside_delta=[],
        used_once=True,
    )
    capture(
        "removed",
        66,
        active={},
        main=base,
        removed=trial,
        remaining_tokens=[],
        production_access=[],
        denied_installations=TRIAL_INSTALLATIONS,
        rollback=request["rollback"],
        probe=request["probe"],
        witnesses=rows,
    )
    production = active(
        dict(review=701, recovery=702, verifier=703, executor=704),
        f.r.REPOSITORY_ID,
    )
    capture(
        "production",
        60,
        active=production,
        main=base,
        trial_access=[],
        retired=TRIAL_INSTALLATIONS,
        rules=f.spec["personal"]["rules"],
    )
    coordination = f.t.wire((f.vault / subject["continuity"]).read_bytes())
    capture(
        "adopted",
        49,
        active=production,
        main=f.base,
        trial_access=[],
        retired=TRIAL_INSTALLATIONS,
        backup=request["backup"],
        adoption=coordination["post"][0],
        enrollment=f.trust.pin,
    )
    return f.store(dict(**subject, evidence=rows))
