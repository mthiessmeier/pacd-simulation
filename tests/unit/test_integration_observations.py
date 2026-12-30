"""New synthetic endorsements cannot convert an incomplete observation into a pass."""

from pathlib import Path

import pytest

from .integration_fixtures import Fixture
from .test_integration_controller import Harness
from .test_integration_validation import entry, read, reject, replace


@pytest.fixture
def f(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    return Fixture(tmp_path, monkeypatch)


@pytest.mark.negative
@pytest.mark.parametrize(
    "name",
    [
        "hooks",
        "format",
        "lint",
        "typing",
        "governance-controls",
        "isolation",
        "external-boundaries",
        "legacy-compatibility",
        "original-criteria",
        "reconciliation",
        "evidence-integrity",
        "public-release-history",
        "hosted-jobs",
        "integration-tree",
    ],
)
@pytest.mark.parametrize("corruption", ["transcript", "result"])
def test_generic_gate_claim(f: Fixture, name: str, corruption: str) -> None:
    proof = f.bodies["compatibility"]["rerun"]
    row = entry(f, proof, name)
    if corruption == "result":
        row["result"] = dict(status="pass", unresolved=[])
    else:
        out = f"INCOMPLETE: {name} tests were unavailable"
        if name == "hooks":
            out = "".join(
                label.ljust(72, ".") + "Skipped\n"
                for label in ("ruff format check", "ruff lint", "mypy")
            )
        row["transcript"] = dict(stdout=out, stderr="")
    replace(f, proof, name, row)
    reject(f)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "skip",
        "id",
        "argv",
        "exit",
        "config",
        "duplicate",
        "missing",
        "warning",
        "format",
        "typing",
        "lint",
        "history",
        "revisions",
    ],
)
def test_actual_hook_and_tool_observations(f: Fixture, case: str) -> None:
    name = (
        case
        if case in {"format", "typing", "lint"}
        else "governance-controls"
        if case in {"revisions", "history"}
        else "hooks"
    )
    proof = f.bodies["validation"]
    row = entry(f, proof, name)
    streams, result = row["transcript"], row["result"]
    match case:
        case "skip":
            streams["stdout"] = streams["stdout"].replace(".Passed", "Skipped", 1)
        case "id":
            result["hooks"][0]["id"] = "mypy"
        case "argv":
            result["hooks"][2]["argv"].remove("tests")
        case "exit":
            result["hooks"][1]["exit"] = False
        case "config":
            result["config"] = f.digest("new hook configuration")
        case "duplicate" | "missing":
            lines = streams["stdout"].splitlines(keepends=True)
            lines.pop()
            result["hooks"].pop()
            if case == "duplicate":
                lines.append(lines[-1])
                result["hooks"].append(result["hooks"][-1])
            streams["stdout"] = "".join(lines)
        case "warning":
            streams["stderr"] = "runner ignored one hook"
        case "format" | "typing" | "lint":
            streams["stdout"] = streams["stdout"].replace(str(result["files"]), "1")
            result["files"] = 1
        case "revisions":
            streams["stdout"] = streams["stdout"].replace("45", "1")
            result["revisions"] = 1
        case "history":
            result["history"] = f.store([dict(pr=1)] * 45)
    replace(f, proof, name, row)
    reject(f)


@pytest.mark.negative
@pytest.mark.parametrize(
    "name",
    [
        "isolation",
        "external-boundaries",
        "legacy-compatibility",
        "original-criteria",
        "reconciliation",
        "evidence-integrity",
        "public-release-history",
        "hosted-jobs",
        "integration-tree",
    ],
)
def test_protected_operation_cross_checks_inputs(f: Fixture, name: str) -> None:
    proof = f.bodies["behavior"]["rerun"]
    row = entry(f, proof, name)
    result = row["result"]
    match name:
        case "isolation":
            result["network"] = True
        case "external-boundaries":
            result["witnesses"].pop()
        case "legacy-compatibility":
            result["passed"][0] = "tests/unit/test_a.py::test_a[a]"
        case "original-criteria":
            result["state"] = f.digest("substituted disposition")
        case "reconciliation":
            result["units"] -= 1
        case "evidence-integrity":
            result["baselines"]["all-files-scan"] = result["baselines"]["secret-scan"]
        case "public-release-history":
            result["versions"] = [f.digest("different change")]
        case "hosted-jobs":
            result["jobs"][0]["skips"] = 1
        case "integration-tree":
            result["parents"].reverse()
    # Even a matching adapter capture cannot substitute observations for trusted inputs.
    capture = f.t.wire(row["transcript"]["stdout"].encode())
    capture["result"] = result
    row["transcript"]["stdout"] = f.canonical(capture).decode()
    replace(f, proof, name, row)
    reject(f)


