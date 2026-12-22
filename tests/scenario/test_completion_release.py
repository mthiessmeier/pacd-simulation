"""A verified status must still refer to the observed evidence at measurement release."""

from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.metrics import registered
from pacd_sim.reproducibility import verify
from pacd_sim.reproducibility.completion import completion_audit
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


@pytest.mark.negative
@pytest.mark.parametrize("change", ["receipt", "register"])
def test_report_render_cannot_publish_after_evidence_change(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    ws = isolated_workspace
    path = ws.root / "register.json"
    slot = entry("first", 1)
    digest = register(path, [slot])
    key = str(slot["invocation_id"])
    command("diagnostic", "--invocation-id", key, "--seed", "424242")
    target = path if change == "register" else ws.root / "var/receipts" / (key + ".json")
    original = completion_audit

    def lose(*args: Any, **kwargs: Any) -> object:
        value = original(*args, **kwargs)
        target.rename(target.with_suffix(".kept"))
        return value

    monkeypatch.setattr(registered, "completion_audit", lose)
    result = command(
        "metrics",
        "--register",
        str(path),
        "--register-sha256",
        digest,
        "--completion-audit",
        code=2,
    )
    assert result["status"] == "INVALID" and "changed" in result["reason"]
    assert not {"attempts", "observed_counts", "report_sha256"} & result.keys()


@pytest.mark.negative
@pytest.mark.parametrize("phase", ["observation", "render"])
def test_retry_cannot_outlive_required_parent(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
) -> None:
    from .test_retry_lineage import _fail, _plan

    ws = isolated_workspace
    plan, args = _plan(ws)
    parent = _fail(ws, plan, 0, RuntimeError("controlled interruption"))
    command("diagnostic", *args, "--invocation-id", plan.attempts[1].invocation_id)
    target = parent / "status.json"
    observed = registered._observe
    audit = completion_audit

    def changed(*a: Any, **kw: Any) -> registered.Outcome:
        out = observed(*a, **kw)
        if a[0] == plan.attempts[-1]:
            target.rename(parent / "status.kept")
        return out

    def changed_late(*a: Any, **kw: Any) -> object:
        out = audit(*a, **kw)
        if kw["status"] == "COMPLETED":
            target.rename(parent / "status.kept")
        return out

    if phase == "observation":
        monkeypatch.setattr(registered, "_observe", changed)
        result = command("metrics", *args, "--completion-audit")
        row = result["attempts"][1]
        assert row["status"] == "INVALID" and row["metrics"] is None
        assert result["completion_fraction"]["numerator"] == 0
    else:
        monkeypatch.setattr(registered, "completion_audit", changed_late)
        result = command("metrics", *args, "--completion-audit", code=2)
        assert result["status"] == "INVALID" and "changed" in result["reason"]
        assert "attempts" not in result


@pytest.mark.negative
@pytest.mark.parametrize("member", ["raw/events.jsonl", "status.json"])
def test_failed_source_must_survive_later_observations(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    member: str,
) -> None:
    from .test_mission_allocation import STATIC, _fail, _plan

    ws = isolated_workspace
    plan, pin = _plan(ws, [("one", STATIC, None), ("later", STATIC, None)])
    first, last = plan.attempts
    root = _fail(ws, command, first.invocation_id, pin)
    args = ["metrics", *pin, "--completion-audit", "--terminal-evidence"]
    normal = command(*args)["attempts"][0]
    assert normal["completion_audit"]["raw_event_chain"]["basis"] == "verified_failure_audit"
    observe = registered._observe

    def lost(*a: Any, **kw: Any) -> registered.Outcome:
        outcome = observe(*a, **kw)
        if a[0] == last:
            (root / member).rename(ws.root / "saved")
        return outcome

    monkeypatch.setattr(registered, "_observe", lost)
    result = command(*args)
    failed = result["attempts"][0]
    assert failed["status"] in {"FAILED", "INVALID"}
    assert failed["completion_audit"]["raw_event_chain"]["basis"] != "verified_failure_audit"
    assert not failed["completion_audit"]["verified_attempt"]["completed_measurements_eligible"]
    assert failed["metrics"] is None and result["observed_counts"] is None


@pytest.mark.negative
def test_refused_retry_still_shows_local_missing_receipt(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    from .test_mission_allocation import STATIC, _fail, _launch, _plan, _withheld

    ws = isolated_workspace
    plan, pin = _plan(ws, [("one", STATIC, None), ("retry", STATIC, "one")])
    parent, child = plan.attempts
    root = _fail(ws, command, parent.invocation_id, pin)
    command(*_launch(ws, STATIC, child.invocation_id, *pin))
    receipt = ws.root / "var/receipts" / (child.invocation_id + ".json")
    with _withheld(ws, receipt), _withheld(ws, root / "raw/events.parquet"):
        row = command("metrics", *pin, "--completion-audit")["attempts"][1]
        assert row["status"] == "INVALID" and row["metrics"] is None
        status = row["completion_audit"]["verified_attempt"]
        assert status["receipt_status"] == "ABSENT"
        assert not status["completed_measurements_eligible"]


@pytest.mark.negative
@pytest.mark.parametrize(
    "case", ["failed_pair", "failed_record", "invalid_receipt", "invalid_pair"]
)
def test_changed_local_observations_during_report_assembly(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    from contextlib import ExitStack

    from pacd_sim.harness import run as harness
    from pacd_sim.metrics.fractions import fraction
    from pacd_sim.reproducibility.manifest import write_manifest

    from .test_mission_allocation import _withheld

    ws = isolated_workspace
    path = ws.root / "pinned.json"
    slot = entry("one", 1)
    pin = register(path, [slot, entry("unissued", 2)])
    key = str(slot["invocation_id"])
    args = ["metrics", "--register", str(path), "--register-sha256", pin, "--completion-audit"]
    launch = ["diagnostic", "--invocation-id", key, "--seed", "424242"]
    with ExitStack() as fixture:
        if case.startswith("failed"):

            def stop(*a: Any, **kw: Any) -> None:
                write_manifest(*a, **kw)
                raise RuntimeError("controlled interruption after writing manifest")

            with monkeypatch.context() as late:
                late.setattr(harness, "write_manifest", stop)
                assert command(*launch, code=1)["status"] == "FAILED"
            (root,) = ws.output_root.glob("*-" + key)
        else:
            root = Path(command(*launch)["run_dir"])
            fixture.enter_context(_withheld(ws, root / "derived/episode_summary.csv"))
        target = root / "raw/events.jsonl"
        if case == "failed_record":
            target = root / "status.json"
        elif case == "invalid_receipt":
            target = ws.root / "var/receipts" / (key + ".json")
        before = command(*args)
        first = before["attempts"][0]
        assert first["status"] in {"FAILED", "INVALID"} and first["metrics"] is None
        assert first["completion_audit"]["raw_event_chain"]["basis"] == "paired_files_only"
        assert before["observed_counts"] is None
        with ExitStack() as held, monkeypatch.context() as hook:

            def lose(*a: Any, **kw: Any) -> object:
                result = fraction(*a, **kw)
                if target.exists():
                    held.enter_context(_withheld(ws, target))
                return result

            hook.setattr(registered, "fraction", lose)
            rejected = command(*args, code=2)
            assert not target.exists() and "changed" in rejected["reason"]
            assert rejected["status"] == "INVALID"
            assert not {"attempts", "report_sha256", "observed_counts"} & rejected.keys()
        assert command(*args) == before
