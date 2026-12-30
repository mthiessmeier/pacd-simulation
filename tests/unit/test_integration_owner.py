"""Synthetic vault and in-memory signature oracle only. No credential or GitHub action."""

import copy
import hashlib
import importlib
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from .integration_fixtures import Fixture
from .integration_personal_fixtures import enable_personal, session
from .test_effective_integration_rules import fixture as rules
from .test_integration_validation import entry, read, replace

Document = dict[str, Any]


class OwnerWorld(Fixture):
    def __init__(self, tmp_path: Path, patch: pytest.MonkeyPatch, number: int):
        super().__init__(tmp_path, patch)
        enable_personal(self, rule_ids=(100, 101), include_adoption=number == 51)
        self._candidate(number)

    @classmethod
    def adoption(cls, fixture: Fixture) -> "OwnerWorld":
        """Build the #50 inputs before the canary adds its first test module."""
        owner = cls.__new__(cls)
        # Share the existing synthetic vault and signature oracle. Keep the
        # historical candidate independent of the later editable PR inputs.
        owner.__dict__.update(vars(fixture))
        owner.spec = copy.deepcopy(fixture.spec)
        owner.scope = copy.deepcopy(fixture.scope)
        owner.observation = copy.deepcopy(fixture.observation)
        owner.now = fixture.now - timedelta(seconds=51)
        owner.head = owner.spec["deployment"]["revision"]
        owner.challenge = dict(
            fixture.challenge,
            head=owner.head,
            issued=fixture.stamp(fixture.now - timedelta(seconds=59)),
            nonce=fixture.digest("governance challenge"),
        )
        owner.scope["head"] = owner.head
        owner.scope["changes"][0].update(commit=owner.head, commit_sha256=owner.digest(owner.head))
        owner.observation.update(head=owner.head, reviewed=owner.head, review_id=3050)
        owner.observation["review_origin"].update(commit=owner.head, review_id=3050)
        owner._candidate(50, historical=True)
        return owner

    def _candidate(self, number: int, *, historical: bool = False) -> None:
        self.owner = importlib.import_module("integration.owner")
        policy = self.s.POLICY
        self.old = policy["workflow_predecessor"]
        if number == 50:
            self.base = self.old["base"]
        self.challenge.update(mode="owner-preflight", number=number, base=self.base)
        branch = "stage-one-queue" if number == 50 else "quality-and-recovery"
        details, effective = rules(self.r)
        identities = dict(zip((100, 101), self.spec["personal"]["rules"], strict=True))
        for row in details:
            row["id"] = identities[row["id"]]
        for row in effective:
            row["ruleset_id"] = identities[row["ruleset_id"]]
        self.observation.update(
            number=number,
            author=self.r.OWNER,
            pusher=self.r.OWNER,
            head_ref=f"refs/heads/codex/{branch}-20261222",
            base=self.base,
            parents=[self.base, self.head],
            merge_base=self.base,
            challenge=self.challenge,
            rulesets=details,
            effective=effective,
            custody=importlib.import_module("integration.bootstrap").custody(self.spec),
            automation=dict(
                paused=True,
                revoked=True,
                drained=True,
                outstanding=[],
                prior_checks=[],
                uncertain_effects=[],
                reconciled=True,
            ),
        )
        self.observation["review_origin"].update(number=number, base=self.base)
        self.scope.update(
            lane="owner-governance" if number == 50 else "owner-engineering",
            base=self.base,
            parents=[self.base, self.head],
            side_images={},
            early_history=self.owner.EARLY[number],
        )
        self.inventories(number, historical=historical)
        if number == 50:
            self.spec["deployment"] = self.deployment(self.head, self.tree, self.spec["archive"])
            domains = self.spec["personal"]["domains"]
            for role, key in domains.items():
                domains[role] = self.store(
                    dict(read(self, key), deployment=self.spec["deployment"]["manifest"])
                )
            self.trust = self.enroll()
            self.observation["custody"] = importlib.import_module("integration.bootstrap").custody(
                self.spec
            )
        self.observation["continuity"] = session(self, f"owner-{number}", self.head)
        preview = self.preview(self.base, self.head, self.tree)
        self.observation.update(
            merge_commit=preview, hosted=self.run("pull_request", self.head, preview)
        )
        if historical:
            hosted = self.observation["hosted"]
            hosted["run"] = 880
            for i, job in enumerate(hosted["jobs"], 1):
                job.update(run=880, id=880 + i)
        self.observation["scope"] = self.store(self.scope)
        self.binding, self.legacy = self.owner._subject(
            self.trust, self.store(self.observation), self.now
        )

    def preview(self, first: str, second: str, tree: str) -> str:
        raw = f"tree {tree}\nparent {first}\nparent {second}\n\nSynthetic preview\n"
        self.observation["preview"] = self.save(raw)
        return hashlib.sha1(b"commit %d\0" % len(raw) + raw.encode()).hexdigest()

    def inventories(self, number: int, *, historical: bool = False) -> None:
        inventory = self.scope["inventory"]
        criteria = self.s.POLICY["criterion_integrity"]
        row = criteria["versions"][-1]
        inventory["criteria"] = dict(
            version=row["version"],
            state=row["state"],
            criteria=row["criteria"],
            source=criteria["source"],
            accepted=row["accepted"],
            approval=self.digest(row),
        )
        workflow = self.git.workflow_path
        active = self.save(self.git.workflow.decode())
        blob = hashlib.sha1(b"blob %d\0" % len(self.git.workflow) + self.git.workflow).hexdigest()
        paths = read(self, inventory["inputs"])
        paths[workflow] = ["100644", blob]
        inventory["line_counts"][workflow] = len(self.git.workflow.splitlines())
        change = self.scope["changes"][0]
        test = change["path"]
        if historical:
            # The canary introduces test_a.py. The prior reviewed deployment
            # instead adds a helper with no collected cases.
            del inventory["tests"][test], inventory["line_counts"][test], paths[test]
            test = change["path"] = "tests/unit/adoption_fixture.py"
            source = "def helper():\n    return True\n"
        else:
            source = "def test_a():\n    assert True\n"
        if number == 51:
            source += "def test_new():\n    assert True\n"
        change["sha256"] = self.save(source)
        identity = hashlib.sha1(b"blob %d\0" % len(source) + source.encode()).hexdigest()
        paths[test] = ["100644", identity]
        change["after"] = identity
        if not historical:
            inventory["tests"][test]["blob"] = identity
        inventory["line_counts"][test] = len(source.splitlines())
        inventory["inputs"] = self.store(paths)
        self.tree = self.owner._tree_id(paths)
        for data in (self.scope, self.observation):
            data.update(head_tree=self.tree, integration_tree=self.tree)
        base_tests = copy.deepcopy(inventory["tests"])
        change["tree"] = self.tree
        if number == 50:
            # One new Python file and exactly the pinned workflow transition.
            self.collect_base()
            del paths[test]
            if not historical:
                del base_tests[test]
            intermediate = self.owner._tree_id(paths)
            old = self.git.workflow.replace(
                b"    branches: ['**']\n"
                b"    types: [opened, synchronize, reopened, edited, ready_for_review]\n",
                b"    branches: [main]\n",
            )
            assert self.save(old.decode()) == self.old["sha256"]
            paths[workflow] = ["100644", hashlib.sha1(b"blob %d\0" % len(old) + old).hexdigest()]
            self.scope["changes"].insert(
                0,
                dict(
                    commit=self.old["merge"],
                    tree=intermediate,
                    path=workflow,
                    commit_sha256=self.digest("transition"),
                    before=paths[workflow][1],
                    after=blob,
                    mode="100644",
                    sha256=active,
                ),
            )
            workflow_record = dict(
                base=self.base,
                head=self.head,
                change=self.old["merge"],
                workflow=workflow,
                predecessor=self.old["sha256"],
                proposed=active,
                policy=self.s.POLICY_HASH,
                owner_disposition_required=True,
                authority_granted=False,
            )
        else:
            # An existing module gains tests. All old parameterized cases must remain.
            self.scope["changes"] = []
            self.collect_base()
            self.scope["changes"] = [change]
            paths[test] = ["100644", "7" * 40]
            base_tests[test]["blob"] = change["before"] = paths[test][1]
            inventory["tests"][test]["functions"].append("test_new")
            workflow_record = dict(main=self.base, path=workflow, sha256=active)
        self.scope.update(
            base_inputs=self.store(paths),
            base_tests=base_tests,
            workflow=self.store(workflow_record),
        )
        tree = self.owner._tree_id(paths)
        self.scope["base_tree"] = self.observation["base_tree"] = tree
        baseline = read(self, self.observation["base_collection"])
        self.observation["base_collection"] = self.store(dict(baseline, tree=tree))

    def protected_results(self, subject: Document, nodes: list[str], results: Document) -> Document:
        gates = super().protected_results(subject, nodes, results)
        baseline = read(self, self.observation["base_collection"])["result"]
        gates["legacy-compatibility"].update(passed=baseline, totals=self.totals(len(baseline)))
        return gates

    def request(self, bodies: Document | None = None) -> Document:
        if bodies is None:
            bodies = self.proofs()
        self.attachments(self.binding, bodies)
        keys = {r: self.save(self.sign(r, self.binding, b).decode()) for r, b in bodies.items()}
        if self.binding["pr"] == 50:
            for role in ("architecture", "failure", "authority"):
                review = self.store(
                    dict(
                        role=role,
                        principal=self.spec["people"][role],
                        subject=self.digest(self.binding),
                        history=self.binding["scope"],
                        validation=keys["validation"],
                        independent=True,
                        unresolved=[],
                        skipped=[],
                        disposition="pass",
                        counterexample=f"changed {role} principal",
                        consequence="stopped before dispatch",
                    )
                )
                keys[role] = self.save(self.sign(role, self.binding, dict(review=review)).decode())
        else:
            subject = dict(
                action="review-archived-note",
                subject=self.digest(self.binding),
                validation=keys["validation"],
                compatibility=keys["compatibility"],
            )
            historical = dict(
                revisions=[
                    "aa46a338c9b148f8f9d4c25ab8889b9718bf0866",
                    "551374c667e96ac923b22b79bcf0d882d83fe3a8",
                ],
                decisions="22453a03ec36a3742d078156233a3be3c9d2a556724d23fc94c14167d3799ba8",
                additional_note="ad123add6cabff7f6ea2ed87a4383c385ed3222c2c4902de17110d07ec25d020",
                original_refusal="unreviewed historical decision log",
                retained=True,
                changed_decisions=[],
                recheck="pass",
            )
            keys["archive"] = self.save(self.sign("compatibility", subject, historical).decode())
        matters = (
            {"governance": "adopt-governance-and-trust", "workflow": "adopt-pinned-workflow"}
            if self.binding["pr"] == 50
            else {
                "routine": "routine-engineering-only",
                "retired": "retain-retired-history-only",
                "archive": "adjudicate-engineering-note-only",
            }
        )
        decisions: Document = {}
        for matter, decision in matters.items():
            subject = dict(
                action="owner-preflight",
                matter=matter,
                subject=self.digest(self.binding),
                receipts=keys,
            )
            decisions[matter] = {}
            observed = self.stamp(self.now - timedelta(seconds=4))
            for role in ("administration", "recovery"):
                live = self.store(
                    dict(read(self, self.observation["continuity"]), observed_at=observed)
                )
                record = dict(
                    continuity=live,
                    **subject,
                    role=role,
                    principal=self.spec["people"][role],
                    observation=self.binding["observation"],
                    observed_at=observed,
                )
                body = dict(
                    decision=decision,
                    readback=self.store(record),
                    observed_at=observed,
                    continuity=live,
                )
                raw = self.sign(role, subject, body, issued=observed)
                decisions[matter][role] = self.save(raw.decode())
        return dict(observation=self.binding["observation"], receipts=keys, decisions=decisions)

    def proofs(self) -> Document:
        bodies = self.for_binding(self.binding)
        classification = bodies["classification"]
        classification["versions"] = self.binding["versions"]
        if self.binding["pr"] == 50:
            for name in (
                "trust-or-architecture",
                "integration-or-validation",
                "standing-authority",
            ):
                classification["effects"][name] = True
        return bodies