@pytest.mark.negative
@pytest.mark.parametrize("case", ["session", "issuer", "time", "archive", "extra", "diagnostic"])
def test_protected_capture_is_per_run(f: Fixture, case: str) -> None:
    proof = f.bodies["validation"]
    name = "legacy-compatibility"
    row = entry(f, proof, name)
    capture = f.t.wire(row["transcript"]["stdout"].encode())
    match case:
        case "session":
            capture["session"] = f.session(f.bodies["behavior"]["rerun"]["run"])
        case "issuer":
            capture["principal"] = f.spec["people"]["developer"]
        case "time":
            capture["observed_at"] = f.spec["activated_after"]
        case "archive":
            capture["invocation"]["archive"] = f.digest("unreviewed")
        case "extra":
            capture["skips"] = 1
        case "diagnostic":
            row["transcript"]["stderr"] = "observations unavailable"
    row["transcript"]["stdout"] = f.canonical(capture).decode()
    replace(f, proof, name, row)
    reject(f)


def _commission(h: Harness, *, bad_report: bool = False) -> None:
    f = h.f
    h.archive(f.canonical(h.source))
    subject = h.b.context(f.trust, h.source)
    receipts = {}
    for role in h.b.ACTIVATION:
        details = read(f, f.hash(h.setup[role]))["payload"]["details"]
        details["report"] = h.commission_report(role, subject)
        if bad_report and role == "authority":
            details["report"] = h.commission_report("architecture", subject)
        receipts[role] = h.archive(f.sign(role, subject, details))
    with pytest.raises(ValueError):
        h.coordinator.arm(h.source, receipts)
    assert h.log.status()["event"] == "suspended"
    assert not h.calls


@pytest.mark.negative
@pytest.mark.parametrize("case", ["shared", "distinct", "swapped"])
def test_demonstrations_require_substance(f: Fixture, case: str) -> None:
    h = Harness(f)
    claims = h.source["evidence"]
    if case == "swapped":
        claims["direct-push"], claims["stale-head"] = claims["stale-head"], claims["direct-push"]
    else:
        for name, claim in claims.items():
            claim["evidence"] = (
                h.source["canary"]["usefulness"]
                if case == "shared"
                else f.save("unrelated " + name)
            )
    _commission(h)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "inventory",
        "installation",
        "principal",
        "operation",
        "event",
        "stale",
        "after-review",
        "unrelated",
        "denied-for-other-reason",
        "wrong-repository",
        "mutated-main",
        "id",
        "truthy",
        "readback",
        "unknown",
        "retry",
        "report",
        "candidate",
        "canary",
        "current",
    ],
)
def test_commission_subject_and_outcome(f: Fixture, case: str) -> None:
    h = Harness(f)
    claims = h.source["evidence"]
    name = {
        "readback": "protected-readback",
        "retry": "recoverable-failure",
        "candidate": "implementation",
    }.get(case, "stale-base")
    claim = claims[name]
    doc = read(f, claim["evidence"])
    match case:
        case "inventory":
            deployment = read(f, h.source["inventory"])
            deployment["archive"] = f.digest("different archive")
            h.source["inventory"] = f.store(deployment)
        case "installation":
            doc["inventory"] = f.digest("another installation")
        case "principal":
            doc["principal"] = f.spec["people"]["developer"]
        case "operation":
            doc["operation"] = "push"
        case "event":
            doc["event"] = read(f, claims["stale-head"]["evidence"])["event"]
        case "stale":
            doc["observed_at"] = f.spec["activated_after"]
        case "after-review":
            doc["observed_at"] = f.stamp(f.now)
        case "unrelated":
            doc["result"] = {"outcome": "pass"}
        case "denied-for-other-reason":
            doc["result"]["reason"] = "unauthorized-updater"
        case "wrong-repository":
            doc["repository_id"] = f.r.REPOSITORY_ID
        case "current":
            doc["result"]["stimulus"]["tested_base"] = f.base
        case "mutated-main":
            doc["result"]["after"] = f.head
        case "id":
            doc["demonstration"] = "stale-head"
        case "truthy":
            doc["result"]["permits"] = False
        case "readback":
            doc["result"]["effective"].pop()
        case "unknown":
            doc["exceptions"] = ["skipped"]
        case "retry":
            doc["result"]["retries"] = 1
        case "candidate":
            doc["result"]["tree"] = f.tree
        case "canary":
            h.source["canary"]["head"] = "f" * 40
    claim["evidence"] = f.store(doc)
    _commission(h, bad_report=case == "report")


