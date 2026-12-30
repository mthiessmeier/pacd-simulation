"""Verify authenticated, independently repeated gate observations without running PR code."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from .rules import Object, number, require
from .scope import POLICY, POLICY_HASH, digest, oid, sha
from .trust import MAX_BYTES, Trust, fields, instant, rehash, same, wire


def validation_scope(inventory: Object) -> str:
    """Commit to the protected obligations and the full candidate-specific inventory."""
    return digest(dict(policy=POLICY_HASH, gates=POLICY["mandatory_gates"], inventory=inventory))


def _read(trust: Trust, reference: str, limit: int = MAX_BYTES) -> bytes:
    rehash(trust.vault, reference)
    with (trust.vault / reference).open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit and hashlib.sha256(raw).hexdigest() == reference, "artifact drift")
    return raw


def _detail(value: object) -> None:
    """Reject absent reports and bare conclusions in place of observations."""
    require(
        type(value) is str
        and bool(value.strip())
        and not re.fullmatch(
            r"(?:n/?a|none|null|todo|tbd|ok|pass(?:ed)?|skip(?:ped)?|placeholder|unknown|"
            r"not (?:run|available|applicable)|inconclusive|unavailable|\W)+",
            value.strip(),
            re.IGNORECASE,
        ),
        "missing observed detail",
    )


_HOOK_CONFIG = "8cc07ee74d3e885819f829f061e2fa2e652bacc8c1e4065e0d4df8539618a65c"
_HOOKS = (
    ("ruff-format-check", "ruff format check", "ruff format --check ."),
    ("ruff-check", "ruff lint", "ruff check ."),
    ("mypy", "mypy", "mypy src tests"),
)


def _owner_projection(scope: Object, base: Object, current: Object) -> None:
    """Check the final #51 projection independently of the seven dated owner views.

    The protected Git reader checks the ancestry and the underlying source bytes.
    The archived version records bind each final Git blob to its vaulted SHA-256.
    """
    ledger = "status/REMAINING_SCOPE_RECONCILIATION.csv"
    decisions = "status/DECISIONS.md"
    handoff = "status/SESSION_HANDOFF.md"
    note = "docs/work_orders/PR51_ENGINEERING_NOTE.md"
    views = {
        "status/OWNER_ACTIONS.md",
        "status/ACCEPTANCE_QUEUE.md",
        "status/ACCEPTANCE_QUEUE.csv",
        "status/REQUIREMENTS_PROGRESS.md",
        "status/CAMPAIGN_INDEX.md",
        "status/INTEGRATION_STATUS.md",
        "status/CONTROL_ASSURANCE.md",
    }
    edits = {change["path"] for change in scope["changes"]}
    fixed = {
        "tools/owner_queue.py",
        "tools/integration/criteria.py",
        "tools/integration/scope.py",
        "tools/integration/policy-v1.json",
        "docs/AUTONOMOUS_PHASES.md",
        "status/owner_history.json",
        "status/owner_status.json",
    }
    # Apply even when the proposed history omits every engineering evidence edit.
    guide = "README.md"
    records = views | {ledger, decisions, handoff, note, "status/owner_status.json"}
    require(bool(edits), "empty owner projection")
    if records.isdisjoint(base) and records.isdisjoint(current) and not (records | fixed) & edits:
        return
    require(
        views <= current.keys()
        and views <= base.keys()
        and fixed.isdisjoint(edits)
        and all(p in base and current.get(p) == base[p] for p in fixed),
        "incomplete or untrusted owner projection",
    )
    # The clarified ledger and the proposed engineering ledger independently
    # lack part of the required evidence. Only their reviewed join retains both.
    clarified = "1054e6edf83ac08c057d577c9e1b89cfb1af8fe6"
    governance = "a1e707e66f6e2d613628c3238301d352997c7df3"
    prior = {
        ledger: clarified,
        guide: "4d5655287604ff9f4cb9695e2c6fabaf9e6b2b4e",
        decisions: governance,
        handoff: "ec8b4e8212b7d92c4fb8e94602edaf96a412f93d",
    }
    for path, blob in prior.items():
        same(base.get(path), ["100644", blob], "wrong protected evidence base")
    require(note not in base, "historical note must be a distinct addition")
    expected = {
        guide: (
            "994798f4b3e635e04ebd64ab4fac42a6d8994f01",
            "9ee414b027a2d4415ad2d0b5ab85d6aa0888a4f2801a614ae1704de8dbc5b0af",
        ),
        ledger: (
            "614115b35d0cfe86a27b119838a155f4f54cb979",
            "ca45792e1c19244c722f73ddabefb1b30f32dbc05387b6e561d8a4e49ed784df",
        ),
        decisions: (
            governance,
            "393e64e1036f7d651ade7e9ec027e6bbf95f0b1b97b68456c425ff5dce42a686",
        ),
        handoff: (
            "295923755c9f54058d2d1463d8ec6450a6f90dd7",
            "488a171b3246154b1f59576fa1cc3e27bb927016e2dbecbe32f405329cb432c8",
        ),
        note: (
            "adac5100e2bf360afde0332cf497c3cbc2d84133",
            "ad123add6cabff7f6ea2ed87a4383c385ed3222c2c4902de17110d07ec25d020",
        ),
    }
    for path, (blob, content) in expected.items():
        versions = [change for change in scope["changes"] if change["path"] == path]
        require(bool(versions), "missing engineering evidence version")
        final = versions[-1]
        same(current.get(path), ["100644", blob], "wrong final engineering evidence")
        same(
            [versions[0].get("before"), *(final.get(k) for k in ("mode", "after", "sha256"))],
            [prior.get(path), "100644", blob, content],
            "wrong final engineering version",
        )
        if path == ledger:
            require(len(versions) >= 2, "missing engineering ledger history")
            engineering = "71c341dd736773b383aece30d60abb5dcc8abda5"
            source = versions[-2]
            same(
                [*(source.get(k) for k in ("mode", "after", "sha256")), final.get("before")],
                [
                    "100644",
                    engineering,
                    "98d4a24fa8c201aa6da3ff6abe9edd9d714e833dfa8706212ccabd93a8cc7eba",
                    engineering,
                ],
                "unreviewed engineering ledger input",
            )


def _tooling(trust: Trust, records: Object, inventory: Object) -> None:
    """Check whole non-interactive output, including all three successful local hooks."""
    inputs = inventory["inputs"]
    paths = wire(_read(trust, inputs))
    require(
        set(inventory["sources"]) | set(inventory["tests"]) | {"pyproject.toml"} <= paths.keys()
        and paths.get(".pre-commit-config.yaml")
        == ["100644", "9f734aeb1bc94020bc7d4fc95f90a3f9f65dcd0a"],
        "incomplete file inventory or unreviewed hooks",
    )
    python = {path for path in paths if path.endswith((".py", ".pyi"))}
    typed = {
        p
        for p in python
        if p.startswith(("src/", "tests/", "tools/integration/"))
        or p == "docs/application_demo/regenerate.py"
    }
    ruff_sources = python | {p for p in paths if p.endswith(".ipynb")}
    formatted = ruff_sources | {p for p in paths if p.endswith(".md")}
    for name in ("format", "lint", "typing", "hooks", "governance-controls"):
        row = records[name]
        result = row["result"]
        require(type(result) is dict, "missing tool observation")
        expected = dict(inputs=inputs, exclusions=[])
        if name in ("format", "typing"):
            checked = len(formatted if name == "format" else typed)
            lines = [
                f"{checked} files already formatted"
                if name == "format"
                else f"Success: no issues found in {checked} source files"
            ]
            expected.update(files=checked)
        elif name == "lint":
            lines = ["All checks passed!"]
            expected.update(files=len(ruff_sources | {"pyproject.toml"}))
        elif name == "hooks":
            # The locked CLI prints names on success and omits IDs. Cross-check
            # that output against the protected observer's config and child exits.
            lines = [label.ljust(73, ".") + "Passed" for _, label, _ in _HOOKS]
            expected.update(
                config=_HOOK_CONFIG,
                hooks=[dict(id=key, argv=cmd.split(), exit=0) for key, _, cmd in _HOOKS],
            )
        else:
            history_key = result.get("history", "")
            raw = _read(trust, history_key)
            history = json.loads(raw, object_pairs_hook=_unique)
            blob = hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()
            require(
                type(history) is list
                and bool(history)
                and paths.get("status/owner_history.json") == ["100644", blob],
                "missing or substituted governance history",
            )
            revisions = len(history)
            expected.update(
                history=history_key, views=7, revisions=revisions, governed=339, reserved=122
            )
            lines = [
                f"7 synchronized views, {revisions} historical revisions, "
                "339 governed requirements plus 122 reserved rows"
            ]
        same(result, expected, "wrong tool observation")
        same(
            [row["transcript"]["stdout"].replace("\r\n", "\n"), row["transcript"]["stderr"]],
            ["\n".join(lines) + "\n", ""],
            "incomplete tool output",
        )


_DURATION = r"\d+(?:\.\d+)?(?:ms|s|m \d+(?:\.\d+)?s)"
_PYTIME = r"\d+\.\d+s(?: \(\d+:\d{2}:\d{2}\))?"


def _uv(name: str, out: str, err: str, packages: Object, python: str) -> None:
    count = len(packages)
    require(out == "" and count > 0, "unexpected uv output")
    lines = err.splitlines()
    paths = r"[A-Za-z0-9_./:\\\- %()+]+"
    if lines and lines[0].startswith("Using CPython "):
        require(
            re.fullmatch(
                rf"Using CPython {re.escape(python)}(?: interpreter at: {paths})?", lines[0]
            )
            is not None,
            "wrong uv interpreter",
        )
        lines.pop(0)
    if name == "locked-dependencies":
        require(
            len(lines) == 1
            and re.fullmatch(rf"Resolved {count} packages? in {_DURATION}", lines[0]) is not None,
            "missing exact lock resolution",
        )
        return
    require(len(lines) > count, "missing installation transcript")
    header, rows = lines[:-count], lines[-count:]
    progress = (
        rf"Creating virtual environment at: {paths}\n"
        rf"(?:   Building pacd-simulation @ (?P<source>file:///{paths})\n"
        r"      Built pacd-simulation @ (?P=source)\n)?"
        rf"(?:Prepared (?P<prepared>[1-9]\d*) packages? in {_DURATION}\n)?"
        rf"Installed {count} packages? in {_DURATION}"
    )
    build = re.fullmatch(progress, "\n".join(header))
    if build is None:
        raise ValueError("invalid fresh installation")
    require(int(build["prepared"] or 0) <= count, "impossible preparation count")
    names = []
    for row in rows:
        match = re.fullmatch(
            rf" \+ ([a-z0-9-]+)==([A-Za-z0-9.+-]+)( \(from file:///{paths}\))?", row
        )
        if match is None:
            raise ValueError("missing package")
        package, version, source = match.groups()
        require(
            packages.get(package) == version and bool(source) == (package == "pacd-simulation"),
            "wrong installed distribution",
        )
        if source and build["source"]:
            same(source, f" (from {build['source']})", "different editable build source")
        names.append(package)
    require(len(set(names)) == count, "duplicate installed package")


def _pytest_progress(name: str, lines: list[str], count: int, python: str) -> None:
    if name == "branch-coverage":
        require(
            len(lines) >= 5
            and re.fullmatch(r"=+ tests coverage =+", lines[-4]) is not None
            and re.fullmatch(
                rf"_+ coverage: platform [a-z0-9]+, python {re.escape(python)}-final-0 _+",
                lines[-3],
            )
            is not None
            and lines[-2:] == ["", "Coverage JSON written to file ../../var/coverage.json"],
            "invalid coverage completion",
        )
        lines = lines[:-4]
    seen = 0
    for line in lines:
        match = re.fullmatch(r"(\.+) +\[ *(\d{1,3})%\]", line)
        if match is None:
            raise ValueError("incomplete pytest progress")
        seen += len(match[1])
        require(int(match[2]) == seen * 100 // count, "incorrect pytest progress")
    require(seen == count, "incomplete pytest execution")


def _transcript(name: str, record: Object, python: str) -> None:
    streams = fields(record["transcript"], "stdout", "stderr")
    out, err = streams["stdout"], streams["stderr"]
    require(type(out) is str and type(err) is str, "missing command streams")
    if name in ("clean-checkout", "clean-recheck"):
        same(streams, dict(stdout="", stderr=""), "dirty checkout transcript")
        return
    if name == "reportability-denial":
        require(out == "", "unexpected reportable output")
        same(
            json.loads(err, object_pairs_hook=_unique),
            dict(
                status="DENIED",
                reportable=False,
                reason="Author approval record is absent or not a regular file",
                evidence_label=POLICY["evidence_class"],
                valid=False,
                semantic_content_valid=False,
                execution_identity_assured=False,
                historical_control_file_inode_continuity_assured=False,
                identity_assurance_scope="LOCAL_COOPERATIVE_CONTENT_PATH_AND_RUN_BINDING",
            ),
            "wrong refusal output",
        )
        return
    _detail(out + "\n" + err)
    if name == "test-collection":
        lines = out.splitlines()
        require(not err and bool(lines), "unexpected collection diagnostic")
        printed = [s for s in lines[:-1] if s]
        same(sorted(printed), record["result"], "collection transcript mismatch")
        require(
            bool(printed)
            and all(s.startswith("tests/") and "::" in s for s in printed)
            and re.fullmatch(rf"{len(printed)} tests? collected in {_PYTIME}", lines[-1])
            is not None,
            "incomplete collection transcript",
        )
    elif "pytest" in record["invocation"].get("argv", []):
        lines = out.splitlines()
        require(not err and bool(lines), "unexpected pytest diagnostic")
        match = re.fullmatch(rf"([1-9]\d*) passed in {_PYTIME}", lines[-1])
        require(
            match is not None
            and type(record["result"]) is dict
            and type(record["result"].get("passed")) is list
            and int(match[1]) == len(record["result"]["passed"]),
            "inconsistent pytest transcript",
        )
        _pytest_progress(name, lines[:-1], len(record["result"]["passed"]), python)


def session_id(run: Object) -> str:
    """Start-time commitment. The issuer signs the entire completed run including finish."""
    return digest({k: v for k, v in run.items() if k != "finished"})


def _gates(trust: Trust, proof: Object, session: str, python: str) -> Object:
    """Each private transcript names its exact command or protected read-only operation."""
    gates = fields(proof["gates"], *POLICY["mandatory_gates"])
    # One canonical vault file per run. Rehash each named object separately.
    archive = fields(wire(_read(trust, proof["gate_log"])), "entries")
    entries = archive["entries"]
    require(type(entries) is list, "invalid gate log")
    records = {}
    for name, entry in zip(POLICY["mandatory_gates"], entries, strict=True):
        gate = gates[name]
        fields(gate, "status", "artifact", "skips", "exceptions")
        same([gate["status"], gate["skips"], gate["exceptions"]], ["pass", 0, []], "gate failed")
        record = fields(
            entry,
            "name",
            "session",
            "invocation",
            "exit",
            "transcript",
            "result",
        )
        same(gate["artifact"], digest(record), "wrong gate artifact")
        if name in POLICY["protected_operations"]:
            invocation = dict(operation=name, archive=trust.archive_sha256)
        else:
            invocation = dict(argv=POLICY["validation_commands"][name].split())
        same(
            [record["name"], record["session"], record["invocation"], record["exit"]],
            [name, session, invocation, 3 if name == "reportability-denial" else 0],
            "wrong gate, invocation, execution or exit",
        )
        _transcript(name, record, python)
        records[name] = record
    return records


def _reconstruction(binding: Object, run: Object, results: Object) -> None:
    inventory = binding["inventory"]
    snapshot = dict(
        head=binding["head"],
        tree=binding["integration_tree"],
        status=[],
        inputs=inventory["inputs"],
        lock=inventory["lock"],
        project=inventory["project"],
    )
    for name in ("clean-checkout", "clean-recheck"):
        same(results[name], snapshot, "dirty or substituted checkout")
    same(
        results["locked-dependencies"],
        dict(lock=inventory["lock"], project=inventory["project"], prereleases=[]),
        "unverified lock",
    )
    same(results["original-criteria"], inventory["criteria"], "criterion evidence mismatch")
    installed = run["packages"]
    require(
        type(installed) is dict
        and set(POLICY["required_packages"]) <= installed.keys()
        and all(inventory["packages"].get(k) == v and type(v) is str for k, v in installed.items()),
        "unlocked or missing tools",
    )
    same(
        results["frozen-reconstruction"],
        dict(
            fresh=True,
            uv=POLICY["uv_version"],
            lock=inventory["lock"],
            python=inventory["python"],
            interpreter=run["interpreter"],
            environment=run["environment"],
            packages=installed,
            cache=run["cache"],
        ),
        "environment drift",
    )


def _json_output(streams: Object, stderr: str = "") -> Object:
    require(all(type(v) is str for v in streams.values()), "missing native output streams")
    same(streams["stderr"].splitlines(), [stderr] if stderr else [], "unexpected diagnostic")
    data = json.loads(streams["stdout"], object_pairs_hook=_unique)
    if type(data) is not dict:
        raise ValueError("missing native report")
    return data


def _doctor(record: Object, binding: Object) -> None:
    report = _json_output(record["transcript"])
    same(record["result"], report, "doctor transcript mismatch")
    cpu, cap = report.get("cpu_count"), report.get("worker_cap")
    memory, disk = report.get("total_memory_bytes"), report.get("free_disk_bytes")
    branch = report.get("git_branch")
    _detail(branch)
    require(
        type(cpu) is int
        and number(cpu)
        and number(memory)
        and type(disk) is int
        and number(disk)
        and disk >= 20 * 1024**3
        and type(cap) is int
        and cap == min(8, max(1, cpu - 2))
        and type(branch) is str
        and branch != "HEAD"
        and ".." not in branch
        and all(
            re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", part) and not part.endswith((".", ".lock"))
            for part in branch.split("/")
        ),
        "invalid doctor environment",
    )
    python = binding["inventory"]["python"]
    details = {
        "repository_workspace_boundary": "repository is confined beneath workspace/repo",
        "interpreter_compatibility": f"running={python}; exact_pin={python}",
        "dependency_lock": "frozen lock metadata exactly matches project/runtime declarations; "
        f"lock_sha256={binding['inventory']['lock']}",
        "workspace_write_boundary": "workspace confined; nearest output parent writable=True",
        "protected_paths_not_work_roots": "workspace does not resolve into an explicit protected "
        "user folder",
        "host_resources": f"cpu={cpu}; worker_cap={cap}; memory={memory}; free_disk={disk}",
        "git_state": "commit and branch established; dirty=False",
        "configuration_schema": "all governed diagnostic inputs passed strict schema and "
        "semantic validation",
        "raw_output_and_hash_manifest": "PyArrow and standard-library SHA-256 capability available",
        "simulation_only_network_disabled": "fully validated policy selects simulated_only and "
        "network_enabled=false",
        "reportable_mode_interlock": "approval absent and reportable validation denied as required",
        "assurance_commands": "ruff=True, mypy=True, pytest=True, pip-audit=True, bandit=True, "
        "detect-secrets=True",
    }
    same(
        report,
        dict(
            passed=True,
            evidence_label=POLICY["evidence_class"],
            git_commit=binding["head"],
            git_branch=branch,
            git_dirty=False,
            cpu_count=cpu,
            worker_cap=cap,
            total_memory_bytes=memory,
            free_disk_bytes=disk,
            checks=[dict(name=k, passed=True, detail=v) for k, v in details.items()],
        ),
        "doctor interlock or identity drift",
    )


def _during(run: Object, observed: datetime) -> None:
    require(
        instant(run["started"]) <= observed <= instant(run["finished"]),
        "stale gate observation",
    )


def _audit(record: Object, binding: Object, run: Object) -> None:
    """Require pip-audit's native JSON manifest, including the editable project row."""
    data = _json_output(record["transcript"], "No known vulnerabilities found")
    fields(data, "dependencies", "fixes")
    dependencies = data["dependencies"]
    require(
        type(dependencies) is list
        and all(type(d) is dict and type(d.get("name")) is str for d in dependencies),
        "missing distribution observations",
    )
    inventory = binding["inventory"]
    same(run["packages"], inventory["packages"], "incomplete locked environment")
    project = "pacd-simulation"
    expected = [
        dict(name=k, version=v, vulns=[])
        if k != project
        else dict(name=k, skip_reason="distribution marked as editable")
        for k, v in sorted(run["packages"].items())
    ]
    same(
        [sorted(dependencies, key=lambda d: d["name"]), data["fixes"]],
        [expected, []],
        "audit finding, skip or distribution mismatch",
    )
    result = record["result"]
    require(type(result) is dict and "checked_at" in result, "undated audit")
    _during(run, instant(result["checked_at"]))
    same(
        result,
        dict(
            head=binding["head"],
            lock=inventory["lock"],
            checked_at=result["checked_at"],
            distribution_count=len(expected) - 1,
            editable=project,
            advisories=[],
            disposition="no-known-vulnerabilities",
        ),
        "incomplete audit disposition",
    )


