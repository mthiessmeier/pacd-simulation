"""Exercise the private registry with disposable Git repositories and evidence."""

import argparse
import hashlib
import json
import runpy
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "tools/campaign_registry.py"
MODULE = runpy.run_path(str(SCRIPT))
CAMPAIGN = "delay-sample"
BRANCH = "codex/registry-test"
RECEIPT = "review/sample/RECEIPT.md"


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        [
            "git",
            "--no-optional-locks",
            "-C",
            str(root / "repo/builder"),
            "-c",
            "user.name=PACD Test",
            "-c",
            "user.email=test@example.invalid",
            *args,
        ],
        text=True,
    ).strip()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    workspace = tmp_path / "PACD-Simulation"
    (workspace / "repo/reader/tools").mkdir(parents=True)
    shutil.copyfile(SCRIPT, workspace / "repo/reader/tools/campaign_registry.py")
    (workspace / "repo/builder").mkdir()
    git(workspace, "init", "--quiet", "-b", BRANCH)
    git(workspace, "commit", "--quiet", "--allow-empty", "-m", "fixture")
    (workspace / RECEIPT).parent.mkdir(parents=True)
    (workspace / RECEIPT).write_bytes(b"local evidence")
    return workspace


@pytest.fixture
def entry(root: Path) -> dict[str, Any]:
    revision = git(root, "rev-parse", "HEAD")
    return {
        "version": 1,
        "id": CAMPAIGN,
        "name": "PACD passive delay",
        "stage": "startup",
        "utc": "2026-12-21T22:50:59Z",
        "authority": "owner-local-only",
        "scope": ["recovery", "passive-delay"],
        "budget_minutes": 240,
        "deadline_utc": "2026-12-22T02:50:59Z",
        "branch": BRANCH,
        "worktree": "repo/builder",
        "head": revision,
        "base": revision,
        "prs": [43, 48],
        "requirements": ["R-EC-027", "R-MD-053"],
        "gates": {"full": "pending"},
        "reviews": {"behavior": "pending", "compatibility": "pending"},
        "evidence": {RECEIPT: hashlib.sha256((root / RECEIPT).read_bytes()).hexdigest()},
        "blockers": [],
        "next_step": "review-branch",
        "next_command": f"git --no-optional-locks diff --stat {revision}..HEAD",
        "thread_id": "00000000-0000-7000-8000-000000000000",
    }


