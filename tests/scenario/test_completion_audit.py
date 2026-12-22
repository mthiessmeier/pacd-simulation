"""Owner-approved raw-generation and verified-attempt status must not collapse."""

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.manifest import write_manifest

from .test_approval_burden import Command
from .test_failed_prefix import _interrupt, _prefix_plan
from .test_registered_metrics import entry, register


def _check(audit: dict[str, Any], raw: str, state: str, receipt: str) -> None:
    assert audit["format"] == "pacd-completion-audit-v1"
    assert audit["raw_event_chain"]["status"] == raw
    result = audit["verified_attempt"]
    assert result["status"] == state and result["receipt_status"] == receipt
    assert result["completed_measurements_eligible"] is (state == "COMPLETED")
    if state != "COMPLETED":
        assert result["verified_receipt_sha256"] is None
    assert audit["audit_sha256"] == canonical_sha256(
        {k: v for k, v in audit.items() if k != "audit_sha256"}
    )


@pytest.mark.reproducibility
def test_receipt_and_peer_checks_are_separate_from_raw_end(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    path = ws.root / "admitted.json"
    rows = [entry("selected", 1), entry("unobserved", 2)]
    pin = register(path, rows)
    key = str(rows[0]["invocation_id"])
    flag = "--completion-audit"
    args = ["metrics", "--register", str(path)]
    command(*args, flag, code=2)
    args += ["--register-sha256", pin]
    run = command("diagnostic", "--seed", "424242", "--invocation-id", key)
    root = Path(run["run_dir"])
    receipt = ws.root / "var/receipts" / (key + ".json")
    old = command("metrics", str(root))
    assert "completion_audit" not in old
    success = command("metrics", str(root), flag)
    assert old == {k: v for k, v in success.items() if k != "completion_audit"}
    audit = success["completion_audit"]
    _check(audit, "EVENT_CHAIN_COMPLETED", "COMPLETED", "VERIFIED")
    assert (
        audit["verified_attempt"]["verified_receipt_sha256"]
        == hashlib.sha256(receipt.read_bytes()).hexdigest()
    )
    selected, other = command(*args, flag)["attempts"]
    assert selected["completion_audit"] == audit
    _check(other["completion_audit"], "UNESTABLISHED", "INCOMPLETE", "UNESTABLISHED")
    assert selected["metrics"] == old["metrics"]
    orig = receipt.read_bytes()
    backup = receipt.with_suffix(".original")
    receipt.rename(backup)

    def refusal(raw: str, expected: str) -> None:
        result = command("metrics", str(root), flag, code=1)
        assert result["status"] == "INVALID" and "metrics" not in result
        _check(result["completion_audit"], raw, "INVALID", expected)
        assert result["completion_audit"]["verified_attempt"]["recorded_status"] == "COMPLETED"
        report = command(*args, flag)
        first = report["attempts"][0]
        assert report["observed_counts"] is None and first["metrics"] is None
        _check(first["completion_audit"], raw, "INVALID", expected)
        assert report == command(*args, flag)

    refusal("EVENT_CHAIN_COMPLETED", "ABSENT")
    receipt.write_bytes(b"{}")
    refusal("EVENT_CHAIN_COMPLETED", "PRESENT_UNVERIFIED")
    receipt.write_bytes(orig)
    assert command("metrics", str(root), flag) == success
    summary = root / "derived/episode_summary.csv"
    before = summary.read_bytes()
    summary.write_bytes(before + b"extra")
    refusal("EVENT_CHAIN_COMPLETED", "PRESENT_UNVERIFIED")
    summary.write_bytes(before)
    peer = root / "raw/events.jsonl"
    peer.write_bytes(peer.read_bytes() + b"{}\n")
    refusal("UNESTABLISHED", "PRESENT_UNVERIFIED")


@pytest.mark.negative
def test_late_failure_cannot_be_promoted_by_a_complete_chain(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _prefix_plan(ws)

    def stop(
        run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
    ) -> Path:
        write_manifest(run_dir, manifest, workspace_root=workspace_root)
        raise RuntimeError("late failure")

    with patch.object(harness, "write_manifest", stop):
        command("diagnostic", *args, "--invocation-id", plan.attempts[0].invocation_id, code=1)
    flag = "--completion-audit"
    report = command("metrics", *args, flag, "--terminal-evidence")
    slot = report["attempts"][0]
    assert slot["metrics"] is slot["metrics_sha256"] is None
    _check(slot["completion_audit"], "EVENT_CHAIN_COMPLETED", "FAILED", "ABSENT")
    assert slot["completion_audit"]["raw_event_chain"]["basis"] == "verified_failure_audit"
    assert (
        slot["completion_audit"]["raw_event_chain"]["progress"]
        == slot["terminal_evidence"]["raw_chain"]
    )
    root = ws.output_root / slot["run_id"]
    result = command("metrics", str(root), flag, code=1)
    assert "metrics" not in result
    _check(result["completion_audit"], "EVENT_CHAIN_COMPLETED", "FAILED", "ABSENT")
    assert result["completion_audit"]["raw_event_chain"]["basis"] == "paired_files_only"
    # A stray receipt cannot erase the retained failure or grant authority.
    stray = ws.root / "var/receipts" / (plan.attempts[0].invocation_id + ".json")
    stray.parent.mkdir(exist_ok=True)
    with stray.open("xb") as stream:
        stream.write(b"{}")
    conflict = command("metrics", str(root), flag, code=1)
    registered = command("metrics", *args, flag)
    assert "metrics" not in conflict and registered["observed_counts"] is None
    for view in (conflict["completion_audit"], registered["attempts"][0]["completion_audit"]):
        _check(view, "EVENT_CHAIN_COMPLETED", "INVALID", "PRESENT_UNVERIFIED")
        assert view["verified_attempt"]["recorded_status"] == "FAILED"
    assert registered["attempts"][0]["metrics"] is None


@pytest.mark.negative
def test_prefix_and_never_started_are_distinct(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    _, args, _ = _interrupt(isolated_workspace, command)
    report = command("metrics", *args, "--completion-audit")
    failed, absent = report["attempts"]
    _check(failed["completion_audit"], "INCOMPLETE", "FAILED", "ABSENT")
    _check(absent["completion_audit"], "UNESTABLISHED", "INCOMPLETE", "UNESTABLISHED")
    assert failed["completion_audit"]["raw_event_chain"]["progress"]["examined_rows"] > 0
    assert report["observed_counts"] is None