# Only the existing, reviewed local Git tooling boundaries. A different blob,
# location or rule needs independent disposition before this route can be used.
_GIT_TOOLING = {
    "src/pacd_sim/reproducibility/doctor.py": ("79a8509125a6f977dfdbe9f0a994036ae4ea325c", 13, 85),
    "src/pacd_sim/reproducibility/reportable.py": (
        "4f71d1fc856927d94a1651a2a1bf42efb4218cf4",
        11,
        59,
    ),
}


def _bandit(trust: Trust, record: Object, binding: Object, run: Object) -> None:
    """Derive the scan denominator from actual Git blob bytes, never an observer's count."""
    inventory = binding["inventory"]
    sources = inventory["sources"]
    result = fields(
        record["result"], "head", "project", "sources", "lines", "findings", "dispositions"
    )
    texts = fields(wire(_read(trust, result["sources"])), *sources)
    lines = 0
    reviews = {}
    for path, source in sources.items():
        text = texts[path]
        require(type(text) is str, "missing source text")
        raw = text.encode()
        git_blob = f"blob {len(raw)}\0".encode() + raw
        require(
            hashlib.sha1(git_blob).hexdigest() == source["blob"]
            and len(text.splitlines()) == source["lines"],
            "wrong scan source",
        )
        lines += sum(
            1 for row in raw.splitlines() if row.strip() and not row.strip().startswith(b"#")
        )
        if path in _GIT_TOOLING:
            blob, imported, invoked = _GIT_TOOLING[path]
            require(blob == source["blob"], "unreviewed tooling revision")
            reviews[f"{path}:{imported}:B404"] = "reviewed-local-git-import"
            reviews[f"{path}:{invoked}:B603"] = "reviewed-fixed-read-only-git"
        else:
            require(not re.search(r"#\s*nosec\b", text, re.I), "unreviewed suppression")
    require(lines > 0, "empty Bandit scan")
    same(
        result,
        dict(
            head=binding["head"],
            project=inventory["project"],
            sources=result["sources"],
            lines=lines,
            findings=[],
            dispositions=reviews,
        ),
        "incomplete static analysis disposition",
    )
    streams = record["transcript"]
    messages = [
        "profile include tests: None",
        "profile exclude tests: None",
        "cli include tests: None",
        "cli exclude tests: None",
        "using config: pyproject.toml",
        f"running on Python {inventory['python']}",
    ]
    same(
        streams["stderr"].splitlines(),
        ["[main]\tINFO\t" + m for m in messages],
        "unexpected Bandit settings or diagnostics",
    )
    rows = [s.strip() for s in streams["stdout"].splitlines() if s.strip()]
    if rows and re.fullmatch(r"Working\.\.\. [ ━█-]+100% \d+:\d\d:\d\d", rows[0]):
        rows.pop(0)
    require(
        bool(rows)
        and re.fullmatch(r"Run started:\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d{6})?\+00:00", rows[0])
        is not None,
        "missing Bandit timestamp",
    )
    _during(
        run, datetime.fromisoformat(rows[0].removeprefix("Run started:")).replace(microsecond=0)
    )
    ranks = ["Undefined: 0", "Low: 0", "Medium: 0", "High: 0"]
    same(
        rows[1:],
        [
            "Test results:",
            "No issues identified.",
            "Code scanned:",
            f"Total lines of code: {lines}",
            "Total lines skipped (#nosec): 0",
            "Total potential issues skipped due to specifically being disabled "
            f"(e.g., #nosec BXXX): {len(reviews)}",
            "Run metrics:",
            "Total issues (by severity):",
            *ranks,
            "Total issues (by confidence):",
            *ranks,
            "Files skipped (0):",
        ],
        "unexpected Bandit issues, skips or coverage",
    )


