"""Fail-closed authorization gate for any future reportable execution."""

from __future__ import annotations

import json
import os
import re
import shutil

# Subprocess use is limited to fixed, read-only, shell-free local Git queries.
import subprocess  # nosec B404
from datetime import datetime
from pathlib import Path
from typing import Any

from pacd_sim.reproducibility.paths import path_has_symlink_or_reparse


class ReportableModeDenied(PermissionError):
    """Raised before output creation when reportable authorization is invalid."""

    git_diagnostic: str | None = None


_REQUIRED_APPROVAL_KEYS = frozenset(
    {
        "author",
        "approval_timestamp",
        "git_commit",
        "protocol_version",
        "config_hash",
        "seed_registry_hash",
        "baseline_definition_hash",
        "metric_definition_hash",
    }
)
_GIT_TIMEOUT_SECONDS = 10
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")


def _git_denial(
    query: str, detail: str, message: str = "Git state could not be established"
) -> ReportableModeDenied:
    # Keep the reportable denial and type stable. Diagnostics expose only fixed query
    # names and bounded results, never the process streams, command lines or host paths.
    error = ReportableModeDenied(message)
    error.git_diagnostic = f"query={query}, {detail}"
    return error


def _run_git(repo_root: Path, arguments: tuple[str, ...]) -> str:
    git_executable = shutil.which("git")
    if git_executable is None:
        raise _git_denial(arguments[0], "failure=executable_unavailable")
    command = [git_executable, "-C", str(repo_root), *arguments]
    try:
        # Callers are private fixed argument tuples; shell expansion is disabled.
        completed = subprocess.run(  # nosec B603
            command,
            check=False,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=_GIT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        raise _git_denial(
            arguments[0], f"failure=timeout, limit_seconds={_GIT_TIMEOUT_SECONDS}"
        ) from error
    except OSError as error:
        detail = "failure=os_error"
        if type(error.errno) is int:
            detail += f", errno={error.errno}"
        raise _git_denial(arguments[0], detail) from error
    except subprocess.SubprocessError as error:
        raise _git_denial(arguments[0], "failure=subprocess_error") from error
    if completed.returncode != 0:
        raise _git_denial(arguments[0], f"failure=nonzero_exit, exit_code={completed.returncode}")
    return completed.stdout.strip()


def _git_commit(repo_root: Path) -> str:
    """Return the exact current commit using one fixed Git invocation."""
    commit = _run_git(repo_root, ("rev-parse", "--verify", "HEAD"))
    if not _COMMIT_RE.fullmatch(commit):
        raise _git_denial(
            "rev-parse",
            "failure=noncanonical_commit",
            "Git returned a noncanonical commit identifier",
        )
    return commit


def _git_is_dirty(repo_root: Path) -> bool:
    """Return whether tracked or untracked repository state is not clean."""
    status = _run_git(
        repo_root,
        ("status", "--porcelain=v1", "--untracked-files=normal"),
    )
    return bool(status)


def git_commit(repo_root: Path | str) -> str:
    """Public read-only commit helper used by the manifest and doctor."""
    return _git_commit(Path(repo_root).resolve(strict=True))


def git_is_dirty(repo_root: Path | str) -> bool:
    """Public read-only dirty-state helper used by the manifest and doctor."""
    return _git_is_dirty(Path(repo_root).resolve(strict=True))


def _object_without_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ReportableModeDenied(f"Approval contains duplicate key: {key}")
        result[key] = value
    return result


def _load_approval(path: Path) -> dict[str, object]:
    if path_has_symlink_or_reparse(path) or not path.is_file() or path.is_symlink():
        raise ReportableModeDenied("Author approval record is absent or not a regular file")
    try:
        with path.open("rb") as handle:
            opened_stat = os.fstat(handle.fileno())
            if opened_stat.st_nlink != 1:
                raise ReportableModeDenied(
                    "Author approval record must have exactly one filesystem link"
                )
            payload = handle.read(64 * 1024 + 1)
            read_stat = os.fstat(handle.fileno())
            if read_stat.st_nlink != 1:
                raise ReportableModeDenied(
                    "Author approval record must have exactly one filesystem link"
                )
            handle.seek(0)
            confirmation = handle.read(64 * 1024 + 1)
            confirmed_stat = os.fstat(handle.fileno())
            if confirmed_stat.st_nlink != 1:
                raise ReportableModeDenied(
                    "Author approval record must have exactly one filesystem link"
                )
        if len(payload) > 64 * 1024:
            raise ReportableModeDenied("Author approval record exceeds the 64 KiB limit")
        path_stat = path.stat(follow_symlinks=False)
        if path_stat.st_nlink != 1:
            raise ReportableModeDenied(
                "Author approval record must have exactly one filesystem link"
            )
        identity_fields = ("st_dev", "st_ino", "st_nlink", "st_size", "st_mtime_ns")
        opened_identity = tuple(getattr(opened_stat, field) for field in identity_fields)
        read_identity = tuple(getattr(read_stat, field) for field in identity_fields)
        confirmed_identity = tuple(getattr(confirmed_stat, field) for field in identity_fields)
        path_identity = tuple(getattr(path_stat, field) for field in identity_fields)
        if (
            payload != confirmation
            or path_has_symlink_or_reparse(path)
            or opened_identity != read_identity
            or opened_identity != confirmed_identity
            or opened_identity != path_identity
        ):
            raise ReportableModeDenied("Author approval record changed or became indirect")
        value = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=_object_without_duplicate_keys,
        )
    except ReportableModeDenied:
        raise
    except (OSError, RecursionError, UnicodeError, json.JSONDecodeError) as error:
        raise ReportableModeDenied(
            "Author approval record is unreadable or invalid JSON"
        ) from error
    if not isinstance(value, dict):
        raise ReportableModeDenied("Author approval record must be a JSON object")
    return {str(key): item for key, item in value.items()}


