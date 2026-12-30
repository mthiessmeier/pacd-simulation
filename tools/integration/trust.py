"""Independent enrollment, strict signed envelopes and private evidence custody.

The protected service supplies pins, trusted executables, clock and isolated
storage. No environment variable, candidate artifact or PR labels confer a role.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import attest
from .rules import ACTIONS, OWNER, REPOSITORY_ID, Object, number, render, require
from .scope import POLICY, POLICY_HASH, oid, sha

# Distinct users and distinct keys are required in addition to App separation.
TECHNICAL = tuple(POLICY["review_roles"])
SIGNERS = (*TECHNICAL, "administration", "architecture", "authority", "failure", "recovery")
PEOPLE = (*SIGNERS, "developer", "github_reviewer")
APPLICATIONS = ("executor", "verifier")
MAX_BYTES = 4 * 1024 * 1024


def wire(raw: bytes) -> Object:
    """Accept just one canonical UTF-8 object. Reject duplicate or unknown encodings."""
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "invalid wire size")
    try:
        obj = json.loads(raw)
        if type(obj) is dict and attest.canonical(obj) == raw:
            return obj
    except (ValueError, RecursionError):
        pass
    raise ValueError("invalid receipt wire")


def fields(value: object, *names: str) -> Object:
    if type(value) is dict and set(value) == set(names):
        return value
    raise ValueError("unexpected evidence fields")


def same(actual: object, expected: object, reason: str) -> None:
    require(attest.canonical(actual) == attest.canonical(expected), reason)


def instant(value: str) -> datetime:
    require(type(value) is str and len(value) == 20, "invalid timestamp")
    dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    require(dt.strftime("%Y-%m-%dT%H:%M:%SZ") == value, "noncanonical time")
    return dt


def stamp(value: datetime) -> str:
    require(value.tzinfo is UTC, "trusted UTC clock required")
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def file_hash(path: Path) -> str:
    before = path.lstat()
    require(
        stat.S_ISREG(before.st_mode)
        and before.st_nlink == 1
        and before.st_size > 0
        and not path.is_symlink()
        and path.resolve(strict=True) == path,
        "missing or redirected artifact",
    )
    with path.open("rb") as stream:
        require(os.path.samestat(before, os.fstat(stream.fileno())), "artifact switched")
        result = hashlib.file_digest(stream, "sha256").hexdigest()
    after = path.lstat()
    require(
        os.path.samestat(before, after)
        and before.st_size == after.st_size
        and before.st_mtime_ns == after.st_mtime_ns
        and after.st_nlink == 1,
        "artifact changed during read",
    )
    return result


def rehash(folder: Path, reference: object) -> None:
    if not isinstance(reference, str) or not sha(reference):
        raise ValueError("invalid evidence digest")
    require(
        folder.is_absolute()
        and folder.resolve(strict=True) == folder
        and folder.is_dir()
        and file_hash(folder / reference) == reference,
        "evidence mismatch",
    )


def _personal_profile(spec: Object, people: Object, apps: Object) -> None:
    """Pin reviewer and recovery installations separately from their actor IDs."""
    roles = ("review", "recovery", *APPLICATIONS)
    profile = fields(
        spec["personal"],
        "version",
        "review_app",
        "recovery_app",
        "domains",
        "handoff",
        "rules",
        *(role + "_installation" for role in roles),
    )
    same(profile["version"], "personal-v1", "unknown deployment profile")
    require(sha(profile["handoff"]), "unverified coordination")
    ids = [
        profile["review_app"],
        profile["recovery_app"],
        *apps.values(),
        ACTIONS,
        *(profile[role + "_installation"] for role in roles),
        *people.values(),
    ]
    require(
        all(number(identity) for identity in ids) and len(set(ids)) == len(ids),
        "shared personal identity",
    )
    rules = profile["rules"]
    require(
        type(rules) is list
        and len(rules) == 2
        and all(number(n) for n in rules)
        and rules[0] != rules[1],
        "invalid protected rule IDs",
    )
    domains = fields(profile["domains"], *PEOPLE, *APPLICATIONS)
    require(
        all(sha(pin) for pin in domains.values()) and len(set(domains.values())) == len(domains),
        "shared isolation boundary",
    )


@dataclass(frozen=True)
class Trust:
    """Immutable data revalidated against the protected deployment pins on use."""

    raw: bytes
    pin: str
    archive_sha256: str
    ssh: Path
    vault: Path

    def config(self) -> Object:
        require(
            hashlib.sha256(self.raw).hexdigest() == self.pin and sha(self.archive_sha256),
            "untrusted enrollment",
        )
        spec = wire(self.raw)
        # Only the external enrollment pin selects this profile.
        fields(
            spec,
            "repository_id",
            "epoch",
            "policy",
            "archive",
            "deployment",
            "ssh",
            "people",
            "keys",
            "apps",
            "activated_after",
            "first_pr",
            "coverage_surfaces",
            "git",
            *(("personal",) if "personal" in spec else ()),
        )
        require(
            spec["repository_id"] == REPOSITORY_ID
            and spec["policy"] == POLICY_HASH
            and spec["archive"] == self.archive_sha256
            and sha(spec["git"])
            and number(spec["epoch"])
            and number(spec["first_pr"])
            and spec["first_pr"] >= POLICY["minimum_pr"],
            "invalid trust scope",
        )
        surfaces = spec["coverage_surfaces"]
        require(
            type(surfaces) is dict
            and bool(surfaces)
            and all(sha(key) and sha(pin) for key, pin in surfaces.items()),
            "missing independent coverage inventory",
        )
        deploy = fields(spec["deployment"], "revision", "tree", "manifest", "identity")
        require(
            oid(deploy["revision"])
            and oid(deploy["tree"])
            and deploy["revision"] != deploy["tree"]
            and sha(deploy["manifest"])
            and sha(deploy["identity"])
            and len({deploy["manifest"], deploy["identity"], spec["archive"]}) == 3,
            "missing independent deployment pins",
        )
        instant(spec["activated_after"])
        # Executable integrity is also enforced by the isolated deployment. Never
        # let a receipt choose a verifier or a trusted executable search path.
        require(
            self.ssh.is_absolute()
            and self.ssh.resolve(strict=True) == self.ssh
            and hashlib.sha256(self.ssh.read_bytes()).hexdigest() == spec["ssh"],
            "untrusted verifier",
        )
        people = fields(spec["people"], *PEOPLE)
        apps = fields(spec["apps"], *APPLICATIONS)
        render(apps["verifier"], apps["executor"])
        require(
            people["administration"] == OWNER
            and all(number(n) for n in people.values())
            and len(set(people.values())) == len(people)
            and not set(people.values()) & {*apps.values(), ACTIONS},
            "shared or missing authority",
        )
        if "personal" in spec:
            _personal_profile(spec, people, apps)
        keys = fields(spec["keys"], *SIGNERS)
        for public in keys.values():
            attest.validate_key(public)
        require(len(set(keys.values())) == len(keys), "shared key")
        return spec

    def receipt(
        self,
        raw: bytes,
        role: str,
        subject: Object,
        now: datetime,
        *,
        maximum_age: int,
        earliest: datetime,
    ) -> Object:
        stamp(now)
        spec = self.config()
        require(role in SIGNERS, "unknown role")
        wrapper = fields(wire(raw), "payload", "signature")
        msg = fields(
            wrapper["payload"],
            "role",
            "issuer",
            "subject",
            "issued",
            "expires",
            "details",
            "disposition",
            "unresolved",
            "enrollment",
        )
        attest.verify(
            spec["keys"][role], attest.canonical(msg), wrapper["signature"], executable=self.ssh
        )
        require(
            msg["role"] == role
            and number(msg["issuer"])
            and msg["issuer"] == spec["people"][role]
            and msg["enrollment"] == self.pin
            and msg["disposition"] == "pass"
            and msg["unresolved"] == []
            and type(msg["details"]) is dict,
            "unresolved or mismatched receipt",
        )
        same(msg["subject"], subject, "substituted evidence")
        first = instant(msg["issued"])
        last = instant(msg["expires"])
        require(
            max(earliest, instant(spec["activated_after"])) <= first <= now < last
            and (last - first).total_seconds() <= maximum_age,
            "stale attestation",
        )
        body: Object = msg["details"]
        return body
