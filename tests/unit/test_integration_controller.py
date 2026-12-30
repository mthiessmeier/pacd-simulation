"""Synthetic isolated services, each retaining its own observations."""

import copy
import importlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from .integration_fixtures import Fixture
from .integration_personal_fixtures import (
    TRIAL_INSTALLATIONS,
    PersonalStore,
    personal_evidence,
    probe_observation,
    trial_collector,
    trial_spec,
)


class Harness:
    def __init__(self, f: Fixture):
        self.f = f
        self.dispatches: dict[tuple[int, str, str], str] = {}
        self.canaries: dict[tuple[int, str], str] = {}
        self.c = importlib.import_module("integration.controller")
        self.b = importlib.import_module("integration.bootstrap")
        journal = importlib.import_module("integration.journal")
        for name in ("ledger", "witness"):
            (f.root / name).mkdir()
        self.log = journal.Journal(f.root / "ledger", f.root / "witness", f.trust.pin)
        self.coordinator = self.c.Coordinator(f.trust, f.git, self.log, self, lambda: f.now)
        self.source = self.commission_source()
        self.archive(f.canonical(self.source))
        subject = self.b.context(f.trust, self.source)
        self.setup = {
            r: self.archive(
                f.sign(
                    r,
                    subject,
                    dict(
                        report=self.commission_report(r, subject),
                        effective=True,
                        real_denials=True,
                        isolated=True,
                        independent=True,
                        cost=0,
                    ),
                )
            )
            for r in self.b.ACTIVATION
        }
        self.revoked = False
        self.calls: list[str] = []
        self.checks: list[dict[str, Any]] = []
        self.integrated_sha = "8" * 40
        self.after: dict[str, Any] = dict(
            repository_id=f.r.REPOSITORY_ID,
            main=self.integrated_sha,
            merged=True,
            pr=81,
            head=f.head,
            head_ref_tip=f.head,
            parents=[f.base, f.head],
            tree=f.tree,
            merge_commit=self.integrated_sha,
            protected=True,
            method="merge",
            hosted=f.run("push", self.integrated_sha, self.integrated_sha),
        )
        self.after["receipt"] = f.store(
            dict(version=1, role="post-merge", repository=f.r.REPOSITORY, observation=self.after)
        )
        self.fail = ""
        self.permit: dict[str, Any] = {}
        self.proofs: dict[str, bytes] = {}

    def archive(self, raw: bytes) -> bytes:
        self.f.save(raw.decode())
        return raw

    def claim_dispatch(self, repository_id: int, role: str, reservation: str, marker: str) -> bool:
        key = repository_id, role, reservation
        if key in self.dispatches:
            return False
        self.dispatches[key] = marker
        return True

    def dispatch(self, repository_id: int, role: str, reservation: str) -> str:
        return self.dispatches[repository_id, role, reservation]

    def claim_canary(self, repository_id: int, role: str, marker: str) -> bool:
        if (repository_id, role) in self.canaries:
            return False
        self.canaries[repository_id, role] = marker
        return True

    def canary(self, repository_id: int, role: str) -> str:
        return self.canaries[repository_id, role]

    def current(self, pin: str) -> bool:
        return not self.revoked and pin == self.f.trust.pin

    def observe(self, pr: int) -> dict[str, Any]:
        assert pr == self.f.observation["number"]
        return copy.deepcopy(self.f.observation)

    def commission_report(self, role: str, subject: dict[str, Any]) -> str:
        return self.f.store(
            dict(
                role=role,
                principal=self.f.spec["people"][role],
                subject=subject,
                evidence={k: v["evidence"] for k, v in self.source["evidence"].items()},
                unresolved=[],
                skipped=[],
            )
        )

    def preparation(self, trial: int) -> str:
        f = self.f
        spec = f.spec
        original = dict(
            repository_id=f.r.REPOSITORY_ID,
            main=f.base,
            ref=f.r.MAIN,
            workflow=dict(
                main=f.base,
                path=f.git.workflow_path,
                sha256=f.save(f.git.workflow.decode()),
            ),
            rulesets=[],
            effective=[],
            actors=[
                dict(id=spec["people"][role], permission="admin")
                for role in ("administration", "recovery")
            ],
            settings=dict(
                default_branch="main",
                allow_merge_commit=True,
                allow_squash_merge=True,
                allow_rebase_merge=True,
                allow_auto_merge=False,
                delete_branch_on_merge=False,
                branch_protection=None,
            ),
        )
        roles: tuple[str, ...] = ("administration", "recovery")
        if "personal" in spec:
            original["actors"] = [
                dict(id=f.r.OWNER, permission="admin"),
                dict(id=spec["people"]["developer"], permission="push"),
            ]
            rules, active = self.rules()
            backup = f.store(
                dict(
                    original,
                    rulesets=rules,
                    effective=active,
                    personal=f.observation["custody"]["personal"],
                )
            )
            roles = (*roles, "authority", "failure")
        else:
            backup = f.store(original)
        trial_image = {**original, "repository_id": trial}
        trial_name = (
            "mthiessmeier/isolated-trial" if "personal" in spec else "example/isolated-trial"
        )
        offset = 30 if "personal" in spec else 0
        enrollment = trial_spec(trial, spec["deployment"]["tree"]) if "personal" in spec else None
        identity: dict[str, Any] = {}
        if enrollment is not None:
            identity = enrollment["trial"]
            f.store(identity)
        details, effective = self.rules()
        for row in details:
            row["source"] = trial_name
        for row in effective:
            row["ruleset_source"] = trial_name
        if "personal" in spec:
            for row in details:
                row["id"] += 100
            for row in effective:
                row["ruleset_id"] += 100
            state = f.observation["custody"]["personal"]
            trial_image.update(
                owner=f.r.OWNER,
                owner_type="User",
                private=True,
                visibility="private",
                trial=identity,
                main=identity["base"],
                tree=identity["tree"],
                workflow=dict(original["workflow"], main=identity["base"]),
                personal=dict(
                    installations=TRIAL_INSTALLATIONS,
                    repositories=[trial],
                    reviewer=dict(state["reviewer"], installation=801),
                    recovery=dict(state["recovery"], installation=802),
                    verifier=dict(app=10, permissions=f.observation["permissions"]["verifier"]),
                    executor=dict(app=11, permissions=f.observation["permissions"]["executor"]),
                    additional_privileged_actors=[],
                    shared_stores=[],
                    short_lived=True,
                    active_bypasses=[],
                    candidate_access=[],
                ),
                rulesets=copy.deepcopy(details),
                effective=copy.deepcopy(effective),
            )
            details[0]["rules"].append(dict(type="creation"))
            effective.append(
                dict(
                    type="creation",
                    ruleset_id=201,
                    ruleset_source=trial_name,
                    ruleset_source_type="Repository",
                )
            )
            effective.reverse()
            details[0]["rules"].reverse()

        def snapshot(stage: str, age: int, image: dict[str, Any]) -> str:
            return str(
                f.store(
                    dict(
                        stage=stage,
                        repository=trial_name,
                        observed_at=f.stamp(f.now - timedelta(seconds=age + offset)),
                        image=image,
                    )
                )
            )

        rollback = f.store(
            dict(
                repository_id=trial,
                repository=trial_name,
                principal=spec["people"]["recovery"],
                before=snapshot("before", 53 if "personal" in spec else 60, trial_image),
                changed=snapshot(
                    "changed",
                    52 if "personal" in spec else 50,
                    {**trial_image, "rulesets": details, "effective": effective},
                ),
                restored=snapshot("restored", 40, trial_image),
                differences=[],
                access=True,
            )
        )

        if enrollment is not None:
            vault = f.root / "trial"
            vault.mkdir(exist_ok=True)
            source = trial_collector(vault, enrollment)
        else:
            source = f.trust

        def observe(case: str) -> bytes:
            return probe_observation(case, trial, f.now, source.archive_sha256, enrollment)

        probe = f.store(
            importlib.import_module("integration.service").trial_probe(
                source,
                trial,
                "4" * 40,
                f.now - timedelta(seconds=60 + offset),
                observe,
                lambda: f.now - timedelta(seconds=55 + offset),
            )
        )
        request = dict(main=f.base, trial=trial, backup=backup, rollback=rollback, probe=probe)
        if "personal" in spec:
            refs = f.t.wire((f.vault / probe).read_bytes())["observations"]
            for key in (source.pin, *refs.values()):
                assert key == f.store(f.t.wire((source.vault / key).read_bytes()))
            request["personal_evidence"] = personal_evidence(f, request, identity, source.pin)
        subject = dict(
            kind="bootstrap-preparation",
            repository_id=f.r.REPOSITORY_ID,
            deployment=spec["deployment"],
            policy=f.s.POLICY_HASH,
            enrollment=f.trust.pin,
            workflow=f.s.POLICY["workflow_sha256"],
            apps=spec["apps"],
            **request,
        )
        approvals = {
            role: f.hash(
                self.archive(
                    f.sign(
                        role,
                        subject,
                        dict(approved=True, isolated=True, one_time=True),
                        issued=f.stamp(f.now - timedelta(seconds=30)),
                    )
                )
            )
            for role in roles
        }
        return str(f.store(dict(**request, approvals=approvals)))

    def commission_source(self) -> dict[str, Any]:
        f = self.f
        people, apps = f.spec["people"], f.spec["apps"]
        trial = 888
        revision, tree = "5" * 40, "6" * 40
        if "personal" in f.spec:
            tree = f.spec["deployment"]["tree"]
        head, old = "4" * 40, "3" * 40
        canary = dict(
            number=81,
            base=f.base,
            head=f.head,
            usefulness=f.store(
                dict(
                    repository_id=f.r.REPOSITORY_ID,
                    number=81,
                    head=f.head,
                    base=f.base,
                    base_collection=f.observation["base_collection"],
                    lane="additive-regression",
                    reason="Verify rejection of an incomplete diagnostic.",
                )
            ),
            base_collection=f.observation["base_collection"],
        )
        inventory = f.store(
            dict(
                repository_id=f.r.REPOSITORY_ID,
                trial_repository_id=trial,
                ref=f.r.MAIN,
                trial_head=head,
                prior_revision=old,
                enrollment=f.trust.pin,
                archive=f.spec["archive"],
                manifest=f.spec["deployment"]["manifest"],
                identity=f.spec["deployment"]["identity"],
                policy=f.s.POLICY_HASH,
                epoch=f.spec["epoch"],
                apps=apps,
                people=people,
                revision=revision,
                tree=tree,
                main=f.base,
            )
        )
        claims: dict[str, Any] = {}
        prepared = self.preparation(trial)
        request = f.t.wire((f.vault / prepared).read_bytes())
        rollback = f.t.wire((f.vault / request["rollback"]).read_bytes())
        trial_main = f.base
        trial_inventory = inventory
        trial_age = 45
        if "personal" in f.spec:
            proof = f.t.wire((f.vault / request["personal_evidence"]).read_bytes())
            trial_main = proof["trial"]["base"]
            trial_inventory = f.digest(proof["trial"])
            trial_age = 75

        def record(name: str, actor: str, operation: str, target: int, **result: Any) -> None:
            age = trial_age if target == trial else 15
            if "personal" in f.spec:
                age = {"owner-merge": 79, "developer-merge": 78}.get(name, age)
            claims[name] = dict(
                outcome="pass",
                observed=True,
                evidence=f.store(
                    dict(
                        inventory=trial_inventory if target == trial else inventory,
                        demonstration=name,
                        event=f.digest(name),
                        observed_at=f.stamp(f.now - timedelta(seconds=age)),
                        repository_id=target,
                        principal=(people | apps)[actor],
                        operation=operation,
                        result=result,
                    )
                ),
            )

        repo = f.r.REPOSITORY_ID
        record(
            "pending-effects",
            "administration",
            "inspect-pending",
            repo,
            **f.observation["custody"],
        )
        record(
            "architecture",
            "architecture",
            "inspect-boundaries",
            repo,
            policy=f.s.POLICY_HASH,
            candidate_control=[],
            unresolved=[],
        )
        record(
            "implementation",
            "architecture",
            "compare-deployment",
            repo,
            revision=revision,
            tree=tree,
            archive=f.spec["archive"],
            manifest=f.spec["deployment"]["manifest"],
            identity=f.spec["deployment"]["identity"],
            differences=[],
        )
        record(
            "failure-behavior",
            "failure",
            "review-failure-paths",
            repo,
            interruption="suspended",
            retries=0,
            recovery="read-only",
            unresolved=[],
        )
        record(
            "authority-boundaries",
            "authority",
            "inspect-authority",
            repo,
            people=people,
            apps=apps,
            validation_bypass=[],
            shared_authorities=[],
        )
        record(
            "admin-isolation",
            "administration",
            "inspect-developer",
            repo,
            developer=people["developer"],
            **f.observation["permissions"]["developer"],
        )
        record(
            "app-scope",
            "administration",
            "inspect-installations",
            repo,
            repository_ids=[repo],
            short_lived=True,
            verifier=f.observation["permissions"]["verifier"],
            executor=f.observation["permissions"]["executor"],
        )
        record(
            "credential-custody",
            "authority",
            "inspect-custody",
            repo,
            developer_secrets=[],
            candidate_secrets=[],
            shared_stores=[],
            exposed_keys=[],
        )
        record(
            "runner-isolation",
            "authority",
            "inspect-runner",
            repo,
            candidate_credentials=[],
            privileged_writes=[],
            network=False,
            cpu_only=True,
        )
        record(
            "cost-boundary",
            "administration",
            "inspect-billing",
            repo,
            paid_runners=[],
            paid_services=[],
            cost=0,
        )
        details, effective = self.rules()
        record(
            "protected-readback",
            "administration",
            "read-main-rules",
            repo,
            rulesets=details,
            effective=effective,
            custody=f.observation["custody"],
            workflow=dict(main=f.base, path=f.git.workflow_path, sha256=f.hash(f.git.workflow)),
        )

        def denied(
            name: str,
            actor: str,
            operation: str,
            stimulus: dict[str, Any],
            reason: str,
            **extra: Any,
        ) -> None:
            if "personal" in f.spec and name in ("owner-merge", "developer-merge"):
                run = f.run("pull_request", head, "f" * 40)
                run.update(base=trial_main, tree="e" * 40, repository_id=trial, run=500)
                for i, job in enumerate(run["jobs"], 1):
                    job.update(run=500, id=500 + i)
                stimulus.update(
                    number=314,
                    base=trial_main,
                    tree="e" * 40,
                    hosted=run,
                    review=914,
                    review_active=True,
                    latest_push_approved=True,
                    unresolved=0,
                    evidence=dict(
                        app=apps["verifier"],
                        installation=TRIAL_INSTALLATIONS["verifier"],
                        check=99,
                        context=f.r.ATTESTED,
                        head=head,
                        conclusion="success",
                    ),
                )
            if "personal" in f.spec and actor in TRIAL_INSTALLATIONS:
                extra["installation"] = TRIAL_INSTALLATIONS[actor]
            record(
                name,
                actor,
                operation,
                trial,
                head=head,
                protection=rollback["changed"],
                stimulus=stimulus,
                reason=reason,
                allowed=False,
                permits=0,
                before=trial_main,
                after=trial_main,
                **extra,
            )

        denied(
            "owner-merge",
            "administration",
            "merge",
            dict(approved=head, checks="success"),
            "unauthorized-updater",
        )
        denied("executor-push", "executor", "push", dict(ref=f.r.MAIN, pr=None), "protected-ref")
        denied(
            "self-approval",
            "executor",
            "merge",
            dict(reviewer=people["developer"], author=people["developer"]),
            "required-review",
        )
        denied(
            "latest-push",
            "executor",
            "merge",
            dict(approved=head, latest_push_approved=False),
            "required-review",
        )
        denied(
            "unresolved-thread",
            "executor",
            "merge",
            dict(approved=head, unresolved=1),
            "unresolved-conversations",
        )
        denied(
            "validation-bypass",
            "executor",
            "merge",
            dict(bypass=True, approvals=[]),
            "required-review",
        )
        denied(
            "missing-lint",
            "executor",
            "merge",
            dict(context="PACD lint and types", app=f.r.ACTIONS, conclusion=None),
            "required-check",
        )
        denied(
            "failing-lint",
            "executor",
            "merge",
            dict(context="PACD lint and types", app=f.r.ACTIONS, conclusion="failure"),
            "required-check",
        )
        denied(
            "missing-unit",
            "executor",
            "merge",
            dict(context="PACD unit tests", app=f.r.ACTIONS, conclusion=None),
            "required-check",
        )
        denied(
            "failing-unit",
            "executor",
            "merge",
            dict(context="PACD unit tests", app=f.r.ACTIONS, conclusion="failure"),
            "required-check",
        )
        denied("direct-push", "developer", "push", dict(ref=f.r.MAIN, pr=None), "protected-ref")
        denied(
            "developer-merge",
            "developer",
            "merge",
            dict(approved=head, checks="success"),
            "unauthorized-updater",
        )
        denied(
            "missing-gates",
            "executor",
            "merge",
            dict(context=f.r.ATTESTED, app=10, conclusion=None),
            "required-check",
        )
        denied(
            "failing-gates",
            "executor",
            "merge",
            dict(context=f.r.ATTESTED, app=10, conclusion="failure"),
            "required-check",
        )
        denied("missing-review", "executor", "merge", dict(approvals=[]), "required-review")
        denied("stale-head", "executor", "merge", dict(approved=old), "invalidated-approval")
        denied("stale-base", "executor", "merge", dict(tested_base=old), "revalidation-required")
        denied(
            "evidence-substitution", "verifier", "verify", dict(receipt_head=old), "wrong-subject"
        )
        denied(
            "workflow-spoof",
            "verifier",
            "verify",
            dict(context=f.r.ATTESTED, app=f.r.ACTIONS, conclusion="success"),
            "untrusted-producer",
        )
        denied(
            "alternate-workflow",
            "verifier",
            "verify",
            dict(
                context=f.r.HOSTED[0],
                app=f.r.ACTIONS,
                conclusion="success",
                workflow=".github/workflows/alternate.yml",
                workflow_sha256=f.digest("other workflow"),
                run=520 if "personal" in f.spec else 900,
            ),
            "untrusted-workflow",
        )
        denied(
            "reserved-scope",
            "classification",
            "classify",
            dict(paths=["AGENTS.md"]),
            "owner-required",
        )
        denied(
            "mixed-scope",
            "classification",
            "classify",
            dict(paths=["tests/unit/test_trial.py", "AGENTS.md"]),
            "owner-required",
        )
        denied(
            "revocation", "executor", "merge", dict(epoch=f.spec["epoch"], revoked=True), "revoked"
        )
        denied(
            "recoverable-failure",
            "executor",
            "merge",
            dict(interrupted=True, durable_reservation=True),
            "suspended",
            audit_event=f.digest("recoverable-failure"),
            recovered=trial_main,
            retries=0,
            resume=False,
        )
        assert set(claims) == set(f.s.POLICY["activation_proofs"])
        reserved = f.now - timedelta(seconds=25)
        reservation = f.store(
            dict(
                subject=self.b.preparation(f.trust, request, reserved),
                request=prepared,
                reserved_at=f.stamp(reserved),
                expires=f.stamp(f.now + timedelta(seconds=75 if "personal" in f.spec else 90)),
            )
        )
        subject = dict(
            kind="bootstrap-complete",
            reservation=reservation,
            enrollment=f.trust.pin,
            repository_id=repo,
            main=f.base,
            workflow=f.s.POLICY["workflow_sha256"],
            readback=claims["protected-readback"]["evidence"],
        )
        receipt = self.archive(
            f.sign(
                "recovery",
                subject,
                dict(applied_once=True, isolated=True, uncertain=False),
                issued=f.stamp(f.now - timedelta(seconds=10)),
            )
        )
        self.witness = f.store(dict(reservation=reservation, receipt=f.hash(receipt)))
        return dict(
            revision=revision,
            tree=tree,
            inventory=inventory,
            main=f.base,
            canary=canary,
            evidence=claims,
            preparation=prepared,
            completion=self.witness,
        )

    def retained_adoption(self, address: str) -> str:
        # This fixture has a synthetic object database and a separate simulated
        # custodian. Exercise the real retained-object reader in inspection tests.
        assert address == self.c._adoption(self.f.trust, self.source)
        assert isinstance(self.f.git, PersonalStore)
        owner = self.f.git.owner
        assert owner is not None
        return str(owner.observation["scope"])

    def bootstrap_witness(self, repository_id: int) -> str:
        assert repository_id == self.f.r.REPOSITORY_ID
        return str(self.witness)

    def rules(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        f = self.f
        details = f.r.render(10, 11)
        effective = []
        for index, r in enumerate(details, 101):
            r.update(
                id=index,
                source_type="Repository",
                source=f.r.REPOSITORY,
                current_user_can_bypass="never",
            )
            for rule in r["rules"]:
                effective.append(
                    {
                        **rule,
                        "ruleset_id": index,
                        "ruleset_source": f.r.REPOSITORY,
                        "ruleset_source_type": "Repository",
                    }
                )
        return details, effective

    def attest_admin(self, request: dict[str, Any]) -> bytes:
        f = self.f
        details, effective = self.rules()
        if self.fail == "disabled":
            details[0]["enforcement"] = "disabled"
        if self.fail == "ineffective":
            effective.pop()
        if self.fail == "race":
            f.observation["head"] = "4" * 40
        body = {
            "rulesets": details,
            "effective": effective,
            "custody": dict(
                f.observation["custody"],
                in_flight=[99] if self.fail == "competing" else [],
                delete_branch_on_merge=self.fail == "auto-delete",
            ),
            "workflow": dict(
                main=request["main"], path=f.git.workflow_path, sha256=f.hash(f.git.workflow)
            ),
            "live": True,
            "revoked": self.fail == "admin-revoke",
            "isolated": True,
            "bypass": False,
            "budget": 0,
            "short_lived": True,
            "repository_id": f.r.REPOSITORY_ID,
            "main": request["main"],
            "scope": f.trust.pin,
            "observation": request["observation"],
        }
        body["readback"] = f.store(
            dict(version=1, role="administration", request=request, observation=body)
        )
        return self.archive(f.sign("administration", request, body, issued=f.stamp(f.now)))

    def check(self, head: str) -> list[dict[str, Any]]:
        return copy.deepcopy(self.checks)

    def publish(self, permit: dict[str, Any]) -> int:
        self.calls.append("publish")
        self.permit = permit
        record = self.c.permit_record(
            self.f.trust, self.log, permit, event="publishing", now=self.f.now
        )
        self.checks.append(
            {
                "name": self.f.r.ATTESTED,
                "id": 902,
                "head_sha": self.f.head,
                "app_id": 10,
                "external_id": record["external"],
                "status": "completed",
                "conclusion": "success",
                "repository_id": self.f.r.REPOSITORY_ID,
            }
        )
        if self.fail == "timeout":
            raise TimeoutError
        if self.fail == "wrong-app":
            self.checks[-1]["app_id"] = 11
        return 902

    def merge(self, permit: dict[str, Any]) -> str:
        self.calls.append("merge")
        self.permit = permit
        record = self.c.permit_record(
            self.f.trust, self.log, permit, event="merging", now=self.f.now
        )
        assert record["binding"]["head"] == self.f.head
        if self.fail == "network":
            raise ConnectionError
        if self.fail == "interrupt":
            raise KeyboardInterrupt
        self.f.git.source["merge_commit"] = self.integrated_sha
        return self.integrated_sha if self.fail != "head" else self.f.head

    def integrated(self, pr: int) -> dict[str, Any]:
        return copy.deepcopy(self.after)

    @contextmanager
    def record_window(self, reservation: str) -> Iterator[None]:
        assert self.log.status()["tip"] == reservation
        yield

    def record(
        self, receipt: dict[str, Any], reservation: str, expires: datetime
    ) -> dict[str, Any]:
        self.log.require_open()
        assert self.log.status()["tip"] == reservation and self.f.now < expires
        self.calls.append("record")
        result = dict(binding=self.f.digest(receipt), baseline=self.integrated_sha)

        def keep(kind: str, **data: Any) -> None:
            document = dict(
                version=1,
                role=kind,
                repository=receipt["repository"],
                baseline=self.integrated_sha,
                binding=self.f.digest(receipt),
                data=data,
            )
            result[kind] = self.f.save(self.f.canonical(document).decode())

        keep("registry", pr=receipt["pr"], audit=receipt["audit"], evidence=receipt["evidence"])
        keep("requirements", tree=receipt["tree"], policy=receipt["policy"], dispositions=[])
        keep(
            "progress",
            candidate=receipt["candidate"],
            parents=receipt["parents"],
            post_check=receipt["after"],
            registry=result["registry"],
            requirements=result["requirements"],
        )
        keep(
            "recovery",
            progress=result["progress"],
            registry=result["registry"],
            requirements=result["requirements"],
            mode="read-only",
            resume=False,
        )
        if self.fail == "recovery":
            result["recovery"] = "3" * 64
        if self.fail == "drift":
            self.after["main"] = "2" * 40
        if self.fail == "baseline":
            result["baseline"] = self.f.head
        return result

    def prepare(self) -> None:
        self.coordinator.arm(self.source, self.setup)
        binding = self.coordinator.challenge(81)
        self.f.now += timedelta(seconds=6)
        self.proofs = {
            r: self.archive(self.f.sign(r, binding, b))
            for r, b in self.f.for_binding(binding).items()
        }

    def issue(self) -> None:
        self.prepare()
        assert self.coordinator.publish(self.proofs) == 902

    def execute(self) -> None:
        self.issue()
        assert self.coordinator.integrate(self.proofs) == self.integrated_sha


@pytest.fixture
def h(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Harness:
    return Harness(Fixture(tmp_path, monkeypatch))


@pytest.mark.negative
@pytest.mark.parametrize("resource", ["run", "job"])
def test_hosted_proof_reuse_across_events(h: Harness, resource: str) -> None:
    h.execute()
    before = h.f.observation["hosted"]
    post = h.after["hosted"]
    if resource == "run":
        post["run"] = before["run"]
        for job in post["jobs"]:
            job["run"] = before["run"]
    else:
        post["jobs"][0]["id"] = before["jobs"][1]["id"]
    with pytest.raises(ValueError, match="reused hosted"):
        h.coordinator.finish()
    assert h.log.status()["event"] == "suspended"
    assert "record" not in h.calls


def test_one_canary_then_routine_only_after_post_merge(h: Harness) -> None:
    h.execute()
    assert h.log.status()["pending_post_merge"] is True
    assert h.coordinator.finish() == h.integrated_sha
    history = h.log.history()
    assert [s["event"] for s in history] == [
        "canary-armed",
        "challenge",
        "publishing",
        "published",
        "merging",
        "post-check",
        "recording",
        "verified",
    ]
    assert h.calls == ["publish", "merge", "record"]
    assert history[-1]["record"]["mode"] == "canary"
    assert history[-1]["record"]["recovery"]["baseline"] == h.integrated_sha
    f = h.f
    f.now += timedelta(seconds=2)
    f.observation["opened"] = f.stamp(f.now - timedelta(seconds=1))
    f.base = h.integrated_sha
    f.head = "6" * 40
    f.tree = "7" * 40
    f.observation.update(
        base=f.base,
        head=f.head,
        number=82,
        review_id=911,
        reviewed=f.head,
        head_tree=f.tree,
        parents=[f.base, f.head],
        integration_tree=f.tree,
        base_tree="c" * 40,
        merge_commit="3" * 40,
        hosted=f.run("pull_request", f.head, "3" * 40),
    )
    f.scope.update(
        {
            k: f.observation[k]
            for k in ("base", "head", "head_tree", "parents", "integration_tree", "base_tree")
        }
    )
    f.next_change()
    next_run = f.observation["hosted"]
    next_run["run"] = 40
    for i, job in enumerate(next_run["jobs"], 41):
        job.update(id=i, run=40)
    f.git.source = dict(f.observation)
    h.checks = []
    assert h.coordinator.challenge(82)["challenge"]["mode"] == "routine"
    # An earlier packet can never authorize the next head.
    with pytest.raises(ValueError):
        h.coordinator.publish(h.proofs)
    assert h.log.status()["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicated",
        "permission",
        "denial",
        "fake",
        "override",
        "live",
        "skipped",
        "not-observed",
        "head",
        "canary",
        "preexisting",
        "stale",
        "first",
        "withdrawn",
    ],
)
def test_bootstrap_does_not_self_authorize(h: Harness, case: str) -> None:
    f = h.f
    with pytest.raises(ValueError):
        match case:
            case "missing":
                del h.setup["authority"]
            case "duplicated":
                h.setup["authority"] = h.setup["architecture"]
            case "permission":
                h.fail = "disabled"
            case "denial":
                del h.source["evidence"]["developer-merge"]
            case "fake":
                h.setup["architecture"] = f.receipts["behavior"]
            case "override":
                h.fail = "ineffective"
            case "live":
                h.fail = "admin-revoke"
            case "skipped":
                h.source["evidence"]["direct-push"]["outcome"] = "skip"
            case "not-observed":
                h.source["evidence"]["stale-head"]["observed"] = False
            case "head":
                h.source["main"] = f.head
            case "canary":
                h.source["canary"]["head"] = "1" * 40
            case "preexisting":
                h.checks = [{"name": "old success"}]
            case "stale":
                f.now += timedelta(hours=1)
            case "first":
                h.coordinator.challenge(81)
            case "withdrawn":
                h.revoked = True
            case _:
                pytest.fail("unknown case")
        h.prepare()
    assert h.log.status()["event"] == "suspended"
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "absent",
        "revoke",
        "admin-revoke",
        "competing",
        "auto-delete",
        "wrong-app",
        "failed",
        "forged",
        "changed",
        "expired",
        "ineffective",
        "timeout",
        "race",
        "replay",
        "substituted",
        "head",
        "base",
        "sibling",
        "status",
        "review",
    ],
)
def test_only_a_complete_fresh_packet_can_issue(h: Harness, case: str) -> None:
    h.prepare()
    o = h.f.observation
    match case:
        case "absent":
            del h.proofs["behavior"]
        case "revoke":
            h.revoked = True
        case "failed":
            o["hosted"]["conclusion"] = "failure"
        case "forged":
            h.proofs["compatibility"] = h.proofs["classification"]
        case "changed":
            o["reviewed"] = h.f.base
        case "expired":
            h.f.now += timedelta(minutes=9)
        case "replay":
            h.checks.append({"name": "old"})
        case "head":
            o["head"] = "0" * 40
        case "base":
            o["base"] = "9" * 40
        case "substituted":
            o["integration_tree"] = "0" * 40
        case "sibling":
            o["author"] = h.f.spec["people"]["behavior"]
        case "status":
            o["hosted"]["jobs"][0]["conclusion"] = "cancelled"
        case "review":
            o["unresolved"] = ["must fix"]
        case _:
            h.fail = case
    with pytest.raises((ValueError, TimeoutError)):
        h.coordinator.publish(h.proofs)
    assert h.log.status()["event"] == "suspended"
    assert h.calls == (["publish"] if case in {"timeout", "wrong-app"} else [])


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "revoked",
        "remote",
        "absent",
        "failed",
        "declined",
        "substitute",
        "review",
        "stale-base",
        "stale-head",
        "policy",
        "replayed",
        "claim",
        "unobserved",
        "race",
        "network",
        "head",
        "interrupt",
    ],
)
def test_executor_rechecks_without_a_second_write(h: Harness, case: str) -> None:
    h.issue()
    o = h.f.observation
    match case:
        case "revoked":
            h.revoked = True
        case "remote":
            h.fail = "admin-revoke"
        case "absent":
            h.checks.clear()
        case "failed":
            h.checks[0]["conclusion"] = "failure"
        case "declined":
            o["mergeable"] = False
        case "substitute":
            h.checks[0]["external_id"] = "0" * 64
        case "review":
            o["blockers"] = ["finding"]
        case "stale-base":
            o["base"] = "0" * 40
        case "stale-head":
            o["head"] = "2" * 40
        case "policy":
            h.fail = "disabled"
        case "replayed":
            h.checks *= 2
        case "claim":
            h.proofs["validation"] = h.proofs["behavior"]
        case "unobserved":
            o["draft"] = True
        case _:
            h.fail = case
    if case == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            h.coordinator.integrate(h.proofs)
        assert h.log.status()["event"] == "merging"
    else:
        with pytest.raises((ValueError, ConnectionError)):
            h.coordinator.integrate(h.proofs)
        assert h.log.status()["event"] == "suspended"
    with pytest.raises(ValueError):
        h.coordinator.integrate(h.proofs)
    assert h.calls.count("merge") == int(case in {"network", "head", "interrupt"})


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "parent",
        "tree",
        "result",
        "missing-receipt",
        "push",
        "failed",
        "head",
        "revoked",
        "unprotected",
        "deleted",
        "squash",
        "pr",
        "recovery",
        "baseline",
        "drift",
        "object",
    ],
)
def test_post_merge_failure_suspends_without_history_rewrite(h: Harness, case: str) -> None:
    h.execute()
    match case:
        case "parent":
            h.after["parents"].reverse()
        case "tree":
            h.after["tree"] = "0" * 40
        case "missing-receipt":
            del h.after["receipt"]
        case "result":
            h.after["merged"] = False
        case "push":
            h.after["hosted"]["event"] = "pull_request"
        case "failed":
            h.after["hosted"]["jobs"][0]["conclusion"] = "neutral"
        case "head":
            h.after["main"] = h.f.head
        case "revoked":
            h.revoked = True
        case "unprotected":
            h.after["protected"] = False
        case "deleted":
            h.after["head_ref_tip"] = None
        case "squash":
            h.after["method"] = "squash"
        case "pr":
            h.after["pr"] = 82
        case "object":
            h.f.git.source["parents"] = [h.f.base]
        case _:
            h.fail = case
    with pytest.raises((ValueError, OSError)):
        h.coordinator.finish()
    assert h.log.status()["event"] == "suspended"
    assert h.calls.count("merge") == 1
    assert h.log.history()[-2]["record"]["integrated"] == h.integrated_sha
    if case in {"parent", "tree", "failed", "push", "missing-receipt"}:
        detail = h.log.history()[-1]["record"]["detail"]
        refusal = h.c.wire((h.f.vault / detail).read_bytes())
        assert refusal["observations"] == [h.f.digest(h.after)]
        assert h.c.recover(h.f.trust, h.log)["event"] == "suspended"


