"""Fail closed on stale, untrusted or incomplete technical review packets."""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from .integration_fixtures import Fixture


@pytest.fixture
def f(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    return Fixture(tmp_path, monkeypatch)


def test_candidate_binds_every_role_and_artifact(f: Fixture) -> None:
    assert len(f.verify()) == 64
    assert f.binding["tested"] == f.observation["merge_commit"]
    assert f.binding["scope"] == f.digest(f.scope)
    assert f.binding["parents"] == [f.base, f.head]
    assert f.binding["inventory"] == f.scope["inventory"]
    assert f.binding["validation_scope"] == f.digest(
        dict(
            policy=f.s.POLICY_HASH,
            gates=f.s.POLICY["mandatory_gates"],
            inventory=f.scope["inventory"],
        )
    )
    assert f.t.wire(f.trust.raw) == f.spec


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "key",
        "actor",
        "owner",
        "pin",
        "archive",
        "policy",
        "epoch",
        "ssh",
        "app",
        "developer",
        "first",
        "boolean",
        "key-format",
        "unknown",
        "privileged",
        "git",
    ],
)
def test_untrusted_enrollment(f: Fixture, case: str) -> None:
    s = f.spec
    match case:
        case "key":
            s["keys"]["behavior"] = s["keys"]["compatibility"]
        case "actor":
            s["people"]["behavior"] = s["people"]["compatibility"]
        case "owner":
            s["people"]["administration"] = 33
        case "pin":
            s["epoch"] = 2
        case "archive":
            s["archive"] = "other"
        case "policy":
            s["policy"] = "a" * 64
        case "epoch":
            s["epoch"] = 0
        case "ssh":
            f.ssh.write_bytes(b"changed")
        case "app":
            s["apps"]["verifier"] = 11
        case "developer":
            s["people"]["developer"] = s["people"]["github_reviewer"]
        case "first":
            s["first_pr"] = 48
        case "boolean":
            s["people"]["developer"] = True
        case "key-format":
            s["keys"]["behavior"] += "\n"
        case "unknown":
            s["keys"]["other"] = f.key(33)
        case "privileged":
            s["people"]["developer"] = s["apps"]["verifier"]
        case "git":
            f.git.binary.write_bytes(b"changed")
        case _:
            pytest.fail("unknown case")
    with pytest.raises(ValueError):
        if case == "pin":
            f.t.Trust(f.canonical(s), f.trust.pin, s["archive"], f.ssh, f.vault).config()
        else:
            f.trust = f.enroll()
            f.subject()