def _validate_timestamp(value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ReportableModeDenied("approval_timestamp must be a nonempty ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ReportableModeDenied("approval_timestamp is not valid ISO-8601") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ReportableModeDenied("approval_timestamp must include a timezone offset")


def _validate_expected_digest(name: str, value: str) -> None:
    if not _SHA256_RE.fullmatch(value):
        raise ValueError(f"Expected {name} is not a lowercase SHA-256 digest")


def validate_reportable_approval(
    repo_root: Path | str,
    *,
    config_hash: str,
    seed_registry_hash: str,
    baseline_definition_hash: str,
    metric_definition_hash: str,
    protocol_version: str,
    approval_path: Path | str | None = None,
) -> dict[str, object]:
    """Validate every approval field, exact clean commit, and current hashes.

    This function performs no writes and creates no approval record. Any ambiguity
    raises :class:`ReportableModeDenied`.
    """
    repository = Path(repo_root).resolve(strict=True)
    if not repository.is_dir():
        raise ReportableModeDenied("Repository root is not a directory")
    expected_approval = repository / "configs" / "protocol" / "frozen" / "APPROVAL.json"
    approval = (
        Path(os.path.abspath(Path(approval_path)))
        if approval_path is not None
        else Path(os.path.abspath(expected_approval))
    )
    if approval != Path(os.path.abspath(expected_approval)):
        raise ReportableModeDenied("Approval path is not the controlled frozen-protocol record")
    if path_has_symlink_or_reparse(approval):
        raise ReportableModeDenied("Approval path contains a symlink, junction, or reparse point")

    for name, digest in {
        "config_hash": config_hash,
        "seed_registry_hash": seed_registry_hash,
        "baseline_definition_hash": baseline_definition_hash,
        "metric_definition_hash": metric_definition_hash,
    }.items():
        _validate_expected_digest(name, digest)
    if not protocol_version:
        raise ValueError("Expected protocol_version may not be empty")

    record = _load_approval(approval)
    keys = frozenset(record)
    missing = sorted(_REQUIRED_APPROVAL_KEYS - keys)
    unexpected = sorted(keys - _REQUIRED_APPROVAL_KEYS)
    if missing or unexpected:
        details = []
        if missing:
            details.append(f"missing={','.join(missing)}")
        if unexpected:
            details.append(f"unexpected={','.join(unexpected)}")
        raise ReportableModeDenied("Approval schema mismatch: " + "; ".join(details))

    author = record["author"]
    if not isinstance(author, str) or not author.strip():
        raise ReportableModeDenied("Approval author must be a nonempty string")
    _validate_timestamp(record["approval_timestamp"])

    approved_commit = record["git_commit"]
    if not isinstance(approved_commit, str) or not _COMMIT_RE.fullmatch(approved_commit):
        raise ReportableModeDenied("Approval git_commit must be an exact 40-character hash")
    current_commit = _git_commit(repository)
    if approved_commit != current_commit:
        raise ReportableModeDenied("Approval git_commit does not match the current commit")
    if _git_is_dirty(repository):
        raise ReportableModeDenied("Repository is not clean; reportable mode is denied")

    expected_values = {
        "protocol_version": protocol_version,
        "config_hash": config_hash,
        "seed_registry_hash": seed_registry_hash,
        "baseline_definition_hash": baseline_definition_hash,
        "metric_definition_hash": metric_definition_hash,
    }
    for key, expected in expected_values.items():
        if record[key] != expected:
            raise ReportableModeDenied(f"Approval {key} does not match the current definition")
    return dict(record)