@pytest.fixture
def sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> OwnerWorld:
    return OwnerWorld(tmp_path, monkeypatch, 50)


@pytest.mark.parametrize("number", [50, 51])
def test_owner_replays_private_evidence_but_never_grants_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, number: int
) -> None:
    f = OwnerWorld(tmp_path, monkeypatch, number)
    request = f.request()
    before = set(f.vault.iterdir())
    result = f.owner.preflight(f.trust, request, f.now)
    assert result == dict(
        mode="offline",
        action="owner-preflight",
        pr=number,
        subject=f.digest(f.binding),
        authority_granted=False,
        retry=False,
        outstanding=[
            "live-git-and-github",
            "independent-review-and-custody",
            "live-evidence-check",
            *(["independent-historical-recheck"] if number == 51 else []),
            "one-time-owner-reservation",
            "post-merge-verification",
        ],
    )
    assert before == set(f.vault.iterdir())
    with pytest.raises(ValueError):
        f.v.replay_subject(f.trust, f.observation, f.challenge, f.scope)


@pytest.mark.negative
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("number", 52),
        ("number", 49),
        ("author", 44),
        ("pusher", 91),
        ("repository", "another/repository"),
        ("head_repository_id", 12),
        ("base_ref", "main"),
        ("head_ref", "refs/heads/replacement"),
        ("draft", True),
        ("main_protected", False),
        ("blockers", ["adverse"]),
        ("unresolved", ["open"]),
        ("mergeable", False),
        ("merge_base", "1" * 40),
        ("merge_commit", "2" * 40),
        ("head_tree", "8" * 40),
        ("reviewed", "1" * 40),
        ("review_state", "COMMENTED"),
        ("review_dismissed", True),
        ("last_push_approved", 1),
        ("reviewer", 3705277),
        ("review_id", False),
    ],
)
def test_owner_snapshot_ineligible(sample: OwnerWorld, field: str, value: object) -> None:
    f = sample
    f.observation[field] = value
    with pytest.raises(ValueError):
        f.owner._subject(f.trust, f.store(f.observation), f.now)


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "no-personal",
        "epoch",
        "expired",
        "canary",
        "withdrawn",
        "substituted-app",
        "self",
        "wrong-parents",
        "wrong-tree",
        "base",
        "wrong-run",
        "hosted-skip",
        "prior-grant",
        "unpaused",
        "in-flight",
        "pending",
        "excess-access",
        "rules",
        "ineffective",
        "wrong-ids",
        "workflow",
        "head",
        "missing-file",
        "base-test",
        "base-tree",
        "inventory-tree",
        "predecessor",
        "intermediate",
        "historical-blob",
        "lost-test",
        "criteria",
    ],
)
def test_owner_cannot_accept_an_unsafe_snapshot(sample: OwnerWorld, fault: str) -> None:
    f, d = sample, sample.observation
    match fault:
        case "no-personal":
            del f.spec["personal"]
            f.trust = f.enroll()
        case "epoch":
            f.challenge["epoch"] += 1
        case "expired":
            f.now += timedelta(hours=1)
        case "canary":
            f.challenge["mode"] = "canary"
        case "withdrawn":
            d["review_origin"]["counts_toward_requirement"] = False
        case "substituted-app":
            d["review_origin"]["installation"] += 1
        case "self":
            d["pusher"] = d["reviewer"]
        case "wrong-parents" | "wrong-tree":
            preview = (
                f.preview(f.head, f.base, f.tree)
                if fault == "wrong-parents"
                else f.preview(f.base, f.head, f.head)
            )
            d["merge_commit"] = d["hosted"]["tested"] = preview
        case "base":
            d["base"] = "1" * 40
        case "wrong-run":
            d["hosted"]["workflow_sha256"] = f.old["sha256"]
        case "hosted-skip":
            d["hosted"]["jobs"][0]["skips"] = 1
        case "prior-grant":
            d["automation"]["prior_checks"] = [77]
        case "unpaused":
            d["automation"]["paused"] = False
        case "in-flight":
            d["custody"]["in_flight"] = [50]
        case "pending":
            d["custody"]["merge_queue"] = [51]
        case "excess-access":
            d["permissions"]["developer"]["merge"] = True
        case "rules":
            d["rulesets"][0]["current_user_can_bypass"] = "always"
        case "ineffective":
            d["effective"].pop()
        case "wrong-ids":
            f.spec["personal"]["rules"] = [400, 500]
            f.trust = f.enroll()
        case "workflow":
            f.scope["changes"][0]["commit"] = "1" * 40
        case "head":
            f.scope["head"] = "2" * 40
        case "missing-file":
            f.scope["changes"].pop()
        case "base-test":
            f.scope["base_tests"].pop("tests/unit/test_metrics_isolation.py")
        case "base-tree":
            prior = read(f, f.scope["base_inputs"])
            del prior["README.md"]
            f.scope["base_inputs"] = f.store(prior)
        case "inventory-tree":
            inventory = f.scope["inventory"]
            paths = read(f, inventory["inputs"])
            paths["README.md"][1] = f.head
            inventory["inputs"] = f.store(paths)
        case "predecessor":
            (f.vault / f.old["sha256"]).write_bytes(b"changed old workflow")
        case "intermediate":
            f.scope["changes"][0]["tree"] = f.tree
        case "historical-blob":
            f.scope["changes"][-1]["sha256"] = f.store({"claim": "substitute"})
        case "lost-test":
            f.scope["inventory"]["tests"].pop("tests/unit/test_a.py")
        case "criteria":
            f.scope["inventory"]["criteria"]["accepted"] += 1
        case _:
            pytest.fail(fault)
    d["scope"] = f.store(f.scope)
    with pytest.raises(ValueError):
        f.owner._subject(f.trust, f.store(d), f.now)


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "governance",
        "workflow",
        "renamed",
        "same-signer",
        "second-purpose",
        "technical-swap",
        "late",
        "expired-recovery",
        "expired-owner",
        "signature",
        "predates-validation",
        "readback",
        "covered",
        "different-observation",
        "extra",
    ],
)
def test_owner_decisions_are_distinct_fresh_and_nontransferable(
    sample: OwnerWorld, fault: str
) -> None:
    f = sample
    request = f.request()
    decisions = request["decisions"]
    signed = decisions["workflow"]
    match fault:
        case "workflow" | "governance":
            del decisions[fault]
        case "renamed":
            decisions["routine"] = decisions.pop("workflow")
        case "same-signer":
            signed["recovery"] = signed["administration"]
        case "second-purpose":
            signed["recovery"] = decisions["governance"]["recovery"]
        case "technical-swap":
            request["receipts"] = f.request()["receipts"]
        case "late":
            f.now += timedelta(seconds=90)
        case "expired-recovery" | "expired-owner":
            role = "recovery" if fault == "expired-recovery" else "administration"
            msg = read(f, signed[role])["payload"]
            raw = f.sign(
                role,
                msg["subject"],
                msg["details"],
                issued=msg["issued"],
                expires=f.stamp(f.now),
            )
            signed[role] = f.save(raw.decode())
        case "signature":
            receipt = read(f, signed["recovery"])
            receipt["signature"] = read(f, signed["administration"])["signature"]
            signed["recovery"] = f.store(receipt)
        case "predates-validation" | "readback" | "covered":
            msg = read(f, signed["recovery"])["payload"]
            body = msg["details"]
            if fault == "readback":
                body["readback"] = f.store({"claim": True})
            elif fault == "covered":
                body["decision"] = "routine-engineering-only"
            else:
                body["observed_at"] = f.stamp(f.now - timedelta(seconds=10))
            raw = f.sign("recovery", msg["subject"], body, issued=body["observed_at"])
            signed["recovery"] = f.save(raw.decode())
        case "different-observation":
            f.observation["review_origin"]["review_id"] = f.observation["review_id"] = 777
            request["observation"] = f.store(f.observation)
        case "extra":
            request["permit"] = True
        case _:
            pytest.fail(fault)
    with pytest.raises(ValueError):
        f.owner.preflight(f.trust, request, f.now)


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "mixed",
        "unknown",
        "unreviewed",
        "skipped",
        "truncated",
        "omitted",
        "reused",
        "unexecuted",
        "scan",
        "missing-custody",
    ],
)
def test_even_authenticated_claims_need_complete_evidence(sample: OwnerWorld, fault: str) -> None:
    f = sample
    bodies = f.proofs()
    proof = bodies["compatibility"]["rerun"]
    match fault:
        case "mixed":
            bodies["classification"]["effects"]["formal-requirements"] = True
        case "unknown":
            bodies["classification"]["effects"]["uncertain"] = True
        case "unreviewed":
            bodies["classification"]["effects"]["standing-authority"] = False
        case "skipped":
            proof["gates"]["full-regression"]["skips"] = 1
        case "truncated":
            item = entry(f, proof, "full-regression")
            item["result"]["passed"].pop()
            replace(f, proof, "full-regression", item)
        case "omitted":
            del proof["gates"]["branch-coverage"]
        case "reused":
            bodies["behavior"]["rerun"] = proof
        case "unexecuted":
            bodies["behavior"]["unexecuted"] = ["compatibility"]
        case "scan":
            item = entry(f, proof, "secret-scan")
            item["transcript"]["stdout"] = "{}"
            replace(f, proof, "secret-scan", item)
        case "missing-custody":
            (f.vault / proof["gate_log"]).write_bytes(b"altered test fixture")
        case _:
            pytest.fail(fault)
    with pytest.raises(ValueError):
        f.owner.preflight(f.trust, f.request(bodies), f.now)


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["dropped", "reserved", "borrowed", "reclassified", "retired"])
def test_routine_requires_every_original_case_and_no_reserved_matter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    f = OwnerWorld(tmp_path, monkeypatch, 51)
    if fault == "dropped":
        # Every claimed test passes. The edited module lost the two original parameterizations.
        f.scope["inventory"]["tests"]["tests/unit/test_a.py"]["functions"] = ["test_new"]
        f.observation["scope"] = f.store(f.scope)
        f.binding, f.legacy = f.owner._subject(f.trust, f.store(f.observation), f.now)
    bodies = f.proofs()
    if fault == "reserved":
        bodies["classification"]["effects"]["integration-or-validation"] = True
    request = f.request(bodies)
    if fault == "retired":
        del request["decisions"]["retired"]
    if fault == "borrowed":
        request["decisions"]["workflow"] = request["decisions"].pop("routine")
    if fault == "reclassified":
        f.scope["changes"][0]["before"] = None
        request["observation"] = f.store({**f.observation, "scope": f.store(f.scope)})
    with pytest.raises(ValueError, match="original test case" if fault == "dropped" else None):
        f.owner.preflight(f.trust, request, f.now)


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault", ["decision", "borrowed", "review", "recheck", "changed", "missing", "note", "refusal"]
)
def test_engineering_archive_has_its_own_decision_and_recheck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    f = OwnerWorld(tmp_path, monkeypatch, 51)
    request = f.request()
    decisions = request["decisions"]
    receipts = request["receipts"]
    expected = None
    if fault == "decision":
        del decisions["archive"]
    elif fault == "borrowed":
        decisions["archive"]["recovery"] = decisions["retired"]["recovery"]
        expected = "substituted evidence"
    elif fault == "review":
        del receipts["archive"]
    else:
        payload = read(f, receipts["archive"])["payload"]
        details = payload["details"]
        if fault == "recheck":
            details["recheck"] = "inconclusive"
        elif fault == "changed":
            details["changed_decisions"] = ["approval"]
        elif fault == "missing":
            details["revisions"].pop()
        elif fault == "refusal":
            details["retained"] = False
        else:
            details["additional_note"] = f.digest("different")
        receipts["archive"] = f.save(f.sign("compatibility", payload["subject"], details).decode())
        expected = "unresolved historical refusal"
    with pytest.raises(ValueError, match=expected):
        f.owner.preflight(f.trust, request, f.now)