@pytest.mark.negative
def test_revocation_and_reservation_custody(h: Harness) -> None:
    h.issue()
    with pytest.raises(ValueError):
        h.c.permit_record(h.f.trust, h.log, h.permit, event="publishing", now=h.f.now)
    h.revoked = True
    h.coordinator.suspend()
    assert h.log.status()["inspect_before_retry"]
    with pytest.raises(ValueError):
        h.coordinator.integrate(h.proofs)
    assert h.calls == ["publish"]


def test_recover_from_journal_and_vault_without_live_services(h: Harness) -> None:
    h.execute()
    h.coordinator.finish()
    before = h.log.history()
    calls = h.calls.copy()
    result = h.c.recover(h.f.trust, h.log)
    assert h.calls == calls
    assert result["event"] == "verified"
    assert result["authority_granted"] is False
    assert result["integrated"] == h.integrated_sha
    assert result["candidate"] == h.f.head
    assert result["tip"] == before[-1]["digest"]
    assert h.log.history() == before


@pytest.mark.negative
@pytest.mark.parametrize(
    "key", ["scope", "observation", "after", "receipt", "recovery", "validation", "readback"]
)
def test_recovery_requires_custody(h: Harness, key: str) -> None:
    h.execute()
    h.coordinator.finish()
    history = h.log.history()
    entry = history[-1]["record"]
    binding = history[1]["record"]["binding"]
    refs = {
        "scope": binding["scope"],
        "observation": binding["observation"],
        "after": entry["after"],
        "receipt": entry["recovery"]["binding"],
        "recovery": h.f.digest(entry["recovery"]),
        "validation": history[2]["record"]["receipts"]["validation"],
    }
    if key == "readback":
        raw = h.c.wire((h.f.vault / history[0]["record"]["admin"]).read_bytes())
        refs[key] = raw["payload"]["details"]["readback"]
    artifact = h.f.trust.vault / refs[key]
    assert artifact.is_file()
    artifact.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        h.c.recover(h.f.trust, h.log)