# SHA-256 of compact sorted-key JSON for the locked detect-secrets defaults
# (plugins_used and filters_used). The native entropy limits are floating point.
_DETECTOR_DEFAULTS = "f1e02df720bbd8ff4bd5a2d18e8689e0f351d43b794cbf3e7eed2e5818dfba78"


def _fingerprints(
    streams: Object, run: Object, counts: dict[str, int], excluded: set[str], tracked: bool
) -> tuple[datetime, dict[str, int], dict[str, int]]:
    native = fields(
        _json_output(streams), "version", "generated_at", "plugins_used", "filters_used", "results"
    )
    when = instant(native["generated_at"])
    _during(run, when)
    settings = {key: native[key] for key in ("plugins_used", "filters_used")}
    raw = json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()
    require(
        native["version"] == run["packages"]["detect-secrets"]
        and hashlib.sha256(raw).hexdigest() == _DETECTOR_DEFAULTS
        and type(native["results"]) is dict,
        "wrong detector version or settings",
    )
    found: dict[str, int] = {}
    projection: dict[str, int] = {}

    def identity(path: str) -> str:
        return "/".join(
            unicodedata.normalize("NFKC", part).casefold().rstrip(" .") for part in path.split("/")
        )

    inventory = {identity(p): p for p in counts}
    require(len(inventory) == len(counts), "ambiguous scan inventory")
    paths: set[str] = set()
    for name, items in native["results"].items():
        path = name.replace("\\", "/")
        require(
            not {".", "..", ""}.intersection(path.split("/"))
            and ":" not in path
            and path.isprintable()
            and identity(path) not in paths
            and inventory.get(identity(path), path) == path
            and path not in excluded
            and (not tracked or path in counts)
            and type(items) is list
            and bool(items),
            "invalid finding location",
        )
        paths.add(identity(path))
        for item in items:
            fields(item, "filename", "type", "hashed_secret", "line_number", "is_verified")
            _detail(item["type"])
            fingerprint = digest([path, item["type"], item["hashed_secret"]])
            require(
                item["filename"] == name
                and oid(item["hashed_secret"])
                and number(item["line_number"])
                and (path not in counts or item["line_number"] <= counts[path])
                and item["is_verified"] is False
                and fingerprint not in found,
                "invalid, verified or duplicate finding",
            )
            found[fingerprint] = item["line_number"]
            if path in counts:
                projection[fingerprint] = item["line_number"]
    return when, found, projection


