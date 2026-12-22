"""Read-only installed package diagnostics. No authorization or live observations."""

from __future__ import annotations

import hashlib
import re
import sys
from importlib.resources import files

from .attest import canonical
from .rules import MAIN, REPOSITORY, REPOSITORY_ID, render, require, verify_rules
from .scope import POLICY, POLICY_BYTES, POLICY_HASH
from .trust import MAX_BYTES, fields, wire


def _identity(archive_sha256: str) -> bytes:
    raw = files(__package__).joinpath("source.json").read_bytes()
    manifest = wire(raw)
    require(
        manifest["repository"] == POLICY["repository"] == REPOSITORY
        and POLICY["repository_id"] == REPOSITORY_ID
        and POLICY["branch"] == MAIN
        and manifest["files"]["integration/policy-v1.json"] == POLICY_HASH,
        "policy mismatch",
    )
    return canonical(
        {
            "mode": "offline",
            "repository": REPOSITORY,
            "revision": manifest["revision"],
            "manifest_sha256": hashlib.sha256(raw).hexdigest(),
            "archive_sha256": archive_sha256,
            "policy_version": POLICY["version"],
            "policy_sha256": POLICY_HASH,
            "evidence_class": POLICY["evidence_class"],
        }
    )


def _app(value: str) -> int:
    require(re.fullmatch("[1-9][0-9]{0,15}", value) is not None, "expected decimal App ID")
    return int(value)


def _compare(verifier: int, executor: int) -> bytes:
    data = fields(wire(sys.stdin.buffer.read(MAX_BYTES + 1)), "rulesets", "effective")
    details = data["rulesets"]
    require(
        type(details) is list
        and all(
            type(item) is dict and type(item.get("current_user_can_bypass")) is str
            for item in details
        ),
        "missing administrator bypass visibility",
    )
    ids = verify_rules(verifier, executor, details, data["effective"])
    return canonical({"mode": "offline", "comparison": "match", "ruleset_ids": list(ids)})


def main(archive_sha256: str, arguments: list[str]) -> None:
    """Output only the requested data or a fixed refusal, never raw input errors."""
    try:
        identity = _identity(archive_sha256)
        match arguments:
            case ["identity"]:
                data = identity
            case ["policy"]:
                data = POLICY_BYTES
            case ["render", verifier, executor]:
                data = canonical(render(_app(verifier), _app(executor)))
            case ["readback", verifier, executor]:
                data = _compare(_app(verifier), _app(executor))
            case _:
                raise ValueError("unknown command")
        sys.stdout.buffer.write(data)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RecursionError):
        raise SystemExit("offline diagnostic refused") from None
