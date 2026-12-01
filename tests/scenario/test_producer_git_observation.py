"""A Git query can fail closed while preserving a bounded reason for a diagnostic."""

import errno
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.harness import run as harness
from pacd_sim.reproducibility import reportable

from .test_approval_burden import Command


@pytest.mark.negative
@pytest.mark.parametrize(
    ("query", "problem", "detail"),
    [
        ("rev-parse", "missing", "failure=executable_unavailable"),
        ("rev-parse", "timeout", "failure=timeout, limit_seconds=10"),
        ("status", "timeout", "failure=timeout, limit_seconds=10"),
        ("status", "os", f"failure=os_error, errno={errno.EACCES}"),
        ("status", "other", "failure=subprocess_error"),
        ("rev-parse", "exit", "failure=nonzero_exit, exit_code=128"),
        ("status", "exit", "failure=nonzero_exit, exit_code=128"),
        ("rev-parse", "invalid", "failure=noncanonical_commit"),
    ],
)
def test_diagnostic_git_refusal_precedes_allocation(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    query: str,
    problem: str,
    detail: str,
) -> None:
    ws = isolated_workspace
    actual_run = subprocess.run
    actual_which = shutil.which
    sensitive = "private-host-path-and-stream"

    def fixed_query(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if len(argv) < 4 or argv[3] != query:
            return actual_run(argv, **kwargs)
        assert kwargs["timeout"] == 10 and kwargs["shell"] is False
        if problem == "timeout":
            raise subprocess.TimeoutExpired(sensitive, 10, output=sensitive, stderr=sensitive)
        if problem == "os":
            raise OSError(errno.EACCES, sensitive)
        if problem == "other":
            raise subprocess.SubprocessError(sensitive)
        return subprocess.CompletedProcess(
            argv, 128 if problem == "exit" else 0, sensitive, sensitive
        )

    if problem == "missing":
        monkeypatch.setattr(
            shutil, "which", lambda name: None if name == "git" else actual_which(name)
        )
    else:
        monkeypatch.setattr(subprocess, "run", fixed_query)
    response = command("diagnostic", "--invocation-id", "a" * 32, code=2)
    assert (
        response["reason"] == "Diagnostic producer Git state could not be established "
        f"(stage=preallocation, query={query}, {detail})"
    )
    assert response["status"] == "INVALID" and not response["reportable"]
    assert not (ws.root / "var/invocations" / ("a" * 32)).exists()
    assert not (ws.root / "var/receipts" / ("a" * 32 + ".json")).exists()
    assert list(ws.output_root.iterdir()) == []


def test_real_git_refusal_keeps_historical_reportable_message(tmp_path: Path) -> None:
    # Force a real missing HEAD even if pytest's temp root is inside a larger checkout.
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    with pytest.raises(reportable.ReportableModeDenied) as denied:
        reportable.git_commit(tmp_path)
    assert type(denied.value) is reportable.ReportableModeDenied
    assert str(denied.value) == "Git state could not be established"
    assert denied.value.git_diagnostic == "query=rev-parse, failure=nonzero_exit, exit_code=128"


def test_recheck_is_distinguished_from_initial_capture(
    isolated_workspace: IsolatedWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = isolated_workspace.repo_root
    captured = harness._ProducerRevision.capture(repo, sensing=False)
    monkeypatch.setattr(shutil, "which", lambda _: None)
    with pytest.raises(harness.ConfigurationError, match=r"stage=recheck, query=rev-parse"):
        captured.recheck(repo)
