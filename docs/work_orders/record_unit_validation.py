"""Retain the fixed local pytest unit suite with its actual per-phase outcomes."""

import hashlib
import os
import platform
import sys
from pathlib import Path
from uuid import uuid4

import pytest

import pacd_sim
from pacd_sim.constants import EVIDENCE_LABEL
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.paths import assert_direct_workspace_path, infer_workspace_root
from pacd_sim.reproducibility.receipts import read_stable_bytes
from pacd_sim.reproducibility.reportable import git_commit, git_is_dirty
from pacd_sim.reproducibility.unit_validation import UnitValidationRecord


class Recorder:
    def __init__(self) -> None:
        self.cases: dict[str, dict[str, str | None]] = {}
        self.collection: dict[str, str] = {}

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        for item in session.items:
            if item.nodeid in self.cases:
                raise ValueError("Duplicate unit case identity")
            self.cases[item.nodeid] = dict.fromkeys(("setup", "call", "teardown"))

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.failed or report.skipped:
            self.collection[report.nodeid or "."] = report.outcome

    def pytest_deselected(self, items: list[pytest.Item]) -> None:
        for item in items:
            self.collection[item.nodeid] = "deselected"

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        stages = self.cases[report.nodeid]
        if stages[report.when] is not None:
            raise ValueError("Duplicate unit case phase")
        value: str = report.outcome
        if hasattr(report, "wasxfail"):
            if report.skipped:
                value = "xfailed"
            elif report.passed:
                value = "xpassed"
        stages[report.when] = value


def producer(repo: Path) -> tuple[str, str]:
    if git_is_dirty(repo):
        raise ValueError("Unit evidence requires a clean producer")
    return git_commit(repo), hashlib.sha256(
        read_stable_bytes(repo / "uv.lock", max_bytes=8 * 1024**2)
    ).hexdigest()


def main() -> int:
    repo = Path(__file__).resolve().parents[2]
    if (
        sys.argv[1:]
        or Path.cwd().resolve() != repo
        or Path(pacd_sim.__file__).resolve().parent != repo / "src/pacd_sim"
        or Path(sys.prefix).resolve() != repo / ".venv"
    ):
        raise ValueError(
            "Run this fixed recorder from the producer repository in its frozen project environment"
        )
    workspace = infer_workspace_root(repo)
    commit, lock = producer(repo)
    record_id = uuid4().hex
    directory = assert_direct_workspace_path(workspace / "var/validation" / record_id, workspace)
    directory.mkdir(parents=True, exist_ok=False)
    work = assert_direct_workspace_path(
        workspace / "var/tmp" / ("validation-" + record_id), workspace
    )
    work.mkdir(parents=True, exist_ok=False)
    os.environ.pop("PYTEST_ADDOPTS", None)
    os.environ.pop("PYTEST_PLUGINS", None)
    os.environ.update(
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        TEMP=str(work),
        TMP=str(work),
        MPLCONFIGDIR=str(work / "mpl"),
        HYPOTHESIS_STORAGE_DIRECTORY=str(work / "hypothesis"),
    )
    observer = Recorder()
    code = pytest.main(
        [
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "_hypothesis_pytestplugin",
            "-o",
            "addopts=",
            "--strict-markers",
            "--basetemp",
            str(work / "tests"),
            "tests/unit",
        ],
        plugins=[observer],
    )
    if producer(repo) != (commit, lock):
        raise ValueError("Unit producer changed during validation")
    record = UnitValidationRecord.model_validate(
        {
            "profile": "pytest_tests_unit_v1",
            "evidence_label": EVIDENCE_LABEL,
            "record_id": record_id,
            "code_commit": commit,
            "lockfile_sha256": lock,
            "python_version": platform.python_version(),
            "pytest_version": pytest.__version__,
            "exit_code": int(code),
            "cases": observer.cases,
            "collection_exceptions": observer.collection,
        }
    )
    data = canonical_json_bytes(record)
    path = assert_direct_workspace_path(directory / "unit.json", workspace)
    with path.open("xb") as stream:
        stream.write(data)
    if read_stable_bytes(path, max_bytes=16 * 1024**2) != data:
        raise ValueError("Written unit evidence differs from the observed result")
    print(
        canonical_json_bytes(
            record.assessment() | {"record_sha256": hashlib.sha256(data).hexdigest()}
        ).decode()
    )
    if record.assessment()["status"] in {"FAILED", "INCOMPLETE"}:
        return int(code) or 1
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