def _scan(
    trust: Trust, record: Object, binding: Object, run: Object, owner_inputs: Object | None
) -> tuple[list[dict[str, int]], list[dict[str, int]]]:
    result = fields(record["result"], "head", "inputs", "baseline", "dispositions")
    same(
        [result["head"], result["inputs"]],
        [binding["head"], binding["inventory"]["inputs"]],
        "wrong scan subject",
    )
    baseline = fields(
        wire(_read(trust, result["baseline"])),
        "session",
        "base",
        "tree",
        "invocation",
        "exit",
        "transcript",
    )
    same(
        [baseline[k] for k in ("session", "base", "tree", "invocation", "exit")],
        [record["session"], binding["base"], binding["base_tree"], record["invocation"], 0],
        "unbound fingerprint baseline",
    )
    inventory = binding["inventory"]
    manifest = wire(_read(trust, inventory["inputs"]))
    counts = inventory["line_counts"]
    changed = {v["path"] for v in wire(_read(trust, binding["scope"]))["changes"]}
    require(
        counts.keys() == manifest.keys()
        and changed <= manifest.keys()
        and all(type(n) is int and n >= 0 for n in counts.values()),
        "inconsistent scan inventory",
    )
    added = changed
    if owner_inputs is not None:
        # The owner route also edits existing paths. The complete, tree-checked
        # base determines which ones were absent, including in the all-files scan.
        added = manifest.keys() - owner_inputs.keys()
        require(
            owner_inputs.keys() <= manifest.keys() and added <= changed,
            "inconsistent owner scan inventory",
        )
    tracked = record["name"] == "secret-scan"
    base_time, known, base_projection = _fingerprints(
        fields(baseline["transcript"], "stdout", "stderr"), run, counts, added, tracked
    )
    scan_time, found, head_projection = _fingerprints(
        record["transcript"], run, counts, set(), tracked
    )
    # Even on edited paths both scans must retain every fingerprint at the
    # same physical line. A lost or relocated finding requires investigation.
    require(base_time <= scan_time and known.items() <= found.items(), "lost baseline finding")
    reviews = fields(result["dispositions"], *found)
    for key, line in found.items():
        decision = fields(reviews[key], "origin", "line", "disposition", "investigation")
        same(
            [decision["origin"], decision["line"], decision["disposition"]],
            ["known" if key in known else "added", line, "false-positive"],
            "unresolved or misclassified finding",
        )
        _detail(decision["investigation"])
        require(
            any(c.isalpha() for c in decision["investigation"]),
            "missing finding investigation",
        )
    return [known, found], [base_projection, head_projection]


