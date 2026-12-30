"""Isolated integration fixtures. No network, project credential or actual merge."""

import base64
import hashlib
import importlib
import json
from datetime import UTC, datetime, timedelta
from functools import cached_property
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT


def detector_settings() -> dict[str, Any]:
    names = (
        "ArtifactoryDetector AWSKeyDetector AzureStorageKeyDetector Base64HighEntropyString "
        "BasicAuthDetector CloudantDetector DiscordBotTokenDetector GitHubTokenDetector "
        "GitLabTokenDetector HexHighEntropyString IbmCloudIamDetector IbmCosHmacDetector "
        "IPPublicDetector JwtTokenDetector KeywordDetector MailchimpDetector NpmDetector "
        "OpenAIDetector PrivateKeyDetector PypiTokenDetector SendGridDetector SlackDetector "
        "SoftlayerDetector SquareOAuthDetector StripeDetector TelegramBotTokenDetector "
        "TwilioKeyDetector"
    ).split()
    options: dict[str, Any] = {
        "Base64HighEntropyString": {"limit": 4.5},
        "HexHighEntropyString": {"limit": 3.0},
        "KeywordDetector": {"keyword_exclude": ""},
    }
    heuristics = (
        "indirect_reference likely_id_string lock_file not_alphanumeric_string potential_uuid "
        "prefixed_with_dollar_sign sequential_string swagger_file templated_secret"
    ).split()
    return dict(
        plugins_used=[dict(name=k, **options.get(k, {})) for k in names],
        filters_used=[
            dict(path="detect_secrets.filters.allowlist.is_line_allowlisted"),
            dict(
                path="detect_secrets.filters.common.is_ignored_due_to_verification_policies",
                min_level=2,
            ),
            *[dict(path="detect_secrets.filters.heuristic.is_" + k) for k in heuristics],
        ],
    )


def doctor(subject: dict[str, Any]) -> dict[str, Any]:
    observed = [
        ("repository_workspace_boundary", "repository is confined beneath workspace/repo"),
        ("interpreter_compatibility", "running=3.13.15; exact_pin=3.13.15"),
        (
            "dependency_lock",
            "frozen lock metadata exactly matches project/runtime declarations; "
            "lock_sha256=" + subject["inventory"]["lock"],
        ),
        ("workspace_write_boundary", "workspace confined; nearest output parent writable=True"),
        (
            "protected_paths_not_work_roots",
            "workspace does not resolve into an explicit protected user folder",
        ),
        ("host_resources", "cpu=4; worker_cap=2; memory=8589934592; free_disk=42949672960"),
        ("git_state", "commit and branch established; dirty=False"),
        (
            "configuration_schema",
            "all governed diagnostic inputs passed strict schema and semantic validation",
        ),
        (
            "raw_output_and_hash_manifest",
            "PyArrow and standard-library SHA-256 capability available",
        ),
        (
            "simulation_only_network_disabled",
            "fully validated policy selects simulated_only and network_enabled=false",
        ),
        (
            "reportable_mode_interlock",
            "approval absent and reportable validation denied as required",
        ),
        (
            "assurance_commands",
            "ruff=True, mypy=True, pytest=True, pip-audit=True, bandit=True, detect-secrets=True",
        ),
    ]
    return dict(
        git_commit=subject["head"],
        git_dirty=False,
        git_branch="review",
        evidence_label="NON_REPORTABLE_DIAGNOSTIC",
        passed=True,
        cpu_count=4,
        worker_cap=2,
        total_memory_bytes=8589934592,
        free_disk_bytes=42949672960,
        checks=[dict(name=k, passed=True, detail=v) for k, v in observed],
    )


def bandit_output(stamp: str, lines: int) -> tuple[str, str]:
    when = stamp.replace("T", " ").replace("Z", "+00:00")
    ranks = "\t\tUndefined: 0\n\t\tLow: 0\n\t\tMedium: 0\n\t\tHigh: 0\n"
    out = (
        f"Run started:{when}\n\nTest results:\n\tNo issues identified.\n\nCode scanned:\n"
        f"\tTotal lines of code: {lines}\n\tTotal lines skipped (#nosec): 0\n"
        "\tTotal potential issues skipped due to specifically being disabled "
        "(e.g., #nosec BXXX): 0\n\nRun metrics:\n"
        f"\tTotal issues (by severity):\n{ranks}\tTotal issues (by confidence):\n{ranks}"
        "Files skipped (0):\n"
    )
    err = (
        "[main]\tINFO\tprofile include tests: None\n[main]\tINFO\tprofile exclude tests: None\n"
        "[main]\tINFO\tcli include tests: None\n[main]\tINFO\tcli exclude tests: None\n"
        "[main]\tINFO\tusing config: pyproject.toml\n[main]\tINFO\trunning on Python 3.13.15\n"
    )
    return out, err


