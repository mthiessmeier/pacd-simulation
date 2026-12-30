"""Serializable, fail-closed integration journal with separate append-only witnessing.

Both directories are owner-provisioned. Only the protected coordinator writes
them. The second store must deny replacement, truncation and deletion outside
recovery custody. An interrupted write is evidence, never an empty state.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .attest import canonical
from .rules import Object, require
from .scope import sha
from .trust import fields, instant, wire

# No retry edge out of uncertain externally visible effects. Recovery starts
# a separately enrolled epoch only after owner intervention and fresh proofs.
_NEXT = {
    "stage-one": {"canary-armed"},
    "canary-armed": {"challenge"},
    "challenge": {"publishing"},
    "publishing": {"published"},
    "published": {"merging"},
    "merging": {"post-check"},
    "post-check": {"recording"},
    "recording": {"verified"},
    "verified": {"challenge"},
    "suspended": set(),
}


def _direct(folder: Path) -> None:
    require(
        folder.is_absolute()
        and folder.is_dir()
        and folder.resolve(strict=True) == folder
        and not folder.is_symlink(),
        "unsafe journal location",
    )


def _bytes(path: Path) -> bytes:
    require(
        path.is_file()
        and not path.is_symlink()
        and path.resolve(strict=True) == path
        and path.stat().st_nlink == 1
        and path.stat().st_size <= 4 * 1024 * 1024,
        "invalid journal object",
    )
    return path.read_bytes()


def _new(path: Path, data: bytes) -> None:
    # Exclusive publication reserves each slot. A reader observing an empty or
    # unfinished file must stop. Never overwrite even on a failed prior append.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if os.name == "posix":
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    require(_bytes(path) == data, "journal readback mismatch")


def _check(prior: str, op: str) -> None:
    require(op == "suspended" or op in _NEXT[prior], "integration transition denied")


@dataclass(frozen=True)
class Journal:
    ledger: Path
    witness: Path
    pin: str

    def stop(self) -> None:
        """A separate create-only veto needs neither a working clock nor a readable ledger."""
        written = False
        for folder in (self.witness, self.ledger):
            try:
                _direct(folder)
                _new(folder / "STOP", canonical(dict(enrollment=self.pin, suspended=True)))
            except FileExistsError:
                pass  # Even an incomplete marker denies authority.
            except (OSError, ValueError):
                continue
            written = True
        require(written, "cannot witness stop")

    def stopped(self) -> bool:
        for folder in (self.witness, self.ledger):
            _direct(folder)
            try:
                (folder / "STOP").lstat()
            except FileNotFoundError:
                continue
            return True
        return False

    def require_open(self) -> None:
        require(not self.stopped(), "suspended installation")

    def history(self) -> list[Object]:
        _direct(self.ledger)
        _direct(self.witness)
        require(
            sha(self.pin)
            and not self.ledger.samefile(self.witness)
            and self.ledger not in self.witness.parents
            and self.witness not in self.ledger.parents,
            "missing independent anchor",
        )

        def names(d: Path) -> list[str]:
            return sorted(p.name for p in d.iterdir() if p.name != "STOP")

        first = names(self.ledger)
        require(first == names(self.witness), "unwitnessed or truncated operation")
        parent = self.pin
        last = "stage-one"
        result: list[Object] = []
        for index, name in enumerate(first, 1):
            require(name == f"{index:08d}.json", "broken audit sequence")
            raw = _bytes(self.ledger / name)
            expected = hashlib.sha256(raw).hexdigest()
            require(
                _bytes(self.witness / name) == (expected + "\n").encode("ascii"),
                "changed operation",
            )
            link = fields(wire(raw), "seq", "prior", "event", "utc", "record")
            require(
                type(link["seq"]) is int
                and link["seq"] == index
                and link["prior"] == parent
                and type(link["record"]) is dict,
                "invalid audit link",
            )
            _check(last, link["event"])
            date = instant(link["utc"])
            if result:
                require(date >= instant(result[-1]["utc"]), "clock regressed")
            result.append({**link, "digest": expected})
            parent = expected
            last = link["event"]
        require(first == names(self.ledger) == names(self.witness), "journal contention")
        return result

    def append(
        self,
        history: list[Object],
        event: str,
        utc: str,
        record: Object,
        *,
        guard: Callable[[], None] | None = None,
    ) -> list[Object]:
        require(canonical(history) == canonical(self.history()), "stale operation")
        _check(history[-1]["event"] if history else "stage-one", event)
        if event != "suspended":
            self.require_open()
        when = instant(utc)
        require(not history or when >= instant(history[-1]["utc"]), "clock regressed")
        seq = len(history) + 1
        name = f"{seq:08d}.json"
        link = dict(
            seq=seq,
            prior=history[-1]["digest"] if history else self.pin,
            event=event,
            utc=utc,
            record=record,
        )
        raw = canonical(link)
        require(len(raw) <= 4 * 1024 * 1024, "oversized operation")
        expected = hashlib.sha256(raw).hexdigest()
        # A live admission may expire during history verification or durable I/O.
        if guard is not None:
            guard()
        _new(self.ledger / name, raw)
        _new(self.witness / name, (expected + "\n").encode("ascii"))
        actual = self.history()
        require(
            canonical(actual) == canonical([*history, {**link, "digest": expected}]),
            "operation readback drift",
        )
        if guard is not None:
            guard()
        return actual

    def status(self) -> Object:
        """Read-only recovery. Ambiguous effects always require investigation."""
        history = self.history()
        state = history[-1]["event"] if history else "stage-one"
        stopped = self.stopped()
        return dict(
            stopped=stopped,
            event=state,
            tip=history[-1]["digest"] if history else self.pin,
            sequence=len(history),
            authority_granted=False,
            inspect_before_retry=stopped
            or state in {"publishing", "merging", "recording", "suspended"},
            pending_post_merge=state == "post-check",
        )