@pytest.mark.negative
@pytest.mark.parametrize("field", ["revision", "tree", "manifest", "identity"])
def test_countersigned_new_deployment_cannot_substitute_enrolled_package(
    f: Fixture, field: str
) -> None:
    h = Harness(f)
    inventory = read(f, h.source["inventory"])
    alternate = "7" * 40 if field in {"revision", "tree"} else f.digest("other-package")
    if field in {"revision", "tree"}:
        h.source[field] = alternate
    inventory[field] = alternate
    h.source["inventory"] = f.store(inventory)
    for name, claim in h.source["evidence"].items():
        item = read(f, claim["evidence"])
        item["inventory"] = h.source["inventory"]
        if name == "implementation":
            item["result"][field] = alternate
        claim["evidence"] = f.store(item)
    _commission(h)


@pytest.mark.negative
@pytest.mark.parametrize("field", ["manifest", "identity"])
def test_commissioning_requires_custody_of_package_identity(f: Fixture, field: str) -> None:
    h = Harness(f)
    (f.vault / f.spec["deployment"][field]).write_bytes(b"unrelated")
    with pytest.raises(ValueError):
        h.coordinator.arm(h.source, h.setup)
    assert h.log.status()["event"] == "suspended"


@pytest.mark.negative
@pytest.mark.parametrize(
    "role,field,mutation",
    [
        ("behavior", "artifact", "subject"),
        ("behavior", "artifact", "unresolved"),
        ("compatibility", "artifact", "details"),
        ("classification", "artifact", "disposition"),
        ("classification", "contract", "scope"),
        ("classification", "contract", "principal"),
        ("classification", "contract", "reserved_effects"),
        ("classification", "contract", "coverage"),
    ],
)
def test_signed_but_unrelated_review_material(
    f: Fixture, role: str, field: str, mutation: str
) -> None:
    body = f.bodies[role]
    original = read(f, body[field])
    if mutation == "coverage":
        body[field] = f.bodies["validation"]["coverage"]["report"]
    else:
        if mutation == "unresolved":
            original[mutation] = ["incomplete comparison"]
        elif mutation == "reserved_effects":
            original[mutation]["integration-or-validation"] = True
        elif mutation == "principal":
            original[mutation] = f.spec["people"]["developer"]
        else:
            original[mutation] = "held" if mutation == "disposition" else f.digest("prior")
        body[field] = f.store(original)
    f.receipts = f.issue()
    with pytest.raises(ValueError, match="mismatched evidence attachment"):
        f.verify()


@pytest.mark.negative
@pytest.mark.parametrize(
    "missing",
    [
        "observed_at",
        "event",
        "inventory",
        "demonstration",
        "repository_id",
        "principal",
        "operation",
        "result",
    ],
)
def test_incomplete_readback_stops_before_application_is_confirmed(
    f: Fixture, missing: str
) -> None:
    h = Harness(f)
    claim = h.source["evidence"]["protected-readback"]
    actual = read(f, claim["evidence"])
    del actual[missing]
    claim["evidence"] = f.store(actual)
    _commission(h)