class Store:
    def __init__(self, binary: Path, source: dict[str, Any]):
        self.binary = binary
        self.source = source
        self.workflow_path = ".github/workflows/pacd-validation.yml"
        self.workflow = (REPO_ROOT / self.workflow_path).read_bytes().replace(b"\r\n", b"\n")

    def tree(self, revision: str) -> dict[str, tuple[bytes, str]]:
        assert revision == self.source["base"]
        return {self.workflow_path: (b"100644", "1" * 40)}

    def blob(self, name: str) -> bytes:
        assert name == "1" * 40
        return self.workflow

    def read(self, *args: str) -> bytes:
        if args == ("rev-parse", "--is-bare-repository"):
            return b"true"
        if args == ("rev-parse", "--is-shallow-repository"):
            return b"false"
        if args == ("rev-parse", "--verify", "refs/heads/main^{commit}"):
            return str(self.source["base"]).encode()
        assert args == ("cat-file", "commit", self.source["merge_commit"])
        return (
            "tree "
            + str(self.source["integration_tree"])
            + "\n"
            + "".join("parent " + p + "\n" for p in self.source["parents"])
        ).encode()


class Fixture:
    """Typed boundary for synthetic control-plane data and an in-memory receipt oracle."""

    def __init__(self, tmp_path: Path, patch: pytest.MonkeyPatch):
        patch.syspath_prepend(str(REPO_ROOT / "tools"))
        self.t = importlib.import_module("integration.trust")
        self.v = importlib.import_module("integration.verify")
        self.r = importlib.import_module("integration.rules")
        self.s = importlib.import_module("integration.scope")
        self.a = importlib.import_module("integration.attest")
        self.root = tmp_path.resolve()
        self.vault = self.root / "vault"
        self.vault.mkdir()
        self.now = datetime(2030, 1, 3, 12, tzinfo=UTC)
        self.stamp = self.t.stamp
        self.canonical = self.a.canonical
        self.digest = self.s.digest
        self.ssh = self.root / "verifier"
        self.ssh.write_bytes(b"isolated verifier fixture")
        git = self.root / "git"
        git.write_bytes(b"isolated object store fixture")
        self.source_text = "def check(flag):\n    if flag:\n        return True\n    return False\n"
        # Two pre-measured synthetic inputs. No report supplies the denominator.
        path = "src/pacd_sim/guard.py"
        surfaces = {}
        for excluded in ([], [5]):
            suffix = "import typing  # pragma: no cover\n" if excluded else ""
            raw = (self.source_text + suffix).encode()
            source_blob = hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()
            key = self.digest(
                dict(
                    sources={path: dict(blob=source_blob, lines=len(raw.splitlines()))},
                    python="3.13.15",
                    coverage="1.0",
                    project=self.digest("project"),
                    lock=self.digest("lock"),
                )
            )
            surfaces[key] = self.digest(
                {path: dict(lines=[1, 2, 3, 4], arcs=[[2, 3], [2, 4]], excluded=excluded)}
            )
        self.spec: dict[str, Any] = {
            "coverage_surfaces": surfaces,
            "epoch": 1,
            "repository_id": self.r.REPOSITORY_ID,
            "policy": self.s.POLICY_HASH,
            "archive": "d" * 64,
            "deployment": self.deployment("5" * 40, "6" * 40, "d" * 64),
            "git": self.hash(git.read_bytes()),
            "ssh": self.hash(self.ssh.read_bytes()),
            "apps": {"verifier": 10, "executor": 11},
            "activated_after": "2030-01-01T00:00:00Z",
            "first_pr": 80,
            "people": dict(zip(self.t.PEOPLE, range(100, 100 + len(self.t.PEOPLE)), strict=True)),
            "keys": {role: self.key(i) for i, role in enumerate(self.t.SIGNERS, 1)},
        }
        self.spec["people"]["administration"] = self.r.OWNER
        self.trust = self.enroll()
        self.base = "a" * 40
        self.head = "b" * 40
        self.tree = "c" * 40
        preview = "d" * 40
        self.challenge = {
            "nonce": "1" * 64,
            "issued": self.stamp(self.now - timedelta(seconds=30)),
            "epoch": 1,
            "mode": "canary",
            "number": 81,
            "head": self.head,
            "base": self.base,
        }
        self.observation: dict[str, Any] = {
            "repository": self.r.REPOSITORY,
            "repository_id": self.r.REPOSITORY_ID,
            "head_repository_id": self.r.REPOSITORY_ID,
            "base_ref": self.r.MAIN,
            "number": 81,
            "head": self.head,
            "base": self.base,
            "head_tree": self.tree,
            "base_tree": "e" * 40,
            "integration_tree": self.tree,
            "parents": [self.base, self.head],
            "merge_commit": preview,
            "reviewer": self.spec["people"]["github_reviewer"],
            "reviewed": self.head,
            "review_id": 910,
            "review_state": "APPROVED",
            "review_dismissed": False,
            "last_push_approved": True,
            "author": self.spec["people"]["developer"],
            "pusher": self.spec["people"]["developer"],
            "opened": "2030-01-02T00:00:00Z",
            "state": "open",
            "draft": False,
            "blockers": [],
            "unresolved": [],
            "main_protected": True,
            "mergeable": True,
            "permissions": {
                "developer": {"admin": False, "bypass": False, "rules": False, "merge": False},
                "verifier": {
                    "metadata": "read",
                    "contents": "read",
                    "checks": "write",
                    "pull_requests": "read",
                    "actions": "read",
                },
                "executor": {"metadata": "read", "contents": "write", "pull_requests": "read"},
                "repository_ids": [self.r.REPOSITORY_ID],
                "short_lived": True,
                "isolated": True,
            },
            "hosted": self.run("pull_request", self.head, preview),
        }
        self.git = Store(git, dict(self.observation))
        self.scope = {
            k: self.observation[k]
            for k in ["base", "head", "base_tree", "head_tree", "integration_tree", "parents"]
        }
        added = "tests/unit/test_a.py"
        self.scope.update(
            lane="additive-regression",
            policy=self.s.POLICY_HASH,
            changes=[
                dict(
                    path=added,
                    mode="100644",
                    commit=self.head,
                    tree=self.tree,
                    commit_sha256=self.digest(self.head),
                    before=None,
                    after=self.digest(added)[:40],
                    sha256=self.digest(added),
                )
            ],
        )
        tests = [f"tests/{family}/test_a.py" for family in self.s.POLICY["families"]]
        witnesses = {
            "tests/unit/test_metrics_isolation.py": [
                "test_raw_summary_api_accepts_no_live_state_or_configuration",
                "test_metrics_module_imports_no_live_simulation_control_layer",
            ],
            "tests/negative/test_simulation_execution_boundary.py": [
                "test_simulation_modules_import_no_network_socket_or_subprocess_clients",
                "test_simulation_modules_do_not_dynamically_execute_configuration",
                "test_execution_package_exposes_only_simulated_broker_classes",
            ],
            "tests/unit/test_result_constructor_compatibility.py": [
                "test_readers_keep_the_original_summary_positions",
                "test_added_projections_require_their_names",
            ],
            "tests/unit/test_run_limitations.py": [
                "test_legacy_configuration_and_manifest_keep_exact_wire",
            ],
        }
        tests.extend(
            [
                "tests/reproducibility/test_diagnostic_replay.py",
                "tests/reproducibility/test_verified_regeneration.py",
                *witnesses,
            ]
        )
        packages = dict.fromkeys(self.s.POLICY["required_packages"], "1.0")
        packages.update(
            {"pip": "26.0", "pip-audit": "2.10.1", "bandit": "1.9.4", "detect-secrets": "1.5.0"}
        )
        self.history = self.store([dict(pr=n) for n in range(1, 46)])
        history = (self.vault / self.history).read_bytes()
        hook_config = (REPO_ROOT / ".pre-commit-config.yaml").read_bytes().replace(b"\r\n", b"\n")
        self.hook_config = self.hash(hook_config)

        def blob(raw: bytes) -> str:
            return hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()

        paths = [
            *tests,
            "tests/__init__.py",
            "tools/integration/validation.py",
            "docs/application_demo/regenerate.py",
            "tools/owner_queue.py",
            "pyproject.toml",
            "README.md",
            "docs/governance/integration/VALIDATION.md",
        ]
        manifest = {p: ["100644", self.digest(p)[:40]] for p in paths}
        manifest["src/pacd_sim/guard.py"] = ["100644", self.source_descriptor()["blob"]]
        manifest["status/owner_history.json"] = ["100644", blob(history)]
        manifest[".pre-commit-config.yaml"] = ["100644", blob(hook_config)]
        self.scope["inventory"] = dict(
            criteria=dict(
                version=3,
                accepted=46,
                criteria=self.digest("synthetic criteria"),
                state=self.digest("approvals"),
                source=self.digest("source"),
                approval=self.digest("owner decision"),
            ),
            tests={
                p: dict(blob=self.digest(p)[:40], functions=witnesses.get(p, ["test_a"]))
                for p in tests
            },
            sources={"src/pacd_sim/guard.py": self.source_descriptor()},
            lock=self.digest("lock"),
            project=self.digest("project"),
            python="3.13.15",
            inputs=self.store(manifest),
            line_counts={p: 4 if p.startswith("src/") else 8 for p in manifest},
            packages=packages,
        )
        patch.setattr(self.v, "inspect_change", self.inspect)
        self.register: dict[str, tuple[str, bytes]] = {}
        patch.setattr(self.a, "verify", self.approved)
        self.observation["custody"] = dict(
            auto_merge=[],
            merge_queue=[],
            in_flight=[],
            exclusive_executor=True,
            executor=11,
            delete_branch_on_merge=False,
            administrators=sorted([self.r.OWNER, self.spec["people"]["recovery"]]),
            maintainers=[],
        )
        self.collect_base()
        self.binding = self.subject()
        self.store(self.scope)
        self.store(self.observation)

    def collect_base(self) -> None:
        added = {item["path"] for item in self.scope["changes"]}
        nodes = sorted(
            p + "::" + name + suffix
            for p, module in self.scope["inventory"]["tests"].items()
            if p not in added
            for name in module["functions"]
            for suffix in (["[a]", "[b]"] if p.startswith("tests/unit/") else [""])
        )
        self.observation["base_collection"] = self.store(
            dict(
                base=self.base,
                tree=self.observation["base_tree"],
                invocation=dict(
                    argv=self.s.POLICY["validation_commands"]["test-collection"].split()
                ),
                exit=0,
                transcript=dict(
                    stdout="\n".join(nodes) + f"\n{len(nodes)} tests collected in 1.00s\n",
                    stderr="",
                ),
                result=nodes,
            )
        )

    def next_change(self) -> None:
        # The previous canary file is now a protected test on main.
        path = "docs/examples/trace.md"
        self.scope["lane"] = "diagnostic-guide"
        self.scope["changes"][0].update(
            commit=self.head,
            tree=self.tree,
            commit_sha256=self.digest(self.head),
            path=path,
            after=self.digest(path)[:40],
            sha256=self.digest(path),
        )
        inventory = self.scope["inventory"]
        manifest = self.t.wire((self.vault / inventory["inputs"]).read_bytes())
        manifest[path] = ["100644", self.digest(path)[:40]]
        inventory["inputs"] = self.store(manifest)
        inventory["line_counts"][path] = 1
        self.collect_base()

    @cached_property
    def bodies(self) -> dict[str, dict[str, Any]]:
        return self.for_binding(self.binding)

    @cached_property
    def receipts(self) -> dict[str, bytes]:
        return self.issue()

    def session(self, run: dict[str, Any]) -> str:
        return str(self.digest({k: v for k, v in run.items() if k != "finished"}))

    def store(self, obj: object) -> str:
        return self.save(self.canonical(obj).decode("ascii"))

    def source_descriptor(self) -> dict[str, Any]:
        raw = self.source_text.encode()
        blob = hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()
        return dict(blob=blob, lines=len(self.source_text.splitlines()))

    def scan(
        self, subject: dict[str, Any], run: dict[str, Any], invocation: dict[str, Any]
    ) -> tuple[dict[str, Any], str]:
        path = "README.md"
        kind = "Hex High Entropy String"
        native = dict(
            version="1.5.0",
            generated_at=run["started"],
            **detector_settings(),
            results={
                path: [
                    dict(
                        filename=path,
                        type=kind,
                        line_number=3,
                        is_verified=False,
                        hashed_secret="1" * 40,
                    )
                ]
            },
        )
        baseline = self.store(
            dict(
                session=self.session(run),
                base=subject["base"],
                tree=subject["base_tree"],
                invocation=invocation,
                exit=0,
                transcript=dict(stdout=json.dumps(native), stderr=""),
            )
        )
        key = self.digest([path, kind, "1" * 40])
        result = dict(
            head=subject["head"],
            inputs=subject["inventory"]["inputs"],
            baseline=baseline,
            dispositions={
                key: dict(
                    origin="known",
                    line=3,
                    disposition="false-positive",
                    investigation="Public revision identifier in readme",
                )
            },
        )
        native["generated_at"] = run["finished"]
        return result, json.dumps(native)

    @staticmethod
    def completed(name: str, count: int) -> str:
        progress = "." * count + "  [100%]\n"
        if name == "branch-coverage":
            progress += (
                "============ tests coverage ============\n"
                "_____ coverage: platform win32, python 3.13.15-final-0 _____\n\n"
                "Coverage JSON written to file ../../var/coverage.json\n"
            )
        return progress + f"{count} passed in 1.00s\n"

    @staticmethod
    def totals(n: int) -> dict[str, int]:
        return dict(
            collected=n, passed=n, failed=0, skipped=0, errors=0, xfailed=0, xpassed=0, deselected=0
        )

    def protected_results(
        self, subject: dict[str, Any], nodes: list[str], results: dict[str, Any]
    ) -> dict[str, Any]:
        inventory = subject["inventory"]
        sources = self.digest(inventory["sources"])
        added = {item["path"] for item in self.scope["changes"]}
        legacy = [n for n in nodes if n.partition("::")[0] not in added]

        def module(name: str) -> list[str]:
            return [n for n in nodes if f"/test_{name}.py::" in n]

        return {
            "isolation": dict(
                sources=sources,
                network=False,
                external_effects=[],
                witnesses=module("metrics_isolation"),
            ),
            "external-boundaries": dict(
                sources=sources,
                dependencies=self.digest(inventory["packages"]),
                reachable_external_calls=[],
                brokers=["SimulatedExecutionBroker"],
                witnesses=module("simulation_execution_boundary"),
            ),
            "legacy-compatibility": dict(
                base=self.base,
                tree=self.tree,
                passed=legacy,
                totals=self.totals(len(legacy)),
                constructors=module("result_constructor_compatibility"),
                manifests=module("run_limitations"),
            ),
            "original-criteria": dict(inventory["criteria"]),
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
                scope=subject["scope"],
                observation=subject["observation"],
                sources=results["static-analysis"]["sources"],
                baselines={
                    name: results[name]["baseline"] for name in ("secret-scan", "all-files-scan")
                },
                mismatches=[],
            ),
            "public-release-history": dict(
                base=self.base,
                head=self.head,
                cumulative_tree=self.tree,
                versions=[self.digest(change) for change in self.scope["changes"]],
                unsafe_identities=[],
                unsafe_messages=[],
                unsafe_contents=[],
            ),
            "hosted-jobs": self.observation["hosted"],
            "integration-tree": dict(
                base=self.base,
                head=self.head,
                parents=[self.base, self.head],
                base_tree=self.observation["base_tree"],
                head_tree=self.tree,
                tested=self.observation["merge_commit"],
                integration_tree=self.tree,
            ),
        }

    def evidence(self, subject: dict[str, Any], role: str) -> dict[str, Any]:
        inventory = subject["inventory"]
        policy = self.s.POLICY
        run = dict(
            role=role,
            started=subject["challenge"]["issued"],
            finished=self.stamp(self.now - timedelta(seconds=5)),
            subject=self.digest(subject),
            checkout=self.digest([role, subject, "checkout"]),
            environment=self.digest([role, subject, "environment"]),
            interpreter=self.digest("python"),
            cache=self.digest("cache-" + role),
            packages=inventory["packages"].copy(),
        )
        path = "src/pacd_sim/guard.py"
        counts = dict(
            covered_lines=3,
            missing_lines=1,
            covered_branches=1,
            missing_branches=1,
            num_statements=4,
            num_branches=2,
            num_partial_branches=1,
            excluded_lines=0,
        )
        native = dict(
            meta=dict(branch_coverage=True, version="1.0", timestamp=run["finished"], fixture=role),
            files={
                path: dict(
                    executed_lines=[1, 2, 3],
                    missing_lines=[4],
                    excluded_lines=[],
                    executed_branches=[[2, 3]],
                    missing_branches=[[2, 4]],
                    summary=counts,
                )
            },
            totals=counts,
        )
        report = self.store(native)
        coverage = dict(
            branch=True,
            source_files=1,
            utc_offset_minutes=0,
            missing_files=[],
            report=report,
            dispositions={
                path + ":4": dict(
                    safety_critical=False,
                    risk="Only fallback diagnostic detail is absent",
                    disposition="risk-assessed",
                    challenge=None,
                ),
                path + ":2->4": dict(
                    safety_critical=True,
                    risk="Check refusal through the public interface",
                    disposition="focused-challenge",
                    challenge="tests/negative/test_a.py::test_a",
                ),
            },
        )
        nodes = sorted(
            p + "::" + function + suffix
            for p, module in inventory["tests"].items()
            for function in module["functions"]
            for suffix in (["[a]", "[b]"] if p.startswith("tests/unit/") else [""])
        )
        clean = dict(
            head=subject["head"],
            tree=subject["integration_tree"],
            status=[],
            inputs=inventory["inputs"],
            lock=inventory["lock"],
            project=inventory["project"],
        )
        store = dict(runs=2, receipts=3, invocations=4, contents=self.digest("private output"))
        check = dict(inputs=inventory["inputs"], exclusions=[])
        formatted = 19 if subject["lane"] == "diagnostic-guide" else 18
        results: dict[str, Any] = {
            "format": dict(**check, files=formatted),
            "typing": dict(**check, files=15),
            "lint": dict(**check, files=17),
            "governance-controls": dict(
                **check, history=self.history, views=7, revisions=45, governed=339, reserved=122
            ),
            "hooks": dict(
                **check,
                config=self.hook_config,
                hooks=[
                    dict(id="ruff-format-check", argv=["ruff", "format", "--check", "."], exit=0),
                    dict(id="ruff-check", argv=["ruff", "check", "."], exit=0),
                    dict(id="mypy", argv=["mypy", "src", "tests"], exit=0),
                ],
            ),
            "clean-checkout": clean,
            "clean-recheck": clean,
            "locked-dependencies": dict(
                lock=inventory["lock"], project=inventory["project"], prereleases=[]
            ),
            "frozen-reconstruction": dict(
                fresh=True,
                uv=policy["uv_version"],
                lock=inventory["lock"],
                python=inventory["python"],
                interpreter=run["interpreter"],
                environment=run["environment"],
                packages=run["packages"],
                cache=run["cache"],
            ),
            "test-collection": nodes,
            "reportability-denial": dict(
                status="DENIED",
                reportable=False,
                reason="Author approval record is absent or not a regular file",
                before=store,
                after=store,
            ),
        }
        gates = {}
        entries = []
        for name in policy["mandatory_gates"]:
            if name in policy["protected_operations"]:
                invocation = dict(operation=name, archive=self.trust.archive_sha256)
            else:
                argv = policy["validation_commands"][name].split()
                invocation = dict(argv=argv)
                if "pytest" in argv and name != "test-collection":
                    selection = argv[-1]
                    selected = [n for n in nodes if n.startswith(selection)]
                    results[name] = dict(
                        selection=selection,
                        collected=selected,
                        passed=selected,
                        totals=self.totals(len(selected)),
                        report=report if name == "branch-coverage" else None,
                    )
            out = f"Synthetic {role} observation for {name}"
            err = ""
            if name in ("clean-checkout", "clean-recheck"):
                out = ""
            elif name == "format":
                out = f"{formatted} files already formatted\n"
            elif name == "typing":
                out = "Success: no issues found in 15 source files\n"
            elif name == "lint":
                out = "All checks passed!\n"
            elif name == "governance-controls":
                out = (
                    "7 synchronized views, 45 historical revisions, "
                    "339 governed requirements plus 122 reserved rows\n"
                )
            elif name == "hooks":
                out = "".join(
                    label.ljust(73, ".") + "Passed\n"
                    for label in ("ruff format check", "ruff lint", "mypy")
                )
            elif name in policy["protected_operations"]:
                if name not in results:
                    results.update(self.protected_results(subject, nodes, results))
                out = self.canonical(
                    dict(
                        invocation=invocation,
                        session=self.session(run),
                        principal=self.spec["people"][role],
                        observed_at=run["finished"],
                        result=results[name],
                    )
                ).decode()
            elif name == "doctor":
                results[name] = doctor(subject)
                out = json.dumps(results[name])
            elif name == "static-analysis":
                loc = len(self.source_text.splitlines())
                results[name] = dict(
                    head=subject["head"],
                    project=inventory["project"],
                    sources=self.store({path: self.source_text}),
                    lines=loc,
                    findings=[],
                    dispositions={},
                )
                out, err = bandit_output(run["finished"], loc)
            elif name in ("secret-scan", "all-files-scan"):
                results[name], out = self.scan(subject, run, invocation)
            elif name == "vulnerability-audit":
                project = "pacd-simulation"
                deps = [
                    dict(name=k, version=v, vulns=[])
                    for k, v in run["packages"].items()
                    if k != project
                ]
                results[name] = dict(
                    head=subject["head"],
                    lock=inventory["lock"],
                    checked_at=run["finished"],
                    distribution_count=len(deps),
                    editable=project,
                    advisories=[],
                    disposition="no-known-vulnerabilities",
                )
                out = json.dumps(
                    dict(
                        dependencies=[
                            *deps,
                            dict(name=project, skip_reason="distribution marked as editable"),
                        ],
                        fixes=[],
                    )
                )
                err = "No known vulnerabilities found\n"
            elif name == "reportability-denial":
                out = ""
                err = self.canonical(
                    dict(
                        status="DENIED",
                        reportable=False,
                        reason="Author approval record is absent or not a regular file",
                        evidence_label="NON_REPORTABLE_DIAGNOSTIC",
                        valid=False,
                        semantic_content_valid=False,
                        execution_identity_assured=False,
                        historical_control_file_inode_continuity_assured=False,
                        identity_assurance_scope="LOCAL_COOPERATIVE_CONTENT_PATH_AND_RUN_BINDING",
                    )
                ).decode()
            elif name == "locked-dependencies":
                out = ""
                err = f"Resolved {len(run['packages'])} packages in 2ms\n"
            elif name == "frozen-reconstruction":
                out = ""
                err = (
                    "Creating virtual environment at: .venv\n"
                    f"Installed {len(run['packages'])} packages in 12ms\n"
                )
                for package, version in sorted(run["packages"].items()):
                    source = " (from file:///checkout)" if package == "pacd-simulation" else ""
                    err += f" + {package}=={version}{source}\n"
            elif name == "test-collection":
                out = "\n".join(nodes) + f"\n{len(nodes)} tests collected in 1.00s\n"
            elif "pytest" in invocation.get("argv", []):
                out = self.completed(name, len(results[name]["passed"]))
            row = dict(
                name=name,
                session=self.session(run),
                invocation=invocation,
                exit=3 if name == "reportability-denial" else 0,
                transcript=dict(stdout=out, stderr=err),
                result=results[name],
            )
            gates[name] = dict(status="pass", artifact=self.digest(row), skips=0, exceptions=[])
            entries.append(row)
        return {
            "class": "NON_REPORTABLE_DIAGNOSTIC",
            "cpu_only": True,
            "isolated": True,
            "gates": gates,
            "gate_log": self.store(dict(entries=entries)),
            "run": run,
            "coverage": coverage,
            "regression": self.totals(len(nodes)),
        }

    def deployment(self, revision: str, tree: str, archive: str) -> dict[str, str]:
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
        members = {f"integration/{module}.py": self.digest(module) for module in modules}
        members["integration/policy-v1.json"] = self.s.POLICY_HASH
        members["__main__.py"] = self.digest("entrypoint")
        manifest = self.store(
            dict(
                format="pacd-integration-source-v1",
                repository=self.r.REPOSITORY,
                revision=revision,
                files=members,
            )
        )
        identity = self.store(
            dict(
                mode="offline",
                repository=self.r.REPOSITORY,
                revision=revision,
                manifest_sha256=manifest,
                archive_sha256=archive,
                policy_version=self.s.POLICY["version"],
                policy_sha256=self.s.POLICY_HASH,
                evidence_class=self.s.POLICY["evidence_class"],
            )
        )
        return dict(revision=revision, tree=tree, manifest=manifest, identity=identity)

    def attachments(self, subject: dict[str, Any], bodies: dict[str, dict[str, Any]]) -> None:
        for role in ("behavior", "compatibility", "classification"):
            details = bodies[role]
            header = dict(
                version=1,
                role=role,
                principal=self.spec["people"][role],
                subject=self.digest(subject),
                policy=self.s.POLICY_HASH,
            )
            if role == "classification":
                details["contract"] = self.store(
                    dict(
                        **header,
                        kind="reviewed-change",
                        scope=subject["scope"],
                        lane=subject["lane"],
                        versions=subject["versions"],
                        history_complete=True,
                        reserved_effects=details["effects"],
                    )
                )
            details["artifact"] = self.store(
                dict(
                    **header,
                    kind="independent-review",
                    disposition="pass",
                    unresolved=[],
                    skipped=[],
                    details=self.digest({k: v for k, v in details.items() if k != "artifact"}),
                )
            )

    def for_binding(self, subject: dict[str, Any]) -> dict[str, dict[str, Any]]:
        validation = self.evidence(subject, "validation")
        bodies: dict[str, dict[str, Any]] = {
            role: dict(
                isolated=True,
                positive=True,
                negative=True,
                compatibility=True,
                skipped=0,
                rerun=self.evidence(subject, role),
                reviewed_coverage=self.digest(validation["coverage"]),
                builder_claims_only=True,
                unexecuted=[],
                challenges={
                    k: dict(
                        counterexample=f"Independent {role} negative {k}",
                        consequence=f"Rejected synthetic {k} case",
                    )
                    for k in self.s.POLICY["review_challenges"]
                },
            )
            for role in ("behavior", "compatibility")
        }
        bodies["classification"] = dict(
            effects=dict.fromkeys(self.s.POLICY["reserved_effects"], False),
            versions=1,
            lane=subject["lane"],
            full_history=True,
        )
        bodies["validation"] = validation
        self.attachments(subject, bodies)
        return bodies

    @staticmethod
    def hash(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def key(index: int) -> str:
        # Nonprivileged test encodings. The full OpenSSH tests use separate signed vectors.
        raw = b"\0\0\0\x0bssh-ed25519\0\0\0 " + bytes([index]) * 32
        return "ssh-ed25519 " + base64.b64encode(raw).decode()

    def save(self, value: str) -> str:
        sha = self.hash(value.encode())
        p = self.vault / sha
        if not p.exists():
            p.write_bytes(value.encode())
        assert p.read_text() == value
        return sha

    def enroll(self) -> Any:
        raw = self.canonical(self.spec)
        return self.t.Trust(raw, self.hash(raw), self.spec["archive"], self.ssh, self.vault)

    def inspect(self, git: Store, base: str, head: str, *, pin: str) -> dict[str, Any]:
        assert (
            git is self.git
            and pin == self.s.POLICY_HASH
            and base == self.base
            and head == self.head
        )
        return self.scope

    def run(self, event: str, head: str, tested: str) -> dict[str, Any]:
        run_id = 20 if event == "pull_request" else 30
        return dict(
            app=self.r.ACTIONS,
            repository_id=self.r.REPOSITORY_ID,
            workflow=self.s.POLICY["workflow"],
            workflow_sha256=self.s.POLICY["workflow_sha256"],
            event=event,
            run=run_id,
            attempt=1,
            head=head,
            base=self.base,
            tree=self.tree,
            tested=tested,
            status="completed",
            conclusion="success",
            jobs=[
                dict(
                    id=i,
                    name=c,
                    app=self.r.ACTIONS,
                    run=run_id,
                    attempt=1,
                    head=head,
                    status="completed",
                    conclusion="success",
                    skips=0,
                )
                for i, c in enumerate(self.r.HOSTED, run_id + 1)
            ],
        )

    def approved(self, key: str, message: bytes, signature: str, *, executable: Path) -> None:
        if executable != self.ssh or self.register.get(signature) != (key, message):
            raise ValueError("unapproved test receipt")

    def subject(self) -> Any:
        return self.v.subject(self.trust, self.git, self.observation, self.challenge)

    def sign(
        self, role: str, subject: dict[str, Any], body: dict[str, Any], **kwargs: Any
    ) -> bytes:
        msg = {
            "issuer": self.spec["people"][role],
            "role": role,
            "subject": subject,
            "issued": self.stamp(self.now - timedelta(seconds=5)),
            "expires": self.stamp(self.now + timedelta(seconds=90)),
            "disposition": "pass",
            "unresolved": [],
            "enrollment": self.trust.pin,
            "details": body,
            **kwargs,
        }
        number = str(len(self.register))
        self.register[number] = (self.spec["keys"][role], self.canonical(msg))
        wire: bytes = self.canonical({"payload": msg, "signature": number})
        return wire

    def issue(self) -> dict[str, bytes]:
        return {r: self.sign(r, self.binding, body) for r, body in self.bodies.items()}

    def verify(self) -> str:
        result: str = self.v.verify_packet(self.trust, self.binding, self.receipts, self.now)
        return result
