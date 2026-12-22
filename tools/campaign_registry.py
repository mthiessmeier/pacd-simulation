"""Private local PACD checkpoints. The registry conveys no authority or executable actions."""

import argparse
import hashlib
import json
import ntpath
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, NoReturn, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

LIMIT = 256 * 1024
SLUG = r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$"
COMPONENT = r"[a-zA-Z0-9][a-zA-Z0-9._-]*"
THREAD = r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
COMMAND = (
    r"^(?:git --no-optional-locks (?:status --short --branch|worktree list|"
    r"diff --stat [0-9a-f]{40}\.\.HEAD)|git log -1 --oneline|git diff --check|"
    r"python -B tools/campaign_registry\.py verify)$"
)
PRIVATE = re.compile(
    r"(?i)(?:^|[^a-z0-9])(?:transcripts?|password|passwd|bearer|api[-_ ]?key|private[-_ ]?key|"
    r"secret|token|cookie|authorization|credentials?|chat[-_ ]?history|owner[-_ ]?request|"
    r"thread|chatgpt|eyJ[a-zA-Z0-9_-]+)"
    r"(?:[^a-z0-9]|$)|(?:gh[pousr]_|github_pat_|sk-[a-z0-9]{8}|AKIA[A-Z0-9]{16})"
)
Timestamp = Annotated[
    str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,7})?Z$")
]
Slug = Annotated[str, Field(pattern=SLUG, max_length=96)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Revision = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
Location = Annotated[
    str, Field(pattern=rf"^(?:review|local-backups|var)(?:/{COMPONENT})+$", max_length=480)
]
Result = Literal[
    "pending", "pass", "fail", "skip", "inconclusive", "blocked", "unknown", "pass-with-skips"
]


class Invalid(ValueError):
    """Safe reason code. Never interpolate unchecked data or local paths."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise Invalid(reason)


def canonical(data: object) -> bytes:
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate_key")
    return data


def decode(raw: bytes) -> object:
    require(len(raw) <= LIMIT, "oversized_record")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)


def safe_location(value: str) -> None:
    parts = value.split("/")
    require(
        all(not p.endswith(".") and not ntpath.isreserved(p) for p in parts)
        and not value.lower().startswith("review/campaigns/"),
        "invalid_location",
    )


class Entry(BaseModel):
    """Append payload. Unknown historical fields must be explicitly null."""

    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(ge=1, le=1)
    id: Slug
    name: str = Field(pattern=r"^[A-Za-z0-9]+(?:[ -][A-Za-z0-9]+)*$", max_length=100)
    utc: Timestamp
    deadline_utc: Timestamp | None = None
    stage: Literal["startup", "commit", "checkpoint", "interruption", "delivery", "backfill"]
    scope: list[Slug] = Field(min_length=1)
    authority: Slug | None
    budget_minutes: Annotated[int, Field(gt=0)] | None
    branch: Annotated[str, Field(pattern=rf"^{COMPONENT}(?:/{COMPONENT})*$", max_length=200)] | None
    worktree: Annotated[str, Field(pattern=rf"^repo/{COMPONENT}$", max_length=120)] | None
    base: Revision | None
    head: Revision | None
    prs: list[Annotated[int, Field(gt=0)]] | None
    requirements: list[Annotated[str, Field(pattern=r"^R-(?:WO|EC|TM|MD|FM)-[0-9]{3}$")]] | None
    gates: dict[Slug, Result] | None
    reviews: dict[Slug, Result] | None
    evidence: dict[Location, Digest] = Field(min_length=1)
    blockers: list[Slug] | None
    next_step: Slug | None
    next_command: Annotated[str, Field(pattern=COMMAND)] | None
    thread_id: Annotated[str, Field(pattern=rf"^{THREAD}$")] | None = None

    @model_validator(mode="after")
    def valid(self) -> Self:
        datetime.fromisoformat(self.utc)
        if self.deadline_utc is not None:
            datetime.fromisoformat(self.deadline_utc)
        fields = self.model_dump(exclude={"thread_id", "deadline_utc"})
        for value in fields.values():
            if isinstance(value, list):
                require(len(set(value)) == len(value), "duplicate_item")
        if self.stage != "backfill":
            require(
                None not in fields.values() and bool(self.gates) and bool(self.reviews),
                "missing_live_field",
            )
        text = canonical(fields).decode("ascii")
        require(
            not PRIVATE.search(text)
            and not re.search(r"(?i)[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", text),
            "private_input",
        )
        for value in [self.id, self.worktree, *self.evidence]:
            if value:
                safe_location(value)
        return self


class Record(BaseModel):
    """One immutable link. The digest covers sequence, parent and complete payload."""

    model_config = ConfigDict(extra="forbid", strict=True)
    sequence: int = Field(gt=0, le=99999999)
    previous_sha256: Digest | None
    entry: Entry
    sha256: Digest

    @classmethod
    def build(cls, entry: Entry, previous: Self | None) -> Self:
        body = {
            "sequence": previous.sequence + 1 if previous else 1,
            "previous_sha256": previous.sha256 if previous else None,
            "entry": entry.model_dump(),
        }
        return cls.model_validate({**body, "sha256": hashlib.sha256(canonical(body)).hexdigest()})


def schema() -> dict[str, Any]:
    """JSON Schema describes the wire shape. Files and Git are checked separately."""
    document = Record.model_json_schema()
    document["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    entry = document["$defs"]["Entry"]
    fields = entry["properties"]
    fields["evidence"]["additionalProperties"] = False
    for key in ("gates", "reviews"):
        fields[key]["anyOf"][0]["additionalProperties"] = False
    entry["if"] = {"properties": {"stage": {"const": "backfill"}}}
    entry["else"] = {"properties": {key: {"not": {"type": "null"}} for key in entry["required"]}}
    return document


def direct(path: Path, *, directory: bool = True) -> None:
    info = path.lstat()
    require(
        not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        and (
            stat.S_ISDIR(info.st_mode)
            if directory
            else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        ),
        "indirect_or_shared_path",
    )


def folder(root: Path, relative: str, *, create: bool = False) -> Path:
    """Check each component before use. A workspace registry must stay outside Git."""
    path = root
    for part in relative.split("/"):
        path /= part
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        direct(path)
        require(not os.path.lexists(path / ".git"), "registry_inside_git")
    return path


def private_file(root: Path, relative: str) -> Path:
    safe_location(relative)
    parent, name = relative.rsplit("/", 1)
    target = folder(root, parent) / name
    direct(target, directory=False)
    return target


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
        env={k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        | {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=15,
        check=False,
    )
    require(result.returncode == 0, "git_check_failed")
    return result.stdout.decode("utf-8").strip()


def check_live(root: Path, entry: Entry, previous: Entry | None = None) -> None:
    if entry.stage == "backfill":
        return
    if not entry.worktree or not entry.base or not entry.head:
        raise Invalid("missing_live_field")
    direct(root / "repo")
    repo = root / entry.worktree
    direct(repo)
    require(Path(git(repo, "rev-parse", "--show-toplevel")) == repo, "wrong_worktree")
    require(git(repo, "symbolic-ref", "--short", "HEAD") == entry.branch, "stale_branch")
    require(git(repo, "rev-parse", "HEAD") == entry.head, "stale_head")
    git(repo, "merge-base", "--is-ancestor", entry.base, entry.head)
    if previous and previous.head and previous.head != entry.head:
        git(repo, "merge-base", "--is-ancestor", previous.head, entry.head)


def check_evidence(root: Path, entries: list[Entry]) -> None:
    seen: dict[str, str] = {}
    for entry in entries:
        for relative, digest in entry.evidence.items():
            if relative not in seen:
                path = private_file(root, relative)
                before = path.lstat()
                with path.open("rb") as stream:
                    require(os.path.samestat(before, os.fstat(stream.fileno())), "changed_evidence")
                    seen[relative] = hashlib.file_digest(stream, "sha256").hexdigest()
                after = private_file(root, relative).lstat()
                require(
                    os.path.samestat(before, after)
                    and before.st_size == after.st_size
                    and before.st_mtime_ns == after.st_mtime_ns,
                    "changed_evidence",
                )
            require(seen[relative] == digest, "changed_evidence")


def _utc_key(timestamp: str) -> str:
    """Keep all seven fractional digits allowed by the validated UTC wire format."""
    seconds, _, fraction = timestamp.removesuffix("Z").partition(".")
    return seconds + "." + fraction.ljust(7, "0")


def check_transition(previous: Record | None, entry: Entry) -> None:
    if previous:
        last = previous.entry
        require(_utc_key(entry.utc) >= _utc_key(last.utc), "older_timestamp")
        require(
            (last.stage == "backfill") == (entry.stage == "backfill")
            and last.name == entry.name
            and set(last.scope) == set(entry.scope)
            and last.base == entry.base
            and last.branch == entry.branch
            and last.worktree == entry.worktree
            and last.authority == entry.authority
            and last.budget_minutes == entry.budget_minutes
            and last.deadline_utc == entry.deadline_utc,
            "campaign_identity_changed",
        )


def history(directory: Path) -> list[Record]:
    result: list[Record] = []
    previous = None
    for i, path in enumerate(sorted(directory.iterdir()), 1):
        require(path.name == f"{i:08d}", "broken_sequence")
        direct(path)
        require([item.name for item in path.iterdir()] == ["record.json"], "incomplete_record")
        source = path / "record.json"
        direct(source, directory=False)
        with source.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
        record = Record.model_validate(decode(raw))
        check_transition(previous, record.entry)
        expected = Record.build(record.entry, previous)
        require(
            record.entry.id == directory.name and canonical(expected.model_dump()) == raw,
            "broken_chain",
        )
        result.append(record)
        previous = record
    return result


def publish(root: Path, directory: Path, record: Record) -> bool:
    """Stage privately, flush, then rename a nonempty directory into an unused slot."""
    data = canonical(record.model_dump())
    require(len(data) <= LIMIT, "oversized_record")
    scratch = folder(root, "review/campaigns/.pending", create=True)
    pending = Path(tempfile.mkdtemp(prefix="campaign-", dir=scratch))
    destination = directory / f"{record.sequence:08d}"
    staged = pending
    if record.sequence == 1:
        # Publish the first slot and its parent together. A killed writer cannot
        # strand an empty campaign that would block unrelated listing or verification.
        staged = pending / destination.name
        staged.mkdir(mode=0o700)
        destination = directory
    with (staged / "record.json").open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        pending.rename(destination)
    except OSError:
        if not destination.exists():
            raise
        return False  # Another writer published first. Re-read the chain before retrying.
    return True


def append(root: Path, entry: Entry) -> Record:
    check_evidence(root, [entry])
    check_live(root, entry)
    directory = folder(root, "review/campaigns", create=True) / entry.id
    for _ in range(16):
        records: list[Record] = []
        if os.path.lexists(directory):
            direct(directory)
            records = history(directory)
            require(bool(records), "empty_history")
        previous = records[-1] if records else None
        entries = [r.entry for r in records]
        if previous and entry in entries:
            # A retry may refer to a valid earlier slot. Only return the tip
            # after verifying that the tip itself still describes this checkout.
            check_live(root, previous.entry)
            check_evidence(root, entries)
            if history(directory) != records:
                continue
            return previous
        check_transition(previous, entry)
        record = Record.build(entry, previous)
        check_live(root, entry, previous.entry if previous else None)
        check_evidence(root, [*entries, entry])
        if publish(root, directory, record):
            return record
    raise Invalid("retry_contention")


def workspace() -> Path:
    checkout = Path(__file__).absolute().parents[1]
    root = checkout.parent.parent
    require(checkout.parent.name == "repo" and root.name == "PACD-Simulation", "unknown_workspace")
    for parent in (root, *root.parents):
        direct(parent)
        require(not os.path.lexists(parent / ".git"), "registry_inside_git")
    return root


def read_input(root: Path, source: str) -> Entry:
    if source == "-":
        raw = sys.stdin.buffer.read(LIMIT + 1)
    else:
        path = Path(os.path.abspath(source)).relative_to(root).as_posix()
        require(
            re.fullmatch(rf"(?:review|var)(?:/{COMPONENT})+\.json", path) is not None,
            "use_private_json",
        )
        with private_file(root, path).open("rb") as stream:
            raw = stream.read(LIMIT + 1)
    entry = Entry.model_validate(decode(raw))
    require(source == "-" or entry.thread_id is None, "stdin_only")
    return entry


def summary(record: Record) -> dict[str, object]:
    entry = record.entry
    return {
        "id": entry.id,
        "name": entry.name,
        "stage": entry.stage,
        "utc": entry.utc,
        "head": entry.head,
        "sequence": record.sequence,
        "tip_sha256": record.sha256,
    }


def inspect(root: Path, args: argparse.Namespace) -> list[dict[str, object]]:
    selected = getattr(args, "id", None)
    pin = getattr(args, "tip", None)
    if selected is not None:
        require(re.fullmatch(SLUG, selected) is not None and len(selected) <= 96, "invalid_id")
        safe_location(selected)
    require(not pin or selected is not None, "tip_requires_id")
    try:
        directory = folder(root, "review/campaigns")
    except FileNotFoundError:
        if args.action == "list":
            return []
        raise
    result = []
    checked: dict[Path, list[Record]] = {}
    for path in sorted(directory.iterdir()):
        if path.name == ".pending":
            direct(path)
            continue
        if selected is not None and path.name != selected:
            continue
        direct(path)
        records = history(path)
        require(bool(records), "empty_history")
        latest = records[-1]
        entry = latest.entry
        if args.action == "list":
            if args.search.lower() in f"{entry.id} {entry.name}".lower():
                result.append(summary(latest))
            continue
        require(pin is None or pin == latest.sha256, "unexpected_tip")
        check_evidence(root, [r.entry for r in records])
        check_live(root, entry)
        item = summary(latest)
        item["head_checked"] = entry.stage != "backfill"
        if args.action == "resume":
            require(entry.stage != "backfill", "historical_only")
            item.update(entry.model_dump(exclude={"thread_id", "worktree", "evidence"}))
            if entry.worktree:
                require(
                    not git(
                        root / entry.worktree, "status", "--porcelain", "--untracked-files=all"
                    ),
                    "dirty_checkout",
                )
                item["checkout_dirty"] = False
                check_live(root, entry)
        checked[path] = records
        result.append(item)
    if len(checked) > 1:
        # A later ancestry probe can outlast a checkout change in an earlier
        # campaign. Read each live tip again before the final evidence pass.
        for records in checked.values():
            current = records[-1].entry
            if current.stage != "backfill" and current.worktree:
                repo = root / current.worktree
                direct(repo)
                branch = git(repo, "symbolic-ref", "--short", "HEAD")
                require(branch == current.branch, "stale_branch")
                require(git(repo, "rev-parse", "HEAD") == current.head, "stale_head")
    if checked:
        # Do not report success on an earlier campaign while another Git
        # operation can still race its evidence. Include every referenced file.
        check_evidence(root, [r.entry for records in checked.values() for r in records])
        for path, records in checked.items():
            direct(path)
            require(history(path) == records, "changed_during_read")
        if selected is None:
            members = {p for p in directory.iterdir() if p.name != ".pending"}
            require(members == checked.keys(), "changed_during_read")
    require(bool(result) or args.action == "list", "unknown_campaign")
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise Invalid("invalid_arguments")


def main() -> int:
    parser = Parser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("append").add_argument("source", help="private JSON file or - for stdin")
    sub.add_parser("list").add_argument("--search", default="")
    for operation in ["verify", "resume"]:
        command = sub.add_parser(operation)
        command.add_argument("id", nargs="?" if operation == "verify" else None)
        command.add_argument("--tip", help="independently retained SHA-256 of the expected tip")
    try:
        args = parser.parse_args()
        root = workspace()
        if args.action == "append":
            result = [summary(append(root, read_input(root, args.source)))]
        else:
            result = inspect(root, args)
    except (
        argparse.ArgumentError,
        ValueError,
        OSError,
        RecursionError,
        subprocess.SubprocessError,
    ) as exc:
        reason = str(exc) if isinstance(exc, Invalid) else "invalid_input_or_unavailable_record"
        print(json.dumps({"error": reason, "authority_granted": False}), file=sys.stderr)
        return 2
    print(json.dumps({"action": args.action, "authority_granted": False, "campaigns": result}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