def command(root: Path, *args: str, data: bytes = b"", denied: bool = False) -> dict[str, Any]:
    result = subprocess.run(
        [sys.executable, "-B", "tools/campaign_registry.py", *args],
        input=data,
        cwd=root / "repo/reader",
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == (2 if denied else 0), result.stderr
    assert not (result.stdout if denied else result.stderr)
    output = result.stderr if denied else result.stdout
    assert str(root).encode() not in output
    assert b"thread_id" not in output and b"0000-7000-8000" not in output
    assert b"repo/builder" not in output and RECEIPT.encode() not in output
    parsed: dict[str, Any] = json.loads(output)
    assert parsed["authority_granted"] is False
    return parsed


def append(root: Path, entry: dict[str, Any]) -> dict[str, Any]:
    result = command(root, "append", "-", data=json.dumps(entry).encode())
    item: dict[str, Any] = result["campaigns"][0]
    return item


def record(root: Path, sequence: int) -> Path:
    return root / "review/campaigns" / CAMPAIGN / f"{sequence:08d}/record.json"


def snapshot(root: Path) -> dict[Path, tuple[int, bytes]]:
    return {f: (f.stat().st_mtime_ns, f.read_bytes()) for f in root.rglob("*") if f.is_file()}


def test_schema_matches_wire() -> None:
    schema = json.loads(SCRIPT.with_suffix(".schema.json").read_bytes())
    assert schema == MODULE["schema"]()
    assert schema["$defs"]["Entry"]["additionalProperties"] is False


def test_idempotent_and_read_only_recovery(root: Path, entry: dict[str, Any]) -> None:
    before = snapshot(root)
    assert command(root, "list")["campaigns"] == []
    command(root, "resume", CAMPAIGN, denied=True)
    assert snapshot(root) == before
    entry["thread_id"] = None
    first = append(root, entry)
    raw = record(root, 1).read_bytes()
    assert json.loads(raw)["entry"] == entry
    same = root / "review/sample/same.json"
    same.write_text(json.dumps(entry, indent=2), encoding="utf-8-sig")
    assert command(root, "append", "../../review/sample/same.json")["campaigns"] == [first]
    assert not record(root, 2).exists()

    git(root, "commit", "--quiet", "--allow-empty", "-m", "next")
    for op in ["verify", "resume"]:
        assert command(root, op, CAMPAIGN, denied=True)["error"] == "stale_head"
    command(root, "append", "-", data=json.dumps(entry).encode(), denied=True)
    second = entry | {"head": git(root, "rev-parse", "HEAD"), "stage": "commit"}
    latest = append(root, second)
    assert latest["sequence"] == 2
    assert json.loads(record(root, 2).read_bytes())["previous_sha256"] == first["tip_sha256"]
    assert record(root, 1).read_bytes() == raw

    before = snapshot(root)
    assert command(root, "list", "--search", "PASSIVE")["campaigns"] == [latest]
    assert command(root, "list", "--search", "other")["campaigns"] == []
    assert command(root, "verify")["campaigns"][0]["head_checked"]
    command(root, "verify", CAMPAIGN, "--tip", first["tip_sha256"], denied=True)
    result = command(root, "resume", CAMPAIGN, "--tip", latest["tip_sha256"])["campaigns"][0]
    assert result["head"] == second["head"]
    assert result["next_command"] == second["next_command"]
    assert result["checkout_dirty"] is False
    assert snapshot(root) == before
    (root / "repo/builder/unfinished").write_bytes(b"work")
    assert command(root, "resume", CAMPAIGN, denied=True)["error"] == "dirty_checkout"
    git(root, "switch", "--quiet", "-c", "different")
    assert command(root, "resume", CAMPAIGN, denied=True)["error"] == "stale_branch"


def test_private_id_requires_stdin_and_scope_stays_fixed(root: Path, entry: dict[str, Any]) -> None:
    path = root / "review/sample/file.json"
    path.write_bytes(json.dumps(entry).encode())
    denied = command(root, "append", "../../review/sample/file.json", denied=True)
    assert denied["error"] == "stdin_only"
    first = append(root, entry)
    assert json.loads(record(root, 1).read_bytes())["entry"] == entry
    assert append(root, entry) == first
    for change in ({"scope": ["different"]}, {"budget_minutes": 300}, {"deadline_utc": None}):
        invalid = command(
            root, "append", "-", data=json.dumps(entry | change).encode(), denied=True
        )
        assert invalid["error"] == "campaign_identity_changed"
    assert not record(root, 2).exists()


@pytest.mark.parametrize("concurrent", ["append", "commit"])
def test_resume_rechecks_tip_and_head_during_read(
    root: Path, entry: dict[str, Any], monkeypatch: pytest.MonkeyPatch, concurrent: str
) -> None:
    first = append(root, entry)
    args = argparse.Namespace(id=CAMPAIGN, tip=first["tip_sha256"], action="resume")
    original = MODULE["git"]

    def change(repo: Path, *parts: str) -> str:
        output: str = original(repo, *parts)
        if parts[0] == "status":
            if concurrent == "append":
                append(root, entry | {"blockers": ["hold"]})
            else:
                git(root, "commit", "--quiet", "--allow-empty", "-m", "concurrent")
        return output

    monkeypatch.setitem(MODULE["inspect"].__globals__, "git", change)
    reason = "changed_during_read" if concurrent == "append" else "stale_head"
    with pytest.raises(ValueError, match=reason):
        MODULE["inspect"](root, args)


def test_utc_order_keeps_seventh_digit_and_accepts_equal_instants(
    root: Path, entry: dict[str, Any]
) -> None:
    prefix = "2026-12-22T00:00:00"
    for i, precision in enumerate((".0", "", ".123456", ".1234560", ".1234569"), 1):
        assert append(root, entry | {"utc": prefix + precision + "Z"})["sequence"] == i
    older = entry | {"utc": prefix + ".1234561Z"}
    error = command(root, "append", "-", data=json.dumps(older).encode(), denied=True)
    assert error["error"] == "older_timestamp"
    assert command(root, "verify", CAMPAIGN)["campaigns"][0]["sequence"] == 5


def test_backfill_is_history_only(root: Path, entry: dict[str, Any]) -> None:
    entry.update(
        stage="backfill",
        budget_minutes=None,
        head=None,
        worktree=None,
        reviews=None,
        gates=None,
        next_command=None,
        next_step=None,
    )
    append(root, entry)
    assert command(root, "verify", CAMPAIGN)["campaigns"][0]["head_checked"] is False
    assert command(root, "resume", CAMPAIGN, denied=True)["error"] == "historical_only"


def test_interruption_before_publication_retains_prior_tip(
    root: Path, entry: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def stop(*args: object) -> None:
        raise InterruptedError("before publication")

    for index, stage in enumerate(("startup", "interruption"), 1):
        payload = entry | {"stage": stage}
        with monkeypatch.context() as patch:
            patch.setattr(Path, "rename", stop)
            with pytest.raises(InterruptedError):
                MODULE["append"](root, MODULE["Entry"].model_validate(payload))
        assert not record(root, index).exists()
        if index == 1:
            assert command(root, "list")["campaigns"] == []
        else:
            assert command(root, "verify", CAMPAIGN)["campaigns"][0]["sequence"] == 1
        assert append(root, payload)["sequence"] == index
        assert append(root, payload)["sequence"] == index


def test_concurrent_writers_preserve_distinct_events_and_coalesce_retries(
    root: Path, entry: dict[str, Any]
) -> None:
    # Independent CLI processes compete for the same slots at the same UTC.
    states = ["pending", "pending", "pass-with-skips", "inconclusive"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(lambda state: append(root, entry | {"gates": {"full": state}}), states)
        )
    tip = command(root, "verify", CAMPAIGN)["campaigns"][0]
    assert tip["sequence"] == max(r["sequence"] for r in results) == 3
    assert {
        json.loads(record(root, i).read_bytes())["entry"]["gates"]["full"] for i in range(1, 4)
    } == set(states)


@pytest.mark.negative
def test_rejects_unsafe_inputs_and_suppresses_diagnostics(
    root: Path, entry: dict[str, Any]
) -> None:
    changes: list[dict[str, Any]] = [
        {"version": True},
        {"prs": [48, 48]},
        {"deadline_utc": "2026-12-31T00:91:00Z"},
        {"version": 2},
        {"scope": []},
        {"authority": None},
        {"utc": "2026-04-31T00:00:00Z"},
        {"id": "../outside"},
        {"id": "con"},
        {"name": "private@example.invalid"},
        {"name": "PACD transcript"},
        {"name": "Password something"},
        {"thread_id": "https://example.invalid/thread"},
        {"branch": "topic/" + entry["thread_id"]},
        {"notes": "unrelated history"},
        {"worktree": "repo/../../escape"},
        {"worktree": "C:/Users/example"},
        {"evidence": {"review/../outside": "a" * 64}},
        {"evidence": {"review/campaigns/self": "a" * 64}},
        {"evidence": {"var/nul.log": "a" * 64}},
        {"evidence": {"var/filename:stream": "a" * 64}},
        {"next_command": "git diff --check && echo fail"},
        {"gates": {"full": "passed-maybe"}},
        {"blockers": ["private-key-value"]},
    ]
    for change in changes:
        with pytest.raises(ValueError):
            MODULE["Entry"].model_validate(entry | change)
    with pytest.raises(ValueError, match="duplicate_key"):
        MODULE["decode"](b'{"id":"forged","id":"other"}')
    payload = entry | {"token": "user-supplied-sentinel"}
    invalid = command(root, "append", "-", data=json.dumps(payload).encode(), denied=True)
    assert "sentinel" not in str(invalid)
    assert not (root / "review/campaigns").exists()


@pytest.mark.negative
def test_detects_earlier_evidence_changes_and_broken_links(
    root: Path, entry: dict[str, Any]
) -> None:
    append(root, entry)
    other = "review/sample/other.txt"
    (root / other).write_bytes(b"different")
    append(root, entry | {"evidence": {other: hashlib.sha256(b"different").hexdigest()}})
    receipt = root / RECEIPT
    receipt.write_bytes(b"altered")
    assert command(root, "resume", CAMPAIGN, denied=True)["error"] == "changed_evidence"
    receipt.write_bytes(b"local evidence")
    first = record(root, 1)
    raw = first.read_bytes()
    first.write_bytes(raw.replace(b"startup", b"delivery"))
    assert command(root, "verify", CAMPAIGN, denied=True)["error"] == "broken_chain"
    first.write_bytes(raw)
    second = record(root, 2)
    second.write_bytes(raw)
    assert command(root, "resume", CAMPAIGN, denied=True)["error"] == "broken_chain"
    second.write_bytes(b"{")
    command(root, "append", "-", data=json.dumps(entry).encode(), denied=True)


@pytest.mark.negative
def test_rejects_shared_evidence_and_git_registry(root: Path, entry: dict[str, Any]) -> None:
    (root / "review/sample/alias.txt").hardlink_to(root / RECEIPT)
    assert (
        command(root, "append", "-", data=json.dumps(entry).encode(), denied=True)["error"]
        == "indirect_or_shared_path"
    )
    (root / "review/.git").mkdir()
    assert (
        command(root, "append", "-", data=json.dumps(entry).encode(), denied=True)["error"]
        == "registry_inside_git"
    )
    assert not (root / "review/campaigns").exists()


@pytest.mark.negative
@pytest.mark.parametrize("operation", ["verify", "resume", "append", "retry"])
def test_evidence_changes_during_git_check_prevent_success(
    root: Path, entry: dict[str, Any], monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    first = append(root, entry)
    args = argparse.Namespace(id=CAMPAIGN, tip=first["tip_sha256"], action=operation)
    original = MODULE["git"]
    receipt = root / RECEIPT
    published = record(root, 1).read_bytes()
    remaining = 2 if operation in {"append", "retry"} else 1

    def change(repo: Path, *parts: str) -> str:
        nonlocal remaining
        output: str = original(repo, *parts)
        if parts[0] == ("status" if operation == "resume" else "merge-base"):
            remaining -= 1
        if remaining == 0:
            receipt.write_bytes(b"other evidence")  # Equal length, different digest.
        return output

    monkeypatch.setitem(MODULE["inspect"].__globals__, "git", change)
    with pytest.raises(ValueError, match="changed_evidence"):
        if operation in {"append", "retry"}:
            payload = entry if operation == "retry" else entry | {"stage": "commit"}
            MODULE["append"](root, MODULE["Entry"].model_validate(payload))
        else:
            MODULE["inspect"](root, args)
    assert record(root, 1).read_bytes() == published
    assert not record(root, 2).exists()


@pytest.mark.negative
@pytest.mark.parametrize("initial", [True, False])
def test_changed_new_receipt_cannot_enter_history(
    root: Path, entry: dict[str, Any], monkeypatch: pytest.MonkeyPatch, initial: bool
) -> None:
    if not initial:
        append(root, entry)
    previous = record(root, 1).read_bytes() if not initial else None
    new = "review/sample/next.txt"
    path = root / new
    path.write_bytes(b"current")
    payload = entry | {
        "stage": "startup" if initial else "checkpoint",
        "evidence": {new: hashlib.sha256(path.read_bytes()).hexdigest()},
    }
    original = MODULE["git"]
    checks = 0

    def change(repo: Path, *parts: str) -> str:
        nonlocal checks
        result: str = original(repo, *parts)
        if parts[0] == "merge-base":
            checks += 1
            if checks == 2:
                path.write_bytes(b"altered")
        return result

    monkeypatch.setitem(MODULE["append"].__globals__, "git", change)
    with pytest.raises(ValueError, match="changed_evidence"):
        MODULE["append"](root, MODULE["Entry"].model_validate(payload))
    assert checks == 2
    if previous is None:
        assert not record(root, 1).parent.parent.exists()
    else:
        assert record(root, 1).read_bytes() == previous
        assert not record(root, 2).exists()


@pytest.mark.negative
@pytest.mark.parametrize("change", ["receipt", "history", "head", "member"])
def test_last_campaign_cannot_hide_drift_in_an_earlier_one(
    root: Path, entry: dict[str, Any], monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    append(root, entry)
    later = entry | {"id": "second", "name": "Second"}
    receipt = root / "review/sample/later.txt"
    receipt.write_bytes(b"later")
    later["evidence"] = {"review/sample/later.txt": hashlib.sha256(b"later").hexdigest()}
    append(root, later)
    args = argparse.Namespace(id=None, tip=None, action="verify")
    original = MODULE["git"]
    probes = 0

    def during(repo: Path, *parts: str) -> str:
        nonlocal probes
        result: str = original(repo, *parts)
        if parts[0] == "merge-base":
            probes += 1
            if probes == 2:
                if change == "receipt":
                    (root / RECEIPT).write_bytes(b"other evidence")
                elif change == "history":
                    append(root, entry | {"stage": "checkpoint"})
                elif change == "head":
                    git(root, "commit", "--quiet", "--allow-empty", "-m", "new head")
                else:
                    append(root, entry | {"id": "third", "name": "Third"})
        return result

    monkeypatch.setitem(MODULE["inspect"].__globals__, "git", during)
    with pytest.raises(ValueError, match="changed_evidence|changed_during_read|stale_head"):
        MODULE["inspect"](root, args)
    assert probes >= 2


@pytest.mark.negative
def test_old_retry_cannot_report_a_stale_tip(root: Path, entry: dict[str, Any]) -> None:
    append(root, entry)
    git(root, "commit", "--quiet", "--allow-empty", "-m", "advance")
    latest = entry | {"head": git(root, "rev-parse", "HEAD"), "stage": "commit"}
    append(root, latest)
    # This disposable branch now points back to the old commit.
    git(root, "switch", "--quiet", "-c", "temporary", entry["head"])
    git(root, "branch", "-m", BRANCH, "advanced")
    git(root, "branch", "-m", BRANCH)
    error = command(root, "append", "-", data=json.dumps(entry).encode(), denied=True)
    assert error["error"] == "stale_head"
    assert not record(root, 3).exists()