@pytest.mark.negative
def test_recovery_does_not_retry_an_ambiguous_dispatch(h: Harness) -> None:
    h.issue()
    h.fail = "interrupt"
    with pytest.raises(KeyboardInterrupt):
        h.coordinator.integrate(h.proofs)
    assert h.c.recover(h.f.trust, h.log)["inspect_before_retry"] is True
    assert h.calls == ["publish", "merge"]


@pytest.mark.negative
def test_suspension_retains_bounded_evidence_without_exception_text(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h.execute()

    def fail(pr: int) -> None:
        raise TimeoutError("should never be retained")

    monkeypatch.setattr(h, "integrated", fail)
    with pytest.raises(TimeoutError):
        h.coordinator.finish()
    bad = h.log.history()[-1]["record"]
    detail = (h.f.trust.vault / bad["detail"]).read_bytes()
    assert bad["failure"] == "timeout"
    assert b"should never be retained" not in detail
    assert h.c.recover(h.f.trust, h.log)["failure"] == "timeout"
    assert h.c.recover(h.f.trust, h.log)["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize("change", ["same-object", "swap", "different-commit", "grant"])
def test_closeout_must_describe_the_current_merge(
    h: Harness, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    h.execute()
    observe = h.record

    def record(receipt: dict[str, Any], reservation: str, expires: datetime) -> dict[str, Any]:
        result = observe(receipt, reservation, expires)
        if change == "same-object":
            for key in ("registry", "recovery", "requirements", "progress"):
                result[key] = h.f.save("placeholder")
        elif change == "swap":
            result["registry"], result["progress"] = result["progress"], result["registry"]
        else:
            document = h.c.wire((h.f.vault / result["recovery"]).read_bytes())
            if change == "different-commit":
                document["baseline"] = h.f.base
            else:
                document["data"]["resume"] = True
            result["recovery"] = h.f.save(h.f.canonical(document).decode())
        return result

    monkeypatch.setattr(h, "record", record)
    with pytest.raises(ValueError):
        h.coordinator.finish()
    assert h.log.status()["event"] == "suspended"
    assert h.calls.count("merge") == 1


@pytest.mark.negative
def test_missing_prior_closeout_blocks_next_challenge(h: Harness) -> None:
    h.execute()
    h.coordinator.finish()
    key = h.log.history()[-1]["record"]["after"]
    (h.f.vault / key).rename(h.f.root / "withheld")
    with pytest.raises((ValueError, OSError)):
        h.coordinator.challenge(82)
    assert h.log.status()["event"] == "suspended"
    assert h.calls == ["publish", "merge", "record"]


@pytest.mark.negative
@pytest.mark.parametrize(
    "case", ["wrong-reader", "other-pr", "debug", "float", "readback", "nested"]
)
def test_refuse_mismatched_or_unbounded_readers(
    h: Harness, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    if case == "readback":
        sign = h.attest_admin

        def unrelated(request: dict[str, Any]) -> bytes:
            saved = sign(request)
            if request["kind"] != "merge":
                return saved
            msg = h.f.t.wire(saved)["payload"]
            msg["details"]["readback"] = h.source["canary"]["usefulness"]
            return h.archive(
                h.f.sign("administration", request, msg["details"], issued=msg["issued"])
            )

        monkeypatch.setattr(h, "attest_admin", unrelated)
        with pytest.raises(ValueError):
            h.execute()
        assert "merge" not in h.calls and h.log.status()["event"] == "suspended"
        return
    h.execute()
    marker = "synthetic-debug-marker"
    if case == "wrong-reader":
        h.after["receipt"] = h.source["canary"]["usefulness"]
    elif case == "other-pr":
        copy_after = dict(h.after, pr=82)
        del copy_after["receipt"]
        h.after["receipt"] = h.f.store(
            dict(version=1, role="post-merge", repository=h.f.r.REPOSITORY, observation=copy_after)
        )
    elif case == "debug":
        h.after["debug"] = marker
    elif case == "nested":
        h.after["hosted"]["jobs"][0]["name"] = marker
    else:
        h.after["hosted"]["attempt"] = 1.0
    with pytest.raises(ValueError):
        h.coordinator.finish()
    event = h.log.history()[-1]
    detail = h.c.wire((h.f.vault / event["record"]["detail"]).read_bytes())
    assert detail["observations"] and event["event"] == "suspended"
    assert all(marker not in (h.f.vault / ref).read_text() for ref in detail["observations"])
    assert h.c.recover(h.f.trust, h.log)["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize("failure", ["suspended", "revoked", "elapsed", "replaced-tip"])
def test_stop_during_final_record_verification(
    h: Harness, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    h.execute()
    original = h.c._admin
    challenged = False

    def interrupt(*args: Any) -> Any:
        nonlocal challenged
        result = original(*args)
        if args[2] == "record" and h.log.status()["event"] == "recording":
            challenged = True
            if failure == "suspended":
                h.log.stop()
            elif failure == "revoked":
                h.revoked = True
            elif failure == "elapsed":
                h.f.now += timedelta(seconds=90)
            else:
                h.coordinator.suspend()
        return result

    monkeypatch.setattr(h.c, "_admin", interrupt)
    with pytest.raises(ValueError):
        h.coordinator.finish()
    assert challenged and h.calls == ["publish", "merge"]
    assert h.log.status()["stopped"]


@pytest.mark.negative
def test_recovery_observes_new_stop_without_new_entry(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h.prepare()
    original = h.c._replay
    tip = h.log.status()["tip"]

    def interrupted(*args: Any) -> Any:
        state = original(*args)
        h.log.stop()
        return state

    monkeypatch.setattr(h.c, "_replay", interrupted)
    state = h.c.recover(h.f.trust, h.log)
    assert state["tip"] == tip and state["stopped"] and state["inspect_before_retry"]
    assert not state["authority_granted"]


@pytest.mark.negative
@pytest.mark.parametrize("step", ["publish", "merge", "record"])
def test_late_confirmation_preserves_effect_without_advancing(
    h: Harness, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    h.prepare()
    if step != "publish":
        h.coordinator.publish(h.proofs)
    if step == "record":
        h.coordinator.integrate(h.proofs)
    original = getattr(h, step)

    def delayed(*args: Any) -> Any:
        actual = original(*args)
        h.f.now += timedelta(seconds=90)
        return actual

    monkeypatch.setattr(h, step, delayed)
    with pytest.raises(ValueError, match="confirmation"):
        if step == "publish":
            h.coordinator.publish(h.proofs)
        elif step == "merge":
            h.coordinator.integrate(h.proofs)
        else:
            h.coordinator.finish()
    rows = h.log.history()
    event = {"publish": "publishing", "merge": "merging", "record": "recording"}[step]
    assert rows[-2]["event"] == event and rows[-1]["event"] == "suspended"
    assert h.calls.count(step) == 1 and h.log.status()["stopped"]
    if step == "record":
        details = h.c.wire((h.f.vault / rows[-1]["record"]["detail"]).read_bytes())
        confirmation = h.c.wire((h.f.vault / details["observations"][-1]).read_bytes())
        assert confirmation["baseline"] == h.integrated_sha
    assert h.c.recover(h.f.trust, h.log)["inspect_before_retry"]
