"""A verified status must still refer to the observed evidence at measurement release."""

from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.metrics import registered
from pacd_sim.reproducibility import verify
from pacd_sim.reproducibility.receipts import ReceiptVerification, verify_execution_receipt

from .test_approval_burden import Command
from .test_registered_metrics import entry, register


@pytest.mark.negative
@pytest.mark.parametrize("change", ["receipt", "missing", "ownership"])
def test_local_anchor_changed_after_validation(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    ws = isolated_workspace
    run = command("diagnostic", "--seed", "424242")
    key = run["invocation_id"]
    checked = verify_execution_receipt
    receipt = ws.root / "var/receipts" / (key + ".json")

    def moved(**kw: Any) -> ReceiptVerification:
        result = checked(**kw)
        assert result.identity_assured
        if change == "missing":
            receipt.rename(receipt.with_suffix(".saved"))
        elif change == "receipt":
            receipt.write_bytes(b"{}")
        else:
            (ws.root / "var/invocations" / key / "ownership.json").write_bytes(b"{}")
        return result

    monkeypatch.setattr(verify, "verify_execution_receipt", moved)
    result = command("metrics", run["run_dir"], code=1)
    assert result["status"] == "INVALID" and not result["execution_identity_assured"]
    assert not {"metrics", "metrics_sha256"} & result.keys()


@pytest.mark.negative
@pytest.mark.parametrize("change", ["receipt", "ownership", "raw", "summary", "extra", "staging"])
def test_later_slot_cannot_mask_a_lost_completion(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    ws = isolated_workspace
    path = ws.root / "enrolled.json"
    attempts = [entry("first", 1), entry("last", 2)]
    digest = register(path, attempts)
    key = str(attempts[0]["invocation_id"])
    run = command("diagnostic", "--invocation-id", key, "--seed", "424242")
    root = Path(run["run_dir"])
    names = dict(
        receipt=ws.root / "var/receipts" / (key + ".json"),
        ownership=ws.root / "var/invocations" / key / "ownership.json",
        raw=root / "raw/events.jsonl",
        summary=root / "derived/episode_summary.csv",
        extra=root / "late.txt",
        staging=ws.root / "var/tmp" / (root.name + ".staging"),
    )
    observed = registered._observe
    count = 0

    def moved(*a: Any, **kw: Any) -> registered.Outcome:
        nonlocal count
        count += 1
        row = observed(*a, **kw)
        if count == 2:
            names[change].write_bytes(b"changed")
        return row

    monkeypatch.setattr(registered, "_observe", moved)
    report = command("metrics", "--register", str(path), "--register-sha256", digest)
    assert count == 2
    first, second = report["attempts"]
    assert first["status"] == "INVALID" and first["reason"] == "evidence_changed_during_read"
    assert first["metrics"] is None and first["metrics_sha256"] is None
    assert second["status"] == "INCOMPLETE"
    assert report["status_counts"]["COMPLETED"] == 0 and report["observed_counts"] is None


@pytest.mark.negative
def test_postprocessing_cannot_publish_after_receipt_loss(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pacd_sim import cli
    from pacd_sim.metrics.dispositions import episode_dispositions

    ws = isolated_workspace
    run = command("diagnostic", "--seed", "424242")

    def lose(*args: Any, **kwargs: Any) -> object:
        metrics = episode_dispositions(*args, **kwargs)
        receipt = ws.root / "var/receipts" / (run["invocation_id"] + ".json")
        receipt.rename(receipt.with_suffix(".kept"))
        return metrics

    monkeypatch.setattr(cli, "episode_dispositions", lose)
    result = command("metrics", run["run_dir"], "--terminal-evidence", code=1)
    assert result["status"] == "INVALID" and not result["execution_identity_assured"]
    assert not {"metrics", "metrics_sha256", "terminal_evidence", "policy_trace"} & result.keys()
    assert result["summary_semantic_hash"] is None and result["raw_semantic_hash"] is None