class EditedFinding(OwnerWorld):
    """The same fingerprint was observed on a path touched by this owner PR."""

    def scan(self, subject: Document, run: Document, invocation: Document) -> tuple[Document, str]:
        result, stdout = super().scan(subject, run, invocation)
        prior = read(self, result["baseline"])
        path = "tests/unit/test_a.py"

        def on_test_module(text: str) -> str:
            native = json.loads(text)
            item = native["results"].pop("README.md")[0]
            item.update(filename=path, line_number=1)
            native["results"][path] = [item]
            return json.dumps(native)

        prior["transcript"]["stdout"] = on_test_module(prior["transcript"]["stdout"])
        result["baseline"] = self.store(prior)
        decision = next(iter(result["dispositions"].values()))
        decision.update(line=1, investigation="Synthetic identifier in test module")
        key = self.digest([path, "Hex High Entropy String", "1" * 40])
        result["dispositions"] = {key: decision}
        return result, on_test_module(stdout)


def capture(f: OwnerWorld, proof: Document) -> Document:
    metadata = {k: v for k, v in proof.items() if k not in ("gates", "gate_log")}
    records = read(f, proof["gate_log"])["entries"]
    events = [f.canonical(dict(record=r, status="pass", skips=0, exceptions=[])) for r in records]
    service = importlib.import_module("integration.service")
    result: Document = service.capture(f.trust, f.binding, metadata, events, f.now)
    return result