def _assurance(
    trust: Trust, records: Object, binding: Object, run: Object, owner_inputs: Object | None
) -> str:
    _doctor(records["doctor"], binding)
    _audit(records["vulnerability-audit"], binding, run)
    _bandit(trust, records["static-analysis"], binding, run)
    tracked, _ = _scan(trust, records["secret-scan"], binding, run, owner_inputs)
    all_files, projected = _scan(trust, records["all-files-scan"], binding, run, owner_inputs)
    # Reconcile in both directions, separately on the base and the candidate.
    # Additional untracked results still need their own independent dispositions.
    same(tracked, projected, "inconsistent tracked findings across scan scopes")
    return digest([tracked, all_files])


def _denial(observed: Object) -> None:
    fields(observed, "status", "reportable", "reason", "before", "after")
    same(
        [observed["status"], observed["reportable"], observed["reason"]],
        ["DENIED", False, "Author approval record is absent or not a regular file"],
        "unexpected refusal",
    )
    before = fields(observed["before"], "runs", "receipts", "invocations", "contents")
    require(
        all(type(before[k]) is int and before[k] >= 0 for k in ("runs", "receipts", "invocations"))
        and sha(before["contents"]),
        "missing output inventory",
    )
    same(observed["after"], before, "reportability check mutated storage")


