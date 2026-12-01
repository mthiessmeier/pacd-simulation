"""A Git query can fail closed while preserving a bounded reason for a diagnostic."""

import errno
import json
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
    with pytest.raises(harness.ProducerGitRecheckFailed, match=r"stage=recheck, query=rev-parse"):
        captured.recheck(repo)


@pytest.mark.negative
@pytest.mark.parametrize(
    "failed_recheck", [1, 2, 3], ids=["worker-start", "worker-end", "parent-final"]
)
def test_owned_git_refusal_agrees_with_registered_failure(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    failed_recheck: int,
) -> None:
    ws = isolated_workspace
    invocation = "c" * 32
    original = harness._ProducerRevision.recheck
    observed = 0

    def with_missing_git(producer: harness._ProducerRevision, repository: Path) -> None:
        nonlocal observed
        observed += 1
        if observed == failed_recheck:
            with monkeypatch.context() as failure:
                failure.setattr(shutil, "which", lambda _: None)
                original(producer, repository)
        else:
            original(producer, repository)

    monkeypatch.setattr(harness._ProducerRevision, "recheck", with_missing_git)
    failed = command("diagnostic", "--invocation-id", invocation, code=1)
    assert failed["status"] == "FAILED"
    assert "stage=recheck, query=rev-parse, failure=executable_unavailable" in failed["reason"]
    assert not failed["execution_identity_assured"] and not failed["reportable"]
    (run,) = ws.output_root.iterdir()
    assert json.loads((run / "status.json").read_bytes())["completion_status"] == "FAILED"
    assert not (ws.root / "var/receipts" / (invocation + ".json")).exists()
    register = ws.root / "git-refusal-register.json"
    register.write_text(
        json.dumps(
            {
                "format": "pacd-attempt-register-v1",
                "attempts": [{"attempt_id": "owned", "invocation_id": invocation, "seed": 424242}],
            }
        ),
        encoding="utf8",
    )
    (row,) = command("metrics", "--register", str(register))["attempts"]
    assert row["status"] == "FAILED" and row["metrics"] is None


def test_worker_channel_preserves_git_recheck_failure() -> None:
    with pytest.raises(harness.ProducerGitRecheckFailed):
        harness._raise_worker_error("ProducerGitRecheckFailed", "bounded diagnostic")