def test_owner_capture_preserves_old_nodes_and_prior_scan_findings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    f = EditedFinding(tmp_path, monkeypatch, 51)
    bodies = f.proofs()
    for role in ("validation", "behavior", "compatibility"):
        proof = bodies[role] if role == "validation" else bodies[role]["rerun"]
        assert capture(f, proof) == proof
    result = f.owner.preflight(f.trust, f.request(bodies), f.now)
    assert result["authority_granted"] is result["retry"] is False


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["new", "lost", "moved", "role", "scope", "mode", "base"])
def test_owner_capture_rejects_unverified_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    f = EditedFinding(tmp_path, monkeypatch, 50 if fault == "new" else 51)
    proof = f.evidence(f.binding, "validation")
    expected = "invalid finding location"
    if fault in ("lost", "moved"):
        row = entry(f, proof, "secret-scan")
        native = json.loads(row["transcript"]["stdout"])
        if fault == "lost":
            native["results"].clear()
            row["result"]["dispositions"].clear()
        else:
            native["results"]["tests/unit/test_a.py"][0]["line_number"] = 2
            next(iter(row["result"]["dispositions"].values()))["line"] = 2
        row["transcript"]["stdout"] = json.dumps(native)
        replace(f, proof, "secret-scan", row)
        expected = "lost baseline finding"
    if fault == "role":
        proof["run"]["role"] = "administration"
        expected = "wrong producer"
    if fault == "scope":
        f.binding["scope"] = f.store({**f.scope, "base_tests": {}})
        expected = "unverified owner capture"
    if fault == "mode":
        f.binding["challenge"]["mode"] = "routine"
        expected = "ineligible capture route"
    if fault == "base":
        reference = f.observation["base_collection"]
        (f.vault / reference).write_bytes(b"lost collection")
        expected = "evidence mismatch"
    with pytest.raises(ValueError, match=expected):
        capture(f, proof)