def _totals(count: int) -> Object:
    require(number(count), "empty selection")
    return dict(
        collected=count,
        passed=count,
        failed=0,
        skipped=0,
        errors=0,
        xfailed=0,
        xpassed=0,
        deselected=0,
    )


def _collection(nodes: list[str], tests: Object) -> None:
    require(
        type(nodes) is list
        and all(type(n) is str and re.fullmatch(r"[^:\s]+::test_\w+(?:\[.*\])?", n) for n in nodes)
        and nodes == sorted(set(nodes)),
        "ambiguous collection",
    )
    functions = {
        f"{path}::{name}" for path, module in tests.items() for name in module["functions"]
    }
    require({n.partition("[")[0] for n in nodes} == functions, "wrong Git test inventory")


def _base_collection(trust: Trust, reference: str, scope: Object) -> list[str]:
    """Read independent native collection from the protected base, never a PR receipt."""
    row = fields(
        wire(_read(trust, reference)),
        "base",
        "tree",
        "invocation",
        "exit",
        "transcript",
        "result",
    )
    same(
        [row["base"], row["tree"], row["invocation"], row["exit"]],
        [
            scope["base"],
            scope["base_tree"],
            dict(argv=POLICY["validation_commands"]["test-collection"].split()),
            0,
        ],
        "wrong base collection",
    )
    _transcript("test-collection", row, scope["inventory"]["python"])
    nodes: list[str] = row["result"]
    return nodes


def base_nodes(trust: Trust, reference: str, scope: Object) -> list[str]:
    """The automatic lanes accept additions only. Keep this check independent of owner data."""
    nodes = _base_collection(trust, reference, scope)
    inventory = scope["inventory"]
    added = {change["path"] for change in scope["changes"]}
    tests = {path: info for path, info in inventory["tests"].items() if path not in added}
    _collection(nodes, tests)
    return nodes


def _tests(proof: Object, results: Object, tests: Object) -> list[str]:
    """Require complete module and function discovery and all parameterized node IDs."""
    nodes: list[str] = results["test-collection"]
    _collection(nodes, tests)
    same(proof["regression"], _totals(len(nodes)), "incomplete regression")
    selections = {"full-regression": "tests", "branch-coverage": "tests"}
    selections.update({"targeted-" + f: "tests/" + f for f in POLICY["families"]})
    for gate in ("deterministic-replay", "regeneration"):
        selections[gate] = POLICY["validation_commands"][gate].split()[-1]
    for gate, selection in selections.items():
        prefix = selection + ("::" if selection.endswith(".py") else "/")
        expected = [n for n in nodes if n.startswith(prefix)]
        same(
            results[gate],
            dict(
                selection=selection,
                collected=expected,
                passed=expected,
                totals=_totals(len(expected)),
                report=proof["coverage"]["report"] if gate == "branch-coverage" else None,
            ),
            "incomplete or substituted test results",
        )
    return nodes


def _operations(
    trust: Trust,
    records: Object,
    binding: Object,
    run: Object,
    nodes: list[str],
    owner_baseline: tuple[str, ...] | None,
) -> None:
    """Recover the same Git scope and PR observation used to construct the subject."""
    scope = wire(_read(trust, binding["scope"]))
    observation = wire(_read(trust, binding["observation"]))
    inventory = binding["inventory"]
    versions = scope["changes"]
    require(len(versions) == binding["versions"] > 0, "incomplete history")
    if owner_baseline is None:
        added = {change["path"] for change in versions}
        legacy = base_nodes(trust, observation["base_collection"], scope)
        same(
            [n for n in nodes if n.partition("::")[0] not in added],
            legacy,
            "independent collection detected legacy test collection drift",
        )
    else:
        # Edited modules can add cases. No original parameter expansion may disappear.
        legacy = list(owner_baseline)
        require(set(legacy) <= set(nodes), "missing original test case")
    require(bool(legacy), "missing compatibility inventory")

    def witnesses(module: str, *required: str) -> list[str]:
        matches = [n for n in legacy if n.startswith("tests/" + module + ".py::")]
        functions = {n.partition("::")[2].partition("[")[0] for n in matches}
        require(set(required) <= functions, "missing protected regression witnesses")
        return matches

    expected = {
        "isolation": dict(
            sources=digest(inventory["sources"]),
            network=False,
            external_effects=[],
            witnesses=witnesses(
                "unit/test_metrics_isolation",
                "test_raw_summary_api_accepts_no_live_state_or_configuration",
                "test_metrics_module_imports_no_live_simulation_control_layer",
            ),
        ),
        "external-boundaries": dict(
            sources=digest(inventory["sources"]),
            dependencies=digest(run["packages"]),
            reachable_external_calls=[],
            brokers=["SimulatedExecutionBroker"],
            witnesses=witnesses(
                "negative/test_simulation_execution_boundary",
                "test_simulation_modules_import_no_network_socket_or_subprocess_clients",
                "test_simulation_modules_do_not_dynamically_execute_configuration",
                "test_execution_package_exposes_only_simulated_broker_classes",
            ),
        ),
        "legacy-compatibility": dict(
            base=binding["base"],
            tree=binding["integration_tree"],
            passed=legacy,
            totals=_totals(len(legacy)),
            constructors=witnesses(
                "unit/test_result_constructor_compatibility",
                "test_readers_keep_the_original_summary_positions",
                "test_added_projections_require_their_names",
            ),
            manifests=witnesses(
                "unit/test_run_limitations",
                "test_legacy_configuration_and_manifest_keep_exact_wire",
            ),
        ),
        "original-criteria": inventory["criteria"],
        "reconciliation": dict(
            template="259209d49e39ae3524fa8d2071a46f13182dcdc51965b12a39eebbaa4d03dd2f",
            criteria=inventory["criteria"],
            units=558,
            metrics=47,
            workstreams=18,
            packages=16,
            missing_evidence=[],
            unresolved_links=[],
        ),
        "evidence-integrity": dict(
            inputs=inventory["inputs"],
            scope=binding["scope"],
            observation=binding["observation"],
            sources=records["static-analysis"]["result"]["sources"],
            baselines={
                name: records[name]["result"]["baseline"]
                for name in ("secret-scan", "all-files-scan")
            },
            mismatches=[],
        ),
        "public-release-history": dict(
            base=binding["base"],
            head=binding["head"],
            cumulative_tree=binding["integration_tree"],
            versions=[digest(change) for change in versions],
            unsafe_identities=[],
            unsafe_messages=[],
            unsafe_contents=[],
        ),
        "hosted-jobs": observation["hosted"],
        "integration-tree": {
            k: binding[k]
            for k in (
                "base",
                "base_tree",
                "head",
                "head_tree",
                "tested",
                "parents",
                "integration_tree",
            )
        },
    }
    fields(expected, *POLICY["protected_operations"])
    principal = trust.config()["people"][run["role"]]
    for name, result in expected.items():
        row = records[name]
        same(row["result"], result, f"{name} differs from independent collection or observation")
        capture = wire(row["transcript"]["stdout"].encode())
        _during(run, instant(capture.get("observed_at", "")))
        same(
            capture,
            dict(
                invocation=row["invocation"],
                session=row["session"],
                principal=principal,
                observed_at=capture["observed_at"],
                result=result,
            ),
            "wrong protected operation transcript",
        )
        require(row["transcript"]["stderr"] == "", "unexpected protected diagnostic")


