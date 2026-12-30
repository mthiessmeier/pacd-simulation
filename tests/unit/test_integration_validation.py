"""Challenge signed but incomplete reconstructions, test inventories and coverage."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from .integration_fixtures import Fixture


@pytest.fixture
def f(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    return Fixture(tmp_path, monkeypatch)


def read(f: Fixture, key: str) -> dict[str, Any]:
    row: dict[str, Any] = json.loads((f.vault / key).read_bytes())
    return row


def entry(f: Fixture, proof: dict[str, Any], name: str) -> dict[str, Any]:
    index = f.s.POLICY["mandatory_gates"].index(name)
    item: dict[str, Any] = read(f, proof["gate_log"])["entries"][index]
    return item


def replace(f: Fixture, proof: dict[str, Any], name: str, item: dict[str, Any]) -> None:
    archive = read(f, proof["gate_log"])
    archive["entries"][f.s.POLICY["mandatory_gates"].index(name)] = item
    proof["gate_log"] = f.store(archive)
    proof["gates"][name]["artifact"] = f.digest(item)


def reject(f: Fixture, match: str | None = None) -> None:
    # Issue all four approvals *after* edits. A valid signature does not repair bad evidence.
    f.receipts = f.issue()
    with pytest.raises(ValueError, match=match):
        f.verify()


@pytest.mark.negative
@pytest.mark.parametrize("role", ["behavior", "compatibility"])
def test_review_predating_the_coverage_it_claims(f: Fixture, role: str) -> None:
    # Independent execution may run concurrently. Signatures still need
    # the final validation evidence they attest to inspecting.
    bodies = f.bodies
    f.now += timedelta(seconds=1)
    bodies["validation"] = f.evidence(f.binding, "validation")
    for name in ("behavior", "compatibility"):
        f.bodies[name]["reviewed_coverage"] = f.digest(f.bodies["validation"]["coverage"])
    proofs = f.issue()
    proofs[role] = f.sign(
        role, f.binding, f.bodies[role], issued=f.stamp(f.now - timedelta(seconds=6))
    )
    f.receipts = proofs
    with pytest.raises(ValueError, match="review predates"):
        f.verify()


def test_every_obligation_has_one_protected_invocation(f: Fixture) -> None:
    p = f.s.POLICY
    gates = p["mandatory_gates"]
    assert len(gates) == len(set(gates))
    commands, operations = set(p["validation_commands"]), set(p["protected_operations"])
    assert not commands & operations
    assert set(gates) == commands | operations
    families = {"unit", "negative", "scenario", "property", "reproducibility"}
    assert set(p["families"]) == families
    assert {"targeted-" + n for n in families} <= commands
    assert {
        "clean-checkout",
        "clean-recheck",
        "test-collection",
        "frozen-reconstruction",
    } <= commands
    assert len(f.verify()) == 64


@pytest.mark.negative
@pytest.mark.parametrize(
    ("name", "case"),
    [
        ("clean-checkout", "dirty"),
        ("clean-recheck", "head"),
        ("clean-recheck", "tree"),
        ("clean-checkout", "inputs"),
        ("clean-recheck", "project"),
        ("locked-dependencies", "lock"),
        ("locked-dependencies", "prereleases"),
        ("frozen-reconstruction", "fresh"),
        ("frozen-reconstruction", "cache"),
        ("frozen-reconstruction", "uv"),
        ("frozen-reconstruction", "python"),
        ("frozen-reconstruction", "interpreter"),
        ("frozen-reconstruction", "environment"),
        ("frozen-reconstruction", "packages"),
        ("doctor", "empty"),
        ("doctor", "unresolved"),
        ("format", "placeholder"),
        ("clean-checkout", "dirty-stream"),
        ("reportability-denial", "wrong-stream"),
        ("full-regression", "hidden-skip"),
        ("targeted-scenario", "stream-total"),
        ("doctor", "no-streams"),
        ("test-collection", "collection-skip"),
        ("typing", "substitution"),
        ("lint", "unknown"),
        ("hooks", "wrong-command"),
        ("isolation", "operation"),
        ("lint", "wrong-role"),
        ("governance-controls", "exit"),
        ("reportability-denial", "exit"),
        ("reportability-denial", "reason"),
        ("reportability-denial", "contents"),
        ("reportability-denial", "count"),
        ("reportability-denial", "boolean"),
        ("reportability-denial", "allowed"),
    ],
)
def test_signed_gate_log(f: Fixture, name: str, case: str) -> None:
    proof = f.bodies["validation"]
    row = entry(f, proof, name)
    result = row["result"]
    match case:
        case "dirty":
            result["status"] = ["?? stray.py"]
        case "prereleases":
            result["prereleases"] = ["package-1.2a1"]
        case "fresh":
            result["fresh"] = False
        case "packages":
            del result["packages"]["pytest"]
        case "empty":
            row["result"] = None
        case "unresolved":
            result["unresolved"] = ["cannot confirm interlock"]
        case "placeholder":
            row["transcript"]["stdout"] = "TODO"
        case "collection-skip":
            row["transcript"]["stdout"] = row["transcript"]["stdout"].replace(
                "collected", "collected, 1 skipped"
            )
        case "dirty-stream":
            row["transcript"]["stdout"] = "?? other.py\n"
        case "wrong-stream":
            row["transcript"]["stderr"] = '{"status":"DENIED"}'
        case "hidden-skip":
            row["transcript"]["stdout"] = "8 passed, 1 skipped in 1.0s"
        case "stream-total":
            row["transcript"]["stdout"] = "2 passed in 1.0s"
        case "no-streams":
            row["transcript"] = None
        case "substitution":
            row = entry(f, proof, "format")
        case "unknown":
            row["override"] = True
        case "wrong-command":
            row["invocation"]["argv"] = ["echo", "ok"]
        case "operation":
            row["invocation"]["archive"] = f.digest("other")
        case "wrong-role":
            row = entry(f, f.bodies["behavior"]["rerun"], name)
        case "exit":
            row["exit"] = False if name == "governance-controls" else 0
        case "reason":
            result["reason"] = "Git state could not be established"
        case "contents":
            result["after"]["contents"] = f.digest("changed")
        case "count":
            result["after"]["invocations"] += 1
        case "boolean":
            result["after"]["runs"] = result["before"]["runs"] = False
        case "allowed":
            result["reportable"] = True
        case _:
            assert case in result
            result[case] = f.digest("other")
    replace(f, proof, name, row)
    reject(f)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case", ["module", "same-count", "duplicate", "missing-node", "parameters"]
)
def test_complete_collection(f: Fixture, case: str) -> None:
    proof = f.bodies["validation"]
    row = entry(f, proof, "test-collection")
    nodes = row["result"]
    if case == "module":
        nodes.pop(0)
    elif case == "same-count":
        nodes[0] = nodes[0].replace("test_a.py", "test_new.py")
    elif case == "duplicate":
        nodes[-1] = nodes[-2]
    elif case == "missing-node":
        nodes.pop()
    else:
        # Internally consistent reduced parameter list still disagrees with reviewer discovery.
        omitted = nodes.pop()
        assert omitted.endswith("[b]")
        proof["regression"] = f.totals(len(nodes))
        for name in ("full-regression", "branch-coverage", "targeted-unit"):
            item = entry(f, proof, name)
            for key in ("collected", "passed"):
                item["result"][key].remove(omitted)
            item["result"]["totals"] = f.totals(len(item["result"]["passed"]))
            item["transcript"]["stdout"] = f.completed(name, len(item["result"]["passed"]))
            replace(f, proof, name, item)
    row["transcript"]["stdout"] = "\n".join(nodes) + f"\n{len(nodes)} tests collected in 1.00s\n"
    replace(f, proof, "test-collection", row)
    reject(f, "independent collection" if case == "parameters" else None)


@pytest.mark.negative
@pytest.mark.parametrize(
    ("name", "case"),
    [
        ("targeted-property", "skipped"),
        ("targeted-negative", "failed"),
        ("targeted-scenario", "selection"),
        ("targeted-unit", "duplicate"),
        ("targeted-reproducibility", "collected"),
        ("targeted-unit", "scope"),
        ("deterministic-replay", "errors"),
        ("regeneration", "xfailed"),
        ("full-regression", "swap"),
        ("branch-coverage", "deselected"),
    ],
)
def test_targeted_passes(f: Fixture, name: str, case: str) -> None:
    proof = f.bodies["validation"]
    row = entry(f, proof, name)
    results = row["result"]
    match case:
        case "selection":
            results["selection"] = "tests/negative"
        case "scope":
            row["invocation"]["argv"].extend(["-k", "test_a"])
        case "duplicate":
            results["passed"][1] = results["passed"][0]
        case "swap":
            results["passed"][0] = "tests/unit/test_wrong.py::test_a"
        case "collected":
            results["collected"].pop()
        case _:
            results["totals"][case] = 1
    replace(f, proof, name, row)
    reject(f)


def replace_report(f: Fixture, proof: dict[str, Any], key: str) -> None:
    proof["coverage"]["report"] = key
    row = entry(f, proof, "branch-coverage")
    row["result"]["report"] = key
    replace(f, proof, "branch-coverage", row)
    if proof is f.bodies["validation"]:
        for role in ("behavior", "compatibility"):
            f.bodies[role]["reviewed_coverage"] = f.digest(proof["coverage"])
    f.attachments(f.binding, f.bodies)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "raw",
        "duplicate",
        "substitute",
        "level",
        "exclude",
        "missing",
        "empty",
        "invented",
        "totals",
        "line",
        "arc",
        "wrong-tool",
        "stale-report",
        "bad-offset",
        "arc-source",
        "missing-origin",
        "stale",
        "alias",
        "reviewer-inventory",
    ],
)
def test_native_coverage_report(f: Fixture, case: str) -> None:
    proof = f.bodies["validation"]
    coverage = proof["coverage"]
    raw = read(f, coverage["report"])
    files = raw["files"]
    path = "src/pacd_sim/guard.py"
    data = files[path]
    match case:
        case "raw":
            replace_report(f, proof, f.save("passed"))
        case "duplicate":
            replace_report(f, proof, f.save('{"files":{},' + f.canonical(raw).decode()[1:]))
        case "substitute":
            files["src/pacd_sim/other.py"] = files.pop(path)
        case "level":
            raw["meta"]["branch_coverage"] = False
        case "exclude":
            data["excluded_lines"] = [4]
        case "missing":
            files.clear()
        case "empty":
            data["executed_lines"] = []
        case "invented":
            data["missing_lines"] = [50]
        case "totals":
            raw["totals"]["covered_branches"] = 2
        case "line":
            data["executed_lines"].append(4)
        case "arc":
            data["missing_branches"] = [[2, 3]]
        case "stale-report":
            raw["meta"]["timestamp"] = "2029-12-01T00:00:00"
        case "bad-offset":
            coverage["utc_offset_minutes"] = True
        case "arc-source":
            data["executed_branches"] = [[2, 4]]
            data["missing_branches"] = [[2, 3]]
        case "missing-origin":
            data["missing_branches"] = [[1, 4]]
        case "wrong-tool":
            raw["meta"]["version"] = "2.0"
        case "stale":
            replace_report(f, proof, f.bodies["behavior"]["rerun"]["coverage"]["report"])
        case "alias":
            files[path.replace("/", "\\")] = data
        case "reviewer-inventory":
            data["executed_branches"] = [[2, -1]]
    if case not in {"raw", "stale", "duplicate"}:
        replace_report(f, proof, f.store(raw))
    reject(f, "independent collection" if case == "reviewer-inventory" else None)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case", ["waiver", "omit", "blank", "extra", "not-run", "classification", "risk", "skip"]
)
def test_every_uncovered_path_has_a_reviewed_disposition(f: Fixture, case: str) -> None:
    proof = f.bodies["validation"]
    gaps = proof["coverage"]["dispositions"]
    key = "src/pacd_sim/guard.py:2->4"
    match case:
        case "waiver":
            gaps[key]["disposition"] = "waived"
        case "omit":
            del gaps[key]
        case "blank":
            gaps[key]["risk"] = " "
        case "extra":
            gaps["src/pacd_sim/guard.py:9"] = gaps[key]
        case "not-run":
            gaps[key]["challenge"] = "tests/unit/test_a.py::test_nonexistent"
        case "classification":
            gaps[key]["safety_critical"] = None
        case "risk":
            gaps[key]["risk"] = "n/a"
        case "skip":
            gaps[key]["disposition"] = "skipped"
    reject(f)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "claims",
        "unexecuted",
        "counterexample",
        "challenge",
        "review-link",
        "omitted-gate",
        "early-run",
        "late-run",
        "shared-checkout",
        "shared-environment",
        "stale",
        "relabel",
        "interpreter",
        "cache",
        "same-run",
        "partial",
        "placeholder-gate",
        "wrong-subject",
        "missing-version",
    ],
)
def test_independent_reconstruction(f: Fixture, case: str) -> None:
    review = f.bodies["behavior"]
    rerun = review["rerun"]
    run = rerun["run"]
    validation = f.bodies["validation"]
    match case:
        case "claims":
            review["builder_claims_only"] = False
        case "unexecuted":
            review["unexecuted"] = ["property"]
        case "counterexample":
            review["challenges"]["authorization"]["counterexample"] = "TODO"
        case "challenge":
            del review["challenges"]["transaction"]
        case "review-link":
            review["reviewed_coverage"] = f.digest("unknown")
        case "omitted-gate":
            del rerun["gates"]["doctor"]
        case "early-run":
            run["started"] = "2020-01-01T00:00:00Z"
        case "late-run":
            run["finished"] = f.stamp(f.now)
        case "shared-checkout" | "shared-environment":
            key = case.removeprefix("shared-")
            run[key] = validation["run"][key]
        case "stale":
            run["subject"] = f.digest("stale")
        case "relabel":
            run["role"] = "validation"
        case "interpreter" | "cache":
            run[case] = "f" * 64
        case "same-run":
            review["rerun"] = validation
        case "partial":
            rerun["regression"]["collected"] = 1
        case "placeholder-gate":
            rerun["gates"]["lint"]["artifact"] = f.save("lint")
        case "wrong-subject":
            f.binding["validation_scope"] = f.digest("reduced")
        case "missing-version":
            del run["packages"]["coverage"]
    reject(f)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "swapped",
        "duplicate",
        "extra",
        "omitted",
        "substitute",
        "placeholder",
        "hash",
        "noncanonical",
        "missing",
    ],
)
def test_complete_ordered_gate_log(f: Fixture, case: str) -> None:
    proof = f.bodies["validation"]
    data = read(f, proof["gate_log"])
    rows = data["entries"]
    match case:
        case "missing":
            proof["gate_log"] = f.digest("missing")
            f.receipts = f.issue()
            with pytest.raises(OSError):
                f.verify()
            return
        case "substitute":
            data = read(f, f.bodies["behavior"]["rerun"]["gate_log"])
        case "swapped":
            rows[0], rows[1] = rows[1], rows[0]
        case "duplicate":
            rows[0] = rows[1]
        case "extra":
            rows.append(rows[1])
        case "omitted":
            rows.pop()
        case "placeholder":
            rows[0] = {"status": "pass"}
        case "hash":
            rows[0]["transcript"] = "Other plausible output"
        case "noncanonical":
            proof["gate_log"] = f.save(json.dumps(data))
            reject(f)
            return
    proof["gate_log"] = f.store(data)
    reject(f)


def test_local_coverage_time_matches_utc_run(f: Fixture) -> None:
    proof = f.bodies["validation"]
    raw = read(f, proof["coverage"]["report"])
    raw["meta"]["timestamp"] = "2030-01-03T06:59:54.123456"
    proof["coverage"]["utc_offset_minutes"] = -300
    replace_report(f, proof, f.store(raw))
    f.receipts = f.issue()
    assert len(f.verify()) == 64


@pytest.mark.parametrize("omit", [False, True])
def test_each_exclusion_is_dispositioned(f: Fixture, omit: bool) -> None:
    path = "src/pacd_sim/guard.py"
    f.source_text += "import typing  # pragma: no cover\n"
    f.binding["inventory"]["sources"][path] = f.source_descriptor()
    f.binding["validation_scope"] = f.v.validation_scope(f.binding["inventory"])
    for role in ("validation", "behavior", "compatibility"):
        proof = f.bodies[role] if role == "validation" else f.bodies[role]["rerun"]
        raw = read(f, proof["coverage"]["report"])
        raw["files"][path]["excluded_lines"] = [5]
        raw["files"][path]["summary"]["excluded_lines"] = 1
        raw["totals"]["excluded_lines"] = 1
        if role != "validation" or not omit:
            proof["coverage"]["dispositions"][path + ":excluded:5"] = dict(
                safety_critical=False,
                risk="Typing-only guarded import",
                disposition="risk-assessed",
                challenge=None,
            )
        replace_report(f, proof, f.store(raw))
    f.receipts = f.issue()
    if omit:
        with pytest.raises(ValueError):
            f.verify()
    else:
        assert len(f.verify()) == 64


@pytest.mark.negative
@pytest.mark.parametrize("role", ["behavior", "compatibility"])
def test_both_reviews_challenge_semantic_scope(f: Fixture, role: str) -> None:
    del f.bodies[role]["challenges"]["criterion-scope-and-limitations"]
    with pytest.raises(ValueError):
        f.verify()


@pytest.mark.negative
def test_substituted_criteria_proof_is_rejected(f: Fixture) -> None:
    proof = f.bodies["validation"]
    name = "original-criteria"
    item = entry(f, proof, name)
    item["result"]["criteria"] = "a" * 64
    replace(f, proof, name, item)
    with pytest.raises(ValueError):
        f.verify()


@pytest.mark.negative
def test_recycled_limitations_review_is_rejected(f: Fixture) -> None:
    name = "criterion-scope-and-limitations"
    source = f.bodies["behavior"]["challenges"][name]["counterexample"]
    f.bodies["compatibility"]["challenges"][name]["counterexample"] = "  " + source.upper()
    with pytest.raises(ValueError):
        f.verify()


@pytest.mark.negative
@pytest.mark.parametrize("field", ["counterexample", "consequence"])
@pytest.mark.parametrize("text", ["27", "17.50%", "___", "!?."])
def test_criterion_challenge_needs_words(f: Fixture, field: str, text: str) -> None:
    f.bodies["behavior"]["challenges"]["criterion-scope-and-limitations"][field] = text
    reject(f)


def test_criterion_challenge_token_comparison(f: Fixture) -> None:
    name = "criterion-scope-and-limitations"
    f.bodies["behavior"]["challenges"][name]["counterexample"] = "R-WO-105 omitted 2 paths."
    other = f.bodies["compatibility"]["challenges"][name]
    other["counterexample"] = "R-WO-105 names a stale path in a different tree."
    f.attachments(f.binding, f.bodies)
    assert len(f.verify()) == 64
    other["counterexample"] = "r_wo_105: OMITTED, 2 paths!"
    reject(f, "reused criterion challenge")


@pytest.mark.negative
@pytest.mark.parametrize(
    "name", ["doctor", "vulnerability-audit", "static-analysis", "secret-scan", "all-files-scan"]
)
@pytest.mark.parametrize("replace_output", [True, False])
def test_no_generic_success_for_assurance(f: Fixture, name: str, replace_output: bool) -> None:
    rerun = f.bodies["compatibility"]["rerun"]
    row = entry(f, rerun, name)
    row["result"] = dict(status="pass", unresolved=[])
    if replace_output:
        row["transcript"] = dict(stdout="Observed complete success", stderr="")
    replace(f, rerun, name, row)
    reject(f)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "head",
        "dirty",
        "detached",
        "invalid-ref",
        "lock",
        "missing",
        "duplicate",
        "unsafe",
        "interlock",
        "worker-cap",
        "disk",
        "transcript",
        "truthy",
        "warning",
    ],
)
def test_doctor_interlocks(f: Fixture, case: str) -> None:
    proof = f.bodies["validation"]
    row = entry(f, proof, "doctor")
    report = row["result"]
    checks = report["checks"]
    match case:
        case "head":
            report["git_commit"] = f.base
        case "dirty":
            report["git_dirty"] = True
        case "detached":
            report["git_branch"] = "HEAD"
        case "invalid-ref":
            report["git_branch"] = "review/../other"
        case "lock":
            checks[2]["detail"] = "disagrees with lock"
        case "missing":
            checks.pop()
        case "duplicate":
            checks[10] = checks[9]
        case "unsafe":
            checks[9]["passed"] = False
        case "interlock":
            checks[10]["detail"] = "approval record passed exact hash and clean-commit validation"
        case "worker-cap":
            report["worker_cap"] = 3
        case "disk":
            report["free_disk_bytes"] = 1
        case "truthy":
            checks[1]["passed"] = 1
        case "transcript":
            report["git_branch"] = "different"
        case "warning":
            row["transcript"]["stderr"] = "doctor incomplete"
    if case != "transcript":
        row["transcript"]["stdout"] = json.dumps(report)
    replace(f, proof, "doctor", row)
    reject(f)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate",
        "skip",
        "editable",
        "wrong-version",
        "vulnerability",
        "fixed",
        "ignored",
        "stale",
        "future",
        "count",
        "head",
        "lock",
        "advisories",
        "disposition",
    ],
)
def test_audit_manifest(f: Fixture, case: str) -> None:
    proof = f.bodies["validation"]
    name = "vulnerability-audit"
    row = entry(f, proof, name)
    result = row["result"]
    native = json.loads(row["transcript"]["stdout"])
    deps = native["dependencies"]
    match case:
        case "missing":
            deps.pop(0)
            result["distribution_count"] -= 1
        case "duplicate":
            deps[1] = deps[0]
        case "skip":
            deps[0] = dict(name=deps[0]["name"], skip_reason="not found")
        case "editable":
            deps[-1]["name"] = "other"
        case "wrong-version":
            deps[0]["version"] = "0.0"
        case "vulnerability":
            deps[0]["vulns"].append(dict(id="synthetic"))
        case "fixed":
            native["fixes"].append({"name": "pytest"})
        case "ignored":
            row["transcript"]["stderr"] = "No known vulnerabilities found, 1 ignored"
        case "stale":
            result["checked_at"] = "2029-12-01T00:00:00Z"
        case "future":
            result["checked_at"] = f.stamp(f.now)
        case "count":
            result["distribution_count"] += 1
        case "advisories":
            result["advisories"].append("unresolved")
        case _:
            result[case] = "wrong"
    row["transcript"]["stdout"] = json.dumps(native)
    replace(f, proof, name, row)
    reject(f)


@pytest.mark.negative
def test_audit_cannot_drop_locked_transitive_dependency(f: Fixture) -> None:
    proof = f.bodies["validation"]
    del proof["run"]["packages"]["pip"]
    archive = read(f, proof["gate_log"])
    for row in archive["entries"]:
        row["session"] = f.session(proof["run"])
        if row["name"] == "frozen-reconstruction":
            del row["result"]["packages"]["pip"]
        if row["name"] == "vulnerability-audit":
            native = json.loads(row["transcript"]["stdout"])
            native["dependencies"] = [d for d in native["dependencies"] if d["name"] != "pip"]
            row["transcript"]["stdout"] = json.dumps(native)
            row["result"]["distribution_count"] -= 1
        proof["gates"][row["name"]]["artifact"] = f.digest(row)
    proof["gate_log"] = f.store(archive)
    reject(f, "incomplete locked environment")


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "head",
        "project",
        "source",
        "source-set",
        "count",
        "skip",
        "warning",
        "rule",
        "suppressed",
        "high",
        "failure",
        "stale",
        "finding",
        "disposition",
        "new-ignore",
    ],
)
def test_bandit_observations(f: Fixture, case: str) -> None:
    path = "src/pacd_sim/guard.py"
    if case == "new-ignore":
        f.source_text = f.source_text.replace("if flag:", "if flag:  # nosec B404")
        f.binding["inventory"]["sources"][path] = f.source_descriptor()
        f.binding["validation_scope"] = f.v.validation_scope(f.binding["inventory"])
    proof = f.bodies["validation"]
    name = "static-analysis"
    row = entry(f, proof, name)
    streams = row["transcript"]
    result = row["result"]
    match case:
        case "head" | "project":
            result[case] = "stale"
        case "source":
            result["sources"] = f.store({path: f.source_text.replace("True", "False")})
        case "source-set":
            result["sources"] = f.store({})
        case "warning":
            streams["stderr"] += "WARNING: file unreadable"
        case "rule":
            streams["stderr"] = streams["stderr"].replace(
                "exclude tests: None", "exclude tests: B1"
            )
        case "finding":
            result["findings"] = [dict(location=path, rule="synthetic")]
        case "disposition":
            result["dispositions"][path + ":1:B404"] = "reviewed-local-git-import"
        case "new-ignore":
            pass
        case _:
            old, new = {
                "count": ("code: 4", "code: 3"),
                "skip": ("skipped (0)", "skipped (1)"),
                "suppressed": ("BXXX): 0", "BXXX): 1"),
                "high": ("High: 0", "High: 1"),
                "failure": ("No issues identified.", "Issue at source"),
                "stale": ("2030-01-03", "2029-01-03"),
            }[case]
            streams["stdout"] = streams["stdout"].replace(old, new)
            if case == "count":
                result["lines"] = 3
    replace(f, proof, name, row)
    reject(f)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "head",
        "inputs",
        "base",
        "base-session",
        "base-gate",
        "stale",
        "settings",
        "version",
        "duplicate",
        "plaintext",
        "verified",
        "missing",
        "moved",
        "fingerprint",
        "misclassified",
        "unresolved",
        "no-reason",
        "number-only",
        "missing-review",
        "unknown-review",
        "duplicate-key",
    ],
)
def test_fingerprint_dispositions(f: Fixture, case: str) -> None:
    proof = f.bodies["behavior"]["rerun"]
    name = "secret-scan"
    row = entry(f, proof, name)
    result = row["result"]
    base = read(f, result["baseline"])
    native = json.loads(row["transcript"]["stdout"])
    findings = native["results"]["README.md"]
    decisions = result["dispositions"]
    review = next(iter(decisions.values()))
    match case:
        case "head" | "inputs":
            result[case] = "other"
        case "base":
            base["base"] = f.head
        case "base-session":
            base["session"] = f.digest("other")
        case "base-gate":
            base["invocation"]["argv"].append("--all-files")
        case "stale":
            native["generated_at"] = "2029-01-03T11:59:55Z"
        case "settings":
            native["plugins_used"].pop()
        case "version":
            native["version"] = "earlier"
        case "duplicate":
            findings.append(findings[0])
        case "plaintext":
            findings[0]["secret"] = "synthetic"
        case "verified":
            findings[0]["is_verified"] = True
        case "missing":
            native["results"].clear()
            decisions.clear()
        case "moved":
            findings[0]["line_number"] = review["line"] = 4
        case "fingerprint":
            findings[0]["hashed_secret"] = "2" * 40
        case "misclassified":
            review["origin"] = "added"
        case "unresolved":
            review["disposition"] = "unresolved"
        case "no-reason":
            review["investigation"] = "TODO"
        case "number-only":
            review["investigation"] = "12345"
        case "missing-review":
            decisions.clear()
        case "unknown-review":
            decisions[f.digest("extra")] = review
    result["baseline"] = f.store(base)
    out = json.dumps(native)
    row["transcript"]["stdout"] = '{"results":{},' + out[1:] if case == "duplicate-key" else out
    replace(f, proof, name, row)
    reject(f)


@pytest.mark.parametrize(
    "case",
    [
        "investigated",
        "unreviewed",
        "relabeled",
        "all-files-omission",
        "reviewer-drift",
        "tracked-omission",
        "untracked",
        "alias",
    ],
)
def test_new_fingerprint_requires_investigation_in_each_run(f: Fixture, case: str) -> None:
    path = {"alias": "tests/unit/TEST_A.py", "untracked": "local/example.txt"}.get(
        case, "tests/unit/test_a.py"
    )
    kind = "Secret Keyword"
    key = f.digest([path, kind, "3" * 40])
    for role in ("validation", "behavior", "compatibility"):
        if role == "compatibility" and case == "reviewer-drift":
            continue
        proof = f.bodies[role] if role == "validation" else f.bodies[role]["rerun"]
        for name in ("secret-scan", "all-files-scan"):
            if name == "secret-scan" and case in {"tracked-omission", "alias", "untracked"}:
                continue
            if name == "all-files-scan" and case == "all-files-omission":
                continue
            row = entry(f, proof, name)
            native = json.loads(row["transcript"]["stdout"])
            native["results"][path] = [
                dict(
                    filename=path,
                    line_number=5,
                    type=kind,
                    hashed_secret="3" * 40,
                    is_verified=False,
                )
            ]
            row["transcript"]["stdout"] = json.dumps(native)
            if case != "unreviewed":
                row["result"]["dispositions"][key] = dict(
                    origin="known" if case == "relabeled" else "added",
                    line=5,
                    disposition="false-positive",
                    investigation="Fixed test field name only",
                )
            replace(f, proof, name, row)
    if case in {"investigated", "untracked"}:
        f.attachments(f.binding, f.bodies)
        f.receipts = f.issue()
        assert len(f.verify()) == 64
    else:
        reject(f)


@pytest.mark.negative
@pytest.mark.parametrize(
    "name,stream,text",
    [
        ("locked-dependencies", "stderr", "error: the lockfile needs to be updated"),
        ("locked-dependencies", "stdout", "Resolved 123 packages in 20ms"),
        ("frozen-reconstruction", "stderr", "error: No solution found"),
        ("frozen-reconstruction", "stderr", " + unrelated==1.0"),
        ("test-collection", "stderr", "ERROR: collection aborted"),
        ("test-collection", "stdout", "SKIPPED [1] unsupported"),
        ("branch-coverage", "stderr", "CoverageWarning: No data was collected."),
        ("targeted-negative", "stdout", "SKIPPED [1] protected boundary test unavailable"),
        ("full-regression", "stdout", "E   AssertionError"),
        ("deterministic-replay", "stdout", "x  [100%]"),
    ],
)
def test_success_exit_cannot_contradict_the_observation(
    f: Fixture, name: str, stream: str, text: str
) -> None:
    p = f.bodies["compatibility"]["rerun"]
    row = entry(f, p, name)
    row["transcript"][stream] = text + "\n" + row["transcript"][stream]
    replace(f, p, name, row)
    reject(f)


@pytest.mark.parametrize("gate", ["frozen-reconstruction", "locked-dependencies"])
@pytest.mark.parametrize(
    "header,accepted",
    [
        ("Using CPython 3.13.15", True),
        ("Using CPython 3.13.15 interpreter at: /runtime/python", True),
        ("Using CPython 3.12.0 interpreter at: /runtime/python", False),
        ("Using CPython 3.13.15\nUsing CPython 3.13.15", False),
    ],
)
def test_native_uv_header_requires_the_exact_interpreter(
    f: Fixture, gate: str, header: str, accepted: bool
) -> None:
    proof = f.bodies["validation"]
    row = entry(f, proof, gate)
    row["transcript"]["stderr"] = header + "\n" + row["transcript"]["stderr"]
    replace(f, proof, gate, row)
    f.attachments(f.binding, f.bodies)
    if accepted:
        f.receipts = f.issue()
        assert len(f.verify()) == 64
    else:
        reject(f)


@pytest.mark.negative
@pytest.mark.parametrize("claim", ["missing", "true"])
def test_denial_keeps_the_historical_identity_limit(f: Fixture, claim: str) -> None:
    proof = f.bodies["validation"]
    gate = "reportability-denial"
    row = entry(f, proof, gate)
    native = json.loads(row["transcript"]["stderr"])
    key = "historical_control_file_inode_continuity_assured"
    assert native.pop(key) is False
    if claim == "true":
        native[key] = True
    row["transcript"]["stderr"] = json.dumps(native)
    replace(f, proof, gate, row)
    f.attachments(f.binding, f.bodies)
    reject(f, "wrong refusal output")


@pytest.mark.negative
@pytest.mark.parametrize("level", ["file", "total"])
def test_partial_branch_totals_must_follow_the_missing_arcs(f: Fixture, level: str) -> None:
    proof = f.bodies["validation"]
    report = read(f, proof["coverage"]["report"])
    summary = (
        report["totals"] if level == "total" else next(iter(report["files"].values()))["summary"]
    )
    summary["num_partial_branches"] = 983
    replace_report(f, proof, f.store(report))
    reject(f, "inconsistent coverage totals")


@pytest.mark.parametrize("case", ["equal", "built", "installed", "impossible"])
def test_frozen_environment_uses_one_editable_source(f: Fixture, case: str) -> None:
    proof = f.bodies["validation"]
    gate = "frozen-reconstruction"
    row = entry(f, proof, gate)
    streams = row["transcript"]
    source = "other" if case == "installed" else "checkout"
    target = "different" if case == "built" else source
    count = 9999 if case == "impossible" else 1
    extra = (
        f"   Building pacd-simulation @ file:///{source}\n"
        f"      Built pacd-simulation @ file:///{target}\n"
        f"Prepared {count} packages in 2ms\n"
    )
    streams["stderr"] = streams["stderr"].replace("\nInstalled", "\n" + extra + "Installed")
    replace(f, proof, gate, row)
    f.attachments(f.binding, f.bodies)
    if case == "equal":
        f.receipts = f.issue()
        assert len(f.verify()) == 64
    else:
        reject(f)


@pytest.mark.negative
@pytest.mark.parametrize("field", ["counterexample", "consequence"])
def test_every_review_challenge_needs_an_explanation(f: Fixture, field: str) -> None:
    f.bodies["behavior"]["challenges"]["transaction"][field] = "5"
    f.attachments(f.binding, f.bodies)
    reject(f, "missing challenge explanation")


@pytest.mark.negative
@pytest.mark.parametrize("omit_line", [False, True])
def test_matching_reports_cannot_remove_a_failure_path(f: Fixture, omit_line: bool) -> None:
    # Replace a real false branch with a fictitious exit in all three
    # independent reports. Keep the native counts internally consistent.
    path = "src/pacd_sim/guard.py"
    for role in ("validation", "behavior", "compatibility"):
        proof = f.bodies[role] if role == "validation" else f.bodies[role]["rerun"]
        coverage = proof["coverage"]
        report = read(f, coverage["report"])
        data = report["files"][path]
        assert data["missing_branches"] == [[2, 4]]
        data["missing_branches"] = []
        data["executed_branches"] = [[2, 3], [2, -1]]
        del coverage["dispositions"][path + ":2->4"]
        if omit_line:
            data["missing_lines"] = []
            del coverage["dispositions"][path + ":4"]
        for counts in (data["summary"], report["totals"]):
            counts.update(covered_branches=2, missing_branches=0, num_partial_branches=0)
            if omit_line:
                counts.update(num_statements=3, missing_lines=0)
        replace_report(f, proof, f.store(report))
    reject(f, "unrecognized statement, exclusion or branch inventory")


def test_independent_inventory_reads_source_without_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib

    from conftest import REPO_ROOT

    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    tool = importlib.import_module("coverage_inventory")
    for name in (".python-version", "pyproject.toml", "uv.lock"):
        (tmp_path / name).write_bytes((REPO_ROOT / name).read_bytes())
    module = tmp_path / "src/pacd_sim/guard.py"
    module.parent.mkdir(parents=True)
    source = (
        b"def check(flag):\n    if flag:\n        return True\n    return False\n"
        b"raise RuntimeError('must never import')\n"
    )
    module.write_bytes(source)
    first = tool.measure(tmp_path.resolve())
    assert first["inventory"] == {
        "src/pacd_sim/guard.py": dict(lines=[1, 2, 3, 4, 5], arcs=[[2, 3], [2, 4]], excluded=[])
    }
    module.write_bytes(source.replace(b"return False", b"return True"))
    second = tool.measure(tmp_path.resolve())
    assert first["inventory"] == second["inventory"]
    assert first["coverage_surfaces"] != second["coverage_surfaces"]
    (tmp_path / ".python-version").write_bytes(b"3.0.0")
    with pytest.raises(ValueError, match="unreviewed analyzer"):
        tool.measure(tmp_path.resolve())


@pytest.mark.negative
@pytest.mark.parametrize("scope", ["secret-scan", "all-files-scan"])
@pytest.mark.parametrize("keep_candidate", [False, True])
def test_scope_omissions_do_not_pass_with_three_matching_reports(
    f: Fixture, scope: str, keep_candidate: bool
) -> None:
    for role in ("validation", "behavior", "compatibility"):
        proof = f.bodies[role] if role == "validation" else f.bodies[role]["rerun"]
        row = entry(f, proof, scope)
        result = row["result"]
        baseline = read(f, result["baseline"])
        data = json.loads(baseline["transcript"]["stdout"])
        data["results"].clear()
        baseline["transcript"]["stdout"] = json.dumps(data)
        result["baseline"] = f.store(baseline)
        if keep_candidate:
            next(iter(result["dispositions"].values()))["origin"] = "added"
        else:
            candidate = json.loads(row["transcript"]["stdout"])
            candidate["results"].clear()
            row["transcript"]["stdout"] = json.dumps(candidate)
            result["dispositions"].clear()
        replace(f, proof, scope, row)
    f.attachments(f.binding, f.bodies)
    reject(f, "inconsistent tracked findings across scan scopes")