@pytest.mark.parametrize(
    "fault",
    [
        "valid",
        "snapshot",
        "generator",
        "view",
        "base",
        "history",
        "omitted",
        "stale",
        "ledger-base",
        "ledger-input",
        "ledger-history-base",
        "ledger-reverted",
        "ledger-version",
        "ledger-digest",
        "ledger-inventory",
        "lost-guide",
        "lost-note",
        "changed-note",
        "governance-only",
        "engineering-only",
        "different-base-handoff",
        "decision-log",
    ],
)
def test_derived_queue_projection_requires_exact_ledger_only_delta(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    f = Fixture(tmp_path, monkeypatch)
    validate = importlib.import_module("integration.validation")
    snapshot = "status/owner_status.json"
    ledger = "status/REMAINING_SCOPE_RECONCILIATION.csv"
    handoff = "status/SESSION_HANDOFF.md"
    decisions = "status/DECISIONS.md"
    note = "docs/work_orders/PR51_ENGINEERING_NOTE.md"
    names = [
        snapshot,
        ledger,
        "tools/owner_queue.py",
        "tools/integration/criteria.py",
        "tools/integration/scope.py",
        "tools/integration/policy-v1.json",
        "docs/AUTONOMOUS_PHASES.md",
        "status/owner_history.json",
        "status/OWNER_ACTIONS.md",
        "status/ACCEPTANCE_QUEUE.md",
        "status/ACCEPTANCE_QUEUE.csv",
        "status/REQUIREMENTS_PROGRESS.md",
        "status/CAMPAIGN_INDEX.md",
        "status/INTEGRATION_STATUS.md",
        "status/CONTROL_ASSURANCE.md",
    ]
    base = {p: ["100644", f.digest(p)[:40]] for p in names}
    base["README.md"] = ["100644", "4d5655287604ff9f4cb9695e2c6fabaf9e6b2b4e"]
    base[ledger][1] = "1054e6edf83ac08c057d577c9e1b89cfb1af8fe6"
    base[handoff] = ["100644", "ec8b4e8212b7d92c4fb8e94602edaf96a412f93d"]
    base[decisions] = ["100644", "a1e707e66f6e2d613628c3238301d352997c7df3"]
    current = copy.deepcopy(base)
    changes: list[Document] = []
    scope = dict(changes=changes)

    def change(path: str, blob: str, content: str) -> None:
        changes.append(
            dict(
                path=path,
                mode="100644",
                before=current[path][1] if path in current else None,
                after=blob,
                sha256=content,
            )
        )
        current[path] = ["100644", blob]

    # The dated views are identical for the correct join and the reversion.
    change(
        ledger,
        "71c341dd736773b383aece30d60abb5dcc8abda5",
        "98d4a24fa8c201aa6da3ff6abe9edd9d714e833dfa8706212ccabd93a8cc7eba",
    )
    change(
        ledger,
        "614115b35d0cfe86a27b119838a155f4f54cb979",
        "ca45792e1c19244c722f73ddabefb1b30f32dbc05387b6e561d8a4e49ed784df",
    )
    change(
        decisions,
        "26268991f3d70adc16e080c5688e7af7caa18dd6",
        "589372ec6be67c990eabbaaad46345072251a8f6b835fea46dc95a152f204ab6",
    )
    change(
        decisions,
        base[decisions][1],
        "393e64e1036f7d651ade7e9ec027e6bbf95f0b1b97b68456c425ff5dce42a686",
    )
    change(
        handoff,
        "51018351054c8e58e9758fa06ed080cf317f461c",
        "7ea7122506970dfc58ad0341ac820069f4dc2b69614dce55ca6db4782cdeeaf6",
    )
    change(
        handoff,
        "295923755c9f54058d2d1463d8ec6450a6f90dd7",
        "488a171b3246154b1f59576fa1cc3e27bb927016e2dbecbe32f405329cb432c8",
    )
    change(
        "README.md",
        "994798f4b3e635e04ebd64ab4fac42a6d8994f01",
        "9ee414b027a2d4415ad2d0b5ab85d6aa0888a4f2801a614ae1704de8dbc5b0af",
    )
    if fault == "lost-guide":
        change(
            "README.md",
            base["README.md"][1],
            "9d4b995b2478dcfd6076b904f90c82e2f7ae7cd9349c8c5cb36bc5230fdff581",
        )
    change(
        note,
        "adac5100e2bf360afde0332cf497c3cbc2d84133",
        "ad123add6cabff7f6ea2ed87a4383c385ed3222c2c4902de17110d07ec25d020",
    )
    if fault == "snapshot":
        current[snapshot][1] = f.head
    if fault == "stale":
        changes[:] = [row for row in changes if row["path"] != ledger]
        change("status/ACCEPTANCE_QUEUE.csv", f.tree, f.digest("changed view"))
    if fault == "omitted":
        changes[:] = [dict(path="README.md")]
        current = copy.deepcopy(base)
    if fault == "ledger-base":
        base[ledger][1] = "a5ad265fa7386ee4c49b5eef2d5ee5f01af8fed0"
    if fault == "ledger-input":
        changes[0]["sha256"] = f.digest("unreviewed engineering source")
    if fault == "ledger-history-base":
        changes[0]["before"] = f.head
    if fault == "ledger-reverted":
        change(
            ledger,
            base[ledger][1],
            "71d6ef3db8120be75f4609e98879b3bbd911a17705114ee2c234804f0b14d2ea",
        )
    if fault == "ledger-version":
        changes[1]["after"] = base[ledger][1]
    if fault == "ledger-digest":
        changes[1]["sha256"] = f.digest("substitute")
    if fault == "ledger-inventory":
        current[ledger] = base[ledger]
    if fault == "lost-note":
        changes.pop()
        del current[note]
    if fault == "changed-note":
        change(
            note,
            "1f162449d7a63aed50530cddedff1041cbb5cfc5",
            "4ad92c93333feceb62e995eb3e85ce77ad335f91789e11a86fd5c786fc9b70e1",
        )
    if fault == "governance-only":
        change(
            handoff,
            base[handoff][1],
            "81707139284ff74891ac9c84b27c9a7ca44ed72d3c5a48e7368224a87a2e9d41",
        )
    if fault == "engineering-only":
        change(handoff, changes[4]["after"], changes[4]["sha256"])
    if fault == "different-base-handoff":
        base[handoff][1] = f.head
    if fault == "decision-log":
        change(decisions, changes[2]["after"], changes[2]["sha256"])
    if fault == "generator":
        current["tools/owner_queue.py"][1] = f.head
    if fault == "view":
        del current["status/CONTROL_ASSURANCE.md"]
    if fault == "base":
        del base["status/ACCEPTANCE_QUEUE.md"]
    if fault == "history":
        changes.append(dict(path="status/owner_history.json"))
    if fault == "valid":
        assert validate._owner_projection(scope, base, current) is None
    else:
        with pytest.raises(ValueError):
            validate._owner_projection(scope, base, current)


@pytest.mark.negative
@pytest.mark.parametrize("field", ["revision", "tree"])
def test_proposed_deployment_matches_governance_candidate(sample: OwnerWorld, field: str) -> None:
    f = sample
    current = f.spec["deployment"]
    candidate = dict(current)
    candidate[field] = "9" * 40
    f.spec["deployment"] = f.deployment(candidate["revision"], candidate["tree"], f.spec["archive"])
    domains = f.spec["personal"]["domains"]
    for role, key in domains.items():
        domains[role] = f.store(dict(read(f, key), deployment=f.spec["deployment"]["manifest"]))
    trust = f.enroll()
    with pytest.raises(ValueError, match="different proposed deployment"):
        f.owner._subject(trust, f.store(f.observation), f.now)


@pytest.mark.negative
def test_owner_must_observe_again_after_review(sample: OwnerWorld) -> None:
    f = sample
    request = f.request()
    owner = request["decisions"]["workflow"]
    signed = read(f, owner["administration"])["payload"]
    observed = f.stamp(f.now - timedelta(seconds=5))
    initial = read(f, f.observation["continuity"])
    key = f.store(dict(initial, observed_at=observed))
    old = signed["details"]
    report = f.store(dict(read(f, old["readback"]), observed_at=observed, continuity=key))
    body = dict(old, readback=report, observed_at=observed, continuity=key)
    raw = f.sign("administration", signed["subject"], body, issued=signed["issued"])
    owner["administration"] = f.save(raw.decode())
    with pytest.raises(ValueError, match="stale or incomplete owner decision"):
        f.owner.preflight(f.trust, request, f.now)