@pytest.mark.negative
@pytest.mark.parametrize(
    "raw", [b"{}", b'{"a":1,"a":1}\n', b"[]\n", b'{"n":1.0}\n', b"\xff", b"NaN\n"]
)
def test_malformed_wire(f: Fixture, raw: bytes) -> None:
    with pytest.raises(ValueError):
        f.t.wire(raw)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "app",
        "job",
        "duplicate",
        "absent",
        "producer",
        "source",
        "attempt",
        "failed",
        "neutral",
        "skipped",
        "cancelled",
        "no-job",
        "tested",
        "branch",
        "reviewer",
        "author",
        "stale",
        "approval",
        "dismissed",
        "comment",
        "last-push",
        "unknown-review",
        "missing-last-push",
        "open",
        "fork",
        "protected",
        "draft",
        "findings",
        "thread",
        "permissions",
        "merge",
        "base",
        "counterfeit",
        "policy",
        "epoch",
        "ack",
        "number",
        "prior",
        "old",
        "mixed",
        "canary",
        "last",
        "slot",
        "reversed",
        "tree",
        "preview",
        "checkout",
        "id",
        "historical",
        "phase",
        "grant",
    ],
)
def test_live_observation_mismatch(f: Fixture, case: str) -> None:
    o = f.observation
    run = o["hosted"]
    jobs = run["jobs"]
    job = jobs[0]
    match case:
        case "app":
            run["app"] = 1
        case "job":
            job["run"] = 1
        case "duplicate":
            jobs[1] = job
        case "absent":
            jobs.pop()
        case "producer":
            job["app"] = 1
        case "source":
            run["workflow"] = "substituted.yml"
        case "attempt":
            job["attempt"] = True
        case "failed":
            run["conclusion"] = "failure"
        case "neutral":
            job["conclusion"] = "neutral"
        case "skipped":
            job["skips"] = 1
        case "cancelled":
            job["conclusion"] = "cancelled"
        case "no-job":
            job["status"] = "requested"
        case "tested":
            run["tested"] = f.head
        case "branch":
            o["base_ref"] = "refs/heads/fork"
        case "reviewer":
            o["reviewer"] = o["author"]
        case "author":
            o["author"] = o["reviewer"]
        case "stale":
            o["reviewed"] = f.base
        case "approval":
            o["review_id"] = None
        case "dismissed":
            o["review_dismissed"] = True
        case "comment":
            o["review_state"] = "COMMENTED"
        case "last-push":
            o["last_push_approved"] = False
        case "unknown-review":
            o["review_dismissed"] = 0
        case "missing-last-push":
            del o["last_push_approved"]
        case "open":
            o["state"] = "closed"
        case "fork":
            o["head_repository_id"] = 1
        case "protected":
            o["main_protected"] = False
        case "draft":
            o["draft"] = True
        case "findings":
            o["blockers"] = ["adverse"]
        case "thread":
            o["unresolved"] = ["open"]
        case "permissions":
            o["permissions"]["developer"]["admin"] = True
        case "merge":
            o["permissions"]["developer"]["merge"] = True
        case "base":
            o["base"] = "f" * 40
        case "counterfeit":
            o["head"] = "f" * 40
        case "policy":
            run["workflow_sha256"] = "1" * 64
        case "epoch":
            f.challenge["epoch"] = 2
        case "ack":
            f.challenge["nonce"] = "0" * 64
        case "number":
            f.challenge["number"] = 100
        case "prior":
            o["opened"] = "2029-12-31T23:58:00Z"
        case "old":
            o["number"] = f.challenge["number"] = 50
        case "mixed":
            f.scope["changes"].append({"path": "another"})
        case "canary":
            f.scope["lane"] = "offline-reader"
        case "last":
            o["pusher"] = o["reviewer"]
        case "slot":
            f.challenge["head"] = f.base
        case "reversed":
            o["parents"] = o["parents"][::-1]
        case "tree":
            o["integration_tree"] = f.base
        case "preview":
            f.git.source["parents"] = [f.head, f.base]
        case "checkout":
            run["tree"] = f.base
        case "id":
            jobs[1]["id"] = job["id"]
        case "historical":
            o["opened"] = f.spec["activated_after"]
        case "phase":
            f.challenge["mode"] = "developer"
        case "grant":
            o["permissions"]["executor"]["checks"] = "write"
        case _:
            pytest.fail("unknown case")
    with pytest.raises(ValueError):
        f.subject()


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "tamper",
        "fake",
        "duplicate",
        "shared",
        "missing",
        "issuer",
        "unresolved",
        "expires",
        "future",
        "early",
        "long",
        "same-report",
        "receipt",
        "stale",
        "candidate",
        "relabeled",
        "before",
        "consumed",
        "workflow",
        "class",
        "absent-review",
        "partial",
        "test-skip",
        "skip",
        "failed",
        "no-coverage",
        "gate-missing",
        "scope",
        "gate",
        "explicit",
        "mixed",
        "hidden",
        "issue",
        "extra",
        "denied",
        "unavailable",
        "no-file",
        "changed",
        "incomplete",
        "zero",
        "deselected",
        "cpu",
        "isolated",
        "report",
        "replayed",
        "moved",
        "substituted",
        "tree",
        "expired",
    ],
)
def test_receipts(f: Fixture, case: str) -> None:
    assert f.receipts  # Issue before adversarial edits to the binding or details.
    role = "behavior"
    b = f.bodies[role]
    v = f.bodies["validation"]
    c = f.bodies["classification"]
    g = v["gates"]["deterministic-replay"]
    other = "compatibility"
    msg: dict[str, object] = {}
    match case:
        case "tamper":
            wire = json.loads(f.receipts[role])
            wire["payload"]["expires"] = f.stamp(f.now + timedelta(seconds=45))
            f.receipts[role] = f.canonical(wire)
        case "fake":
            wire = json.loads(f.receipts[role])
            wire["signature"] = "never issued"
            f.receipts[role] = f.canonical(wire)
        case "duplicate":
            f.receipts[role] = f.receipts[other]
        case "shared":
            f.receipts[role] = f.sign(other, f.binding, b)
        case "missing":
            del f.receipts["classification"]
        case "issuer":
            msg.update(issuer=f.spec["people"][other])
        case "unresolved":
            msg.update(unresolved=["blocked"])
        case "expires":
            msg.update(expires=f.stamp(f.now))
        case "future":
            msg.update(issued=f.stamp(f.now + timedelta(seconds=1)))
        case "early":
            msg.update(issued=f.stamp(f.now - timedelta(seconds=31)))
        case "long":
            msg.update(expires=f.stamp(f.now + timedelta(hours=2)))
        case "same-report":
            b["artifact"] = f.bodies[other]["artifact"]
        case "receipt":
            f.receipts["unknown"] = f.receipts[role]
        case "stale":
            msg.update(enrollment="0" * 64)
        case "candidate":
            f.binding["head"] = "0" * 40
        case "relabeled":
            msg.update(disposition="neutral")
        case "before":
            f.now -= timedelta(seconds=45)
        case "consumed":
            f.now += timedelta(hours=3)
        case "workflow":
            c["effects"]["integration-or-validation"] = True
        case "class":
            v["class"] = "REPORTABLE"
        case "absent-review":
            del f.receipts[other]
        case "partial":
            b["positive"] = False
        case "test-skip":
            b["skipped"] = 1
        case "skip":
            v["regression"]["skipped"] = 1
        case "failed":
            v["regression"]["failed"] = 1
        case "no-coverage":
            v["coverage"]["branch"] = False
        case "gate-missing":
            del v["gates"]["doctor"]
        case "scope":
            c["versions"] = 2
        case "gate":
            g["status"] = "inconclusive"
        case "explicit":
            g["exceptions"] = ["waive"]
        case "mixed":
            c["effects"]["indirect-or-mixed"] = True
        case "hidden":
            c["full_history"] = False
        case "issue":
            c["effects"]["uncertain"] = True
        case "extra":
            c["new"] = True
        case "denied":
            g["status"] = "cancelled"
        case "unavailable":
            g["artifact"] = "../private"
        case "no-file":
            g["artifact"] = "3" * 64
        case "changed":
            (f.vault / v["gate_log"]).write_bytes(b"changed")
        case "incomplete":
            v["regression"]["collected"] += 1
        case "zero":
            v["regression"].update(collected=0, passed=0)
        case "deselected":
            v["regression"]["deselected"] = 1
        case "cpu":
            v["cpu_only"] = False
        case "isolated":
            v["isolated"] = False
        case "report":
            v["coverage"]["missing_files"] = ["core.py"]
        case "replayed":
            f.binding["challenge"]["nonce"] = "2" * 64
        case "moved":
            f.binding["base"] = "3" * 40
        case "substituted":
            f.binding["policy"] = "4" * 64
        case "tree":
            f.binding["integration_tree"] = "5" * 40
        case "expired":
            f.now += timedelta(seconds=91)
        case _:
            pytest.fail("unknown case")
    if msg:
        f.receipts[role] = f.sign(role, f.binding, b, **msg)
    elif case not in {
        "tamper",
        "fake",
        "duplicate",
        "shared",
        "missing",
        "receipt",
        "absent-review",
        "candidate",
        "replayed",
        "moved",
        "substituted",
        "tree",
        "expired",
        "before",
        "consumed",
    }:
        f.receipts = f.issue()
    with pytest.raises((ValueError, OSError)):
        f.verify()