def _unique(pairs: list[tuple[str, Any]]) -> Object:
    value = dict(pairs)
    require(len(value) == len(pairs), "duplicate native report key")
    return value


def _file_coverage(data: Object, length: int) -> tuple[Object, list[str], Counter[str]]:
    """Check coverage.py line and arc sets, including negative function-exit destinations."""
    require(type(data) is dict, "invalid file report")
    gaps = []
    lines: set[int] = set()
    arcs: set[tuple[int, int]] = set()
    counts: Counter[str] = Counter()
    for kind in ("executed", "missing"):
        rows, branches = data.get(kind + "_lines"), data.get(kind + "_branches")
        if type(rows) is not list or type(branches) is not list:
            raise ValueError("incomplete coverage file")
        for line in rows:
            require(number(line) and line <= length and line not in lines, "invalid line")
            lines.add(line)
            if kind == "missing":
                gaps.append(str(line))
        for branch in branches:
            require(type(branch) is list and len(branch) == 2, "invalid arc")
            start, end = branch
            require(
                number(start)
                and start <= length
                and type(end) is int
                and 0 < abs(end) <= length
                and (start, end) not in arcs,
                "unbound arc",
            )
            arcs.add((start, end))
            if kind == "missing":
                gaps.append(f"{start}->{end}")
        status = "covered" if kind == "executed" else "missing"
        counts[status + "_lines"] = len(rows)
        counts[status + "_branches"] = len(branches)
    counts["num_statements"] = len(lines)
    counts["num_branches"] = len(arcs)
    excluded = data.get("excluded_lines")
    if type(excluded) is not list:
        raise ValueError("missing exclusions")
    for line in excluded:
        require(number(line) and line <= length and line not in lines, "invalid exclusion")
        gaps.append(f"excluded:{line}")
    require(len(excluded) == len(set(excluded)), "duplicate exclusion")
    counts["excluded_lines"] = len(excluded)
    require(
        all(start in lines and (end < 0 or end in lines) for start, end in arcs)
        and all(count >= 2 for count in Counter(start for start, _ in arcs).values()),
        "incomplete branch surface",
    )
    executed = set(data["executed_lines"])
    counts["num_partial_branches"] = sum(start in executed for start, _ in data["missing_branches"])
    require(
        all(
            start in executed and (end < 0 or end in executed)
            for start, end in data["executed_branches"]
        ),
        "executed branch crossed a missing statement",
    )
    return (
        dict(lines=sorted(lines), arcs=[list(a) for a in sorted(arcs)], excluded=sorted(excluded)),
        gaps,
        counts,
    )


def _counts(summary: Object, counts: Counter[str]) -> None:
    require(type(summary) is dict, "missing coverage summary")
    same({k: summary.get(k) for k in counts}, dict(counts), "inconsistent coverage totals")


def _coverage(
    trust: Trust, coverage: Object, inventory: Object, nodes: list[str], run: Object
) -> str:
    sources = inventory["sources"]
    same(
        [coverage["branch"], coverage["source_files"], coverage["missing_files"]],
        [True, len(sources), []],
        "incomplete source coverage",
    )
    # Retain the native coverage.py JSON, including its exact original bytes.
    raw = _read(trust, coverage["report"], POLICY["maximum_inventory_bytes"])
    document = json.loads(raw.decode("utf8"), object_pairs_hook=_unique)
    require(
        type(document) is dict
        and type(document.get("meta")) is dict
        and document["meta"].get("branch_coverage") is True
        and document["meta"].get("version") == run["packages"]["coverage"]
        and type(document.get("files")) is dict,
        "branch-aware report required",
    )
    # coverage.py emits local wall time. The protected runner attests the offset.
    offset = coverage["utc_offset_minutes"]
    timestamp = document["meta"].get("timestamp")
    require(
        type(timestamp) is str and type(offset) is int and -840 <= offset <= 840,
        "unknown coverage clock",
    )
    local = datetime.fromisoformat(timestamp)
    zone = timezone(timedelta(minutes=offset))
    if local.tzinfo is None:
        local = local.replace(tzinfo=zone)
    when = local.astimezone(UTC).replace(microsecond=0)
    require(
        local.utcoffset() == zone.utcoffset(None)
        and instant(run["started"]) <= when <= instant(run["finished"]),
        "stale coverage report",
    )
    files = {k.replace("\\", "/"): v for k, v in document["files"].items()}
    require(len(files) == len(document["files"]) and files.keys() == sources.keys(), "source drift")
    expected = {}
    missing: set[str] = set()
    totals: Counter[str] = Counter()
    for path, source in sources.items():
        surface, gaps, counts = _file_coverage(files[path], source["lines"])
        require(bool(surface["lines"]) or path.endswith("/__init__.py"), "empty source report")
        _counts(files[path].get("summary"), counts)
        totals.update(counts)
        expected[path] = surface
        missing.update(f"{path}:{gap}" for gap in gaps)
    _counts(document.get("totals"), totals)
    require(totals["num_branches"] > 0, "no measured branches")
    # Agreement between runners cannot detect an omission common to all
    # three reports. Require the separately measured, source-bound denominator.
    key = digest(
        dict(
            sources=sources,
            python=inventory["python"],
            coverage=inventory["packages"]["coverage"],
            project=inventory["project"],
            lock=inventory["lock"],
        )
    )
    require(
        trust.config()["coverage_surfaces"].get(key) == digest(expected),
        "independent collection found unrecognized statement, exclusion or branch inventory",
    )
    # Review all gaps so an omitted or relabeled safety-critical path cannot evade review.
    decisions = fields(coverage["dispositions"], *missing)
    for decision in decisions.values():
        fields(decision, "safety_critical", "risk", "disposition", "challenge")
        require(type(decision["safety_critical"]) is bool, "unclassified gap")
        _detail(decision["risk"])
        require(any(c.isalpha() for c in decision["risk"]), "missing risk assessment")
        if decision["disposition"] == "risk-assessed":
            require(not decision["safety_critical"], "critical gap requires a focused challenge")
            require(decision["challenge"] is None, "ambiguous gap assessment")
        else:
            require(
                decision["disposition"] == "focused-challenge" and decision["challenge"] in nodes,
                "unresolved or untested gap",
            )
    return digest(expected)


