"""Interrupted and simultaneous effects must never return to a mergeable state."""

import importlib
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import REPO_ROOT

DATE = "2030-01-01T00:00:00Z"
FLOW = (
    "canary-armed",
    "challenge",
    "publishing",
    "published",
    "merging",
    "post-check",
    "recording",
    "verified",
)


@pytest.fixture
def j(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, Any]:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    package = importlib.import_module("integration.journal")
    root = tmp_path.resolve()
    folders = [root / part for part in ("effects", "anchor")]
    for folder in folders:
        folder.mkdir()
    return package, package.Journal(*folders, "1" * 64)


def test_durable_history(j: tuple[ModuleType, Any]) -> None:
    package, store = j
    assert store.status() == dict(
        event="stage-one",
        stopped=False,
        tip="1" * 64,
        sequence=0,
        authority_granted=False,
        inspect_before_retry=False,
        pending_post_merge=False,
    )
    previous: list[dict[str, Any]] = []
    for op in FLOW + FLOW[1:]:
        previous = store.append(previous, op, DATE, {"marker": op})
        reopened = package.Journal(store.ledger, store.witness, store.pin)
        assert reopened.history() == previous
        state = reopened.status()
        assert state["event"] == op and not state["authority_granted"]
        assert state["pending_post_merge"] == (op == "post-check")
        assert state["inspect_before_retry"] == (op in {"publishing", "merging", "recording"})
    store.append(previous, "suspended", DATE, {"cause": "revocation"})
    assert store.status()["inspect_before_retry"]


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "skipped",
        "unknown",
        "sequence",
        "prior",
        "new-pin",
        "missing",
        "extra",
        "overlap",
        "moved",
        "tampered",
        "unwitnessed",
        "truncated",
        "alias",
        "backwards",
        "reused",
        "suspended",
        "rearm",
        "restart",
        "replay",
        "oversize",
    ],
)
def test_journal_stops_on_ambiguity(j: tuple[ModuleType, Any], case: str) -> None:
    package, store = j
    current: list[dict[str, Any]] = []
    for event in FLOW[:3]:
        current = store.append(current, event, DATE, {})
    name = "00000002.json"
    path = store.ledger / name
    anchor = store.witness / name
    with pytest.raises((ValueError, OSError)):
        match case:
            case "skipped":
                store.append(current, "verified", DATE, {})
            case "unknown":
                store.append(current, "unknown", DATE, {})
            case "sequence":
                path.rename(store.ledger / "00000100.json")
            case "prior":
                current[-1]["record"]["other"] = True
                store.append(current, "published", DATE, {})
            case "new-pin":
                package.Journal(store.ledger, store.witness, "3" * 64).history()
            case "missing":
                anchor.rename(anchor.parent.parent / "missing")
            case "extra":
                (store.witness / "extra").write_text("extra")
            case "overlap":
                package.Journal(store.ledger, store.ledger, store.pin).history()
            case "moved":
                path.rename(path.parent.parent / "moved")
            case "tampered":
                path.write_bytes(path.read_bytes().replace(b"challenge", b"published"))
            case "unwitnessed":
                (store.ledger / "00000004.json").touch()
            case "truncated":
                (store.ledger / "00000003.json").rename(path.parent.parent / "tail")
            case "alias":
                os.link(path, path.parent.parent / "other")
            case "backwards":
                store.append(current, "published", "2029-01-01T00:00:00Z", {})
            case "reused":
                store.append(current[:-1], "publishing", DATE, {})
            case "suspended":
                current = store.append(current, "suspended", DATE, {})
                store.append(current, "challenge", DATE, {})
            case "rearm":
                store.append(current, "canary-armed", DATE, {})
            case "restart":
                store.append(current, "challenge", DATE, {})
            case "replay":
                store.append([], "canary-armed", DATE, {})
            case "oversize":
                store.append(current, "published", DATE, {"data": "X" * 4194304})
            case _:
                pytest.fail("unknown fixture")
        store.status()


@pytest.mark.negative
def test_crash_between_journal_and_witness(
    j: tuple[ModuleType, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    package, store = j
    original = package._new

    def interrupt(path: Path, body: bytes) -> None:
        if path.parent == store.witness:
            raise InterruptedError
        original(path, body)

    monkeypatch.setattr(package, "_new", interrupt)
    with pytest.raises(InterruptedError):
        store.append([], "canary-armed", DATE, {})
    with pytest.raises(ValueError, match="unwitnessed"):
        store.status()
    with pytest.raises(ValueError):
        store.append([], "canary-armed", DATE, {})


@pytest.mark.negative
def test_same_slot_cannot_be_issued_twice(j: tuple[ModuleType, Any]) -> None:
    _, store = j

    def attempt(i: int) -> bool:
        try:
            store.append([], "canary-armed", DATE, {"actor": i})
            return True
        except (ValueError, OSError):
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(attempt, range(2))) == 1
    assert store.status()["sequence"] == 1