def _repeat(
    trust: Trust,
    binding: Object,
    proof: Object,
    role: str,
    used: set[str],
    issued: datetime,
    *,
    owner_baseline: tuple[str, ...] | None = None,
) -> tuple[list[str], str, str]:
    fields(
        proof, "class", "cpu_only", "isolated", "run", "gates", "gate_log", "regression", "coverage"
    )
    same(
        [proof["class"], proof["cpu_only"], proof["isolated"]],
        [POLICY["evidence_class"], True, True],
        "invalid validation class",
    )
    run = fields(
        proof["run"],
        "subject",
        "role",
        "started",
        "finished",
        "checkout",
        "environment",
        "interpreter",
        "cache",
        "packages",
    )
    same([run["subject"], run["role"]], [digest(binding), role], "stale or relabeled session")
    require(
        instant(binding["challenge"]["issued"])
        <= instant(run["started"])
        <= instant(run["finished"])
        <= issued,
        "stale execution interval",
    )
    for key in ("checkout", "environment", "interpreter", "cache"):
        value = run[key]
        require(sha(value) and len(set(value)) > 1, "missing execution identity")
        if key in ("checkout", "environment", "cache"):
            require(value not in used, "shared review environment")
            used.add(value)
    fields(
        proof["coverage"],
        "branch",
        "source_files",
        "missing_files",
        "report",
        "dispositions",
        "utc_offset_minutes",
    )
    python = binding["inventory"]["python"]
    records = _gates(trust, proof, session_id(run), python)
    results = {name: record["result"] for name, record in records.items()}
    _reconstruction(binding, run, results)
    owner_inputs = None
    if owner_baseline is not None:
        require(
            binding["challenge"]["mode"] == "owner-preflight"
            and binding["pr"] in (50, 51)
            and binding["lane"] not in POLICY["allowed_lanes"],
            "wrong review mode",
        )
        scope = wire(_read(trust, binding["scope"]))
        owner_inputs = wire(_read(trust, scope["base_inputs"]))
        if binding["pr"] == 51:
            _owner_projection(
                scope,
                owner_inputs,
                wire(_read(trust, binding["inventory"]["inputs"])),
            )
    scans = _assurance(trust, records, binding, run, owner_inputs)
    for step in ("locked-dependencies", "frozen-reconstruction"):
        streams = records[step]["transcript"]
        _uv(step, streams["stdout"], streams["stderr"], run["packages"], python)
    _denial(results["reportability-denial"])
    inventory = binding["inventory"]
    nodes = _tests(proof, results, inventory["tests"])
    _tooling(trust, records, inventory)
    _operations(trust, records, binding, run, nodes, owner_baseline)
    surface = _coverage(trust, proof["coverage"], inventory, nodes, run)
    report = proof["coverage"]["report"]
    require(report not in used, "shared coverage report")
    used.add(report)
    return nodes, surface, scans


def verify_validation(
    trust: Trust, binding: Object, bodies: Object, issued: dict[str, datetime]
) -> None:
    """Every independent issuer signs a fresh reconstruction and the exact obligation set."""
    _verify_validation(trust, binding, bodies, issued, None)


def _verify_validation(
    trust: Trust,
    binding: Object,
    bodies: Object,
    issued: dict[str, datetime],
    owner_baseline: tuple[str, ...] | None,
) -> None:
    same(binding["validation_scope"], validation_scope(binding["inventory"]), "scope drift")
    used: set[str] = set()
    proof = bodies["validation"]
    expected = _repeat(
        trust,
        binding,
        proof,
        "validation",
        used,
        issued["validation"],
        owner_baseline=owner_baseline,
    )
    criterion_examples: set[str] = set()
    for role in ("behavior", "compatibility"):
        review = bodies[role]
        require(issued[role] >= issued["validation"], "review predates signed validation")
        same(
            [review["reviewed_coverage"], review["builder_claims_only"], review["unexecuted"]],
            [digest(proof["coverage"]), True, []],
            "unreviewed coverage or incomplete review",
        )
        for example in fields(review["challenges"], *POLICY["review_challenges"]).values():
            fields(example, "counterexample", "consequence")
            for text in (example["counterexample"], example["consequence"]):
                _detail(text)
                require(any(c.isalpha() for c in text), "missing challenge explanation")
        scope = review["challenges"]["criterion-scope-and-limitations"]
        counterexample = " ".join(re.findall(r"[^\W_]+", scope["counterexample"].casefold()))
        require(counterexample not in criterion_examples, "reused criterion challenge")
        criterion_examples.add(counterexample)
        observed = _repeat(
            trust, binding, review["rerun"], role, used, issued[role], owner_baseline=owner_baseline
        )
        require(observed == expected, "independent collection, measurement or fingerprint drift")
