"""Read-only installed package diagnostics. No authorization or live observations."""

from __future__ import annotations

import hashlib
import re
import sys
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

from .attest import canonical
from .bootstrap import TrialCollector, _document, preparation
from .continuity import handoff
from .controller import (
    _adoption,
    _bundle,
    _commission_session,
    _fresh_hosted,
    _fresh_identity,
    _verified_collection,
    recover,
)
from .inspection import compare, history, retained_adoption, verify_integration
from .journal import Journal, _bytes, _direct
from .owner import preflight
from .personal import provision
from .rules import MAIN, REPOSITORY, REPOSITORY_ID, Object, render, require, verify_rules
from .scope import POLICY, POLICY_BYTES, POLICY_HASH, Git, digest, sha, transition
from .trust import MAX_BYTES, TECHNICAL, Trust, fields, instant, same, wire
from .verify import verify_packet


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


def _reader(binary: str, expected: str, store: str) -> Git:
    program = Path(binary)
    require(
        sha(expected)
        and program.is_absolute()
        and not program.anchor.startswith(("//", "\\\\"))
        and program.resolve(strict=True) == program
        and program.name.casefold() in {"git", "git.exe"}
        and hashlib.sha256(program.read_bytes()).hexdigest() == expected,
        "untrusted Git",
    )
    database = Path(store)
    _direct(database)
    require(not database.anchor.startswith(("//", "\\\\")), "network store")
    return Git(program, database)


def _canary(trust: Trust, git: Git, observation: Object, journal: Journal, tip: str) -> None:
    """Replay the one real trial and the explicit stop before evaluating #51."""
    require(sha(tip), "missing independent journal tip")
    history = journal.history()
    state = recover(trust, journal)
    require(
        len(history) >= 2
        and state["tip"] == tip
        and state["stopped"] is True
        and history[-1]["event"] == "suspended"
        and history[-1]["record"] == {"attempt": "revoke"}
        and history[-2]["event"] == "verified"
        and history[-2]["record"]["mode"] == "canary",
        "missing suspended canary closeout",
    )
    verified = history[-2]
    result = verified["record"]
    session = _document(trust, observation["continuity"])
    pins = session["post"]
    require(type(pins) is list and len(pins) == 2, "incomplete owner baseline")
    same(pins[0], _adoption(trust, history[0]["record"]["source"]), "changed adopted baseline")
    commissioning = _commission_session(trust, history[0]["record"]["source"])
    previous = {_document(trust, k)["tip"] for k in commissioning["current"].values()}
    claimed = {_document(trust, k)["tip"] for k in session["current"].values()}
    require(previous.isdisjoint(claimed), "reused commissioning tips")
    adoption, canary = (_document(trust, key) for key in pins)
    for record in (adoption, canary):
        verify_integration(git, record)
    close = _document(trust, canary["receipt"])
    same(_document(trust, close["journal"])["tip"], verified["digest"], "other verified event")
    after = _document(trust, result["after"])
    (ticket,) = (row["record"] for row in history if row["event"] == "challenge")
    same(
        [canary["check"], canary["review"]],
        [result["check"], ticket["review"]],
        "changed canary authorization",
    )
    same(
        [
            result["pr"],
            result["integrated"],
            result["candidate"],
            result["parents"],
            result["tree"],
            after["hosted"],
        ],
        [
            canary["pr"],
            observation["base"],
            canary["head"],
            canary["parents"],
            observation["base_tree"],
            canary["hosted"],
        ],
        "wrong protected canary",
    )
    same(
        [canary["main"], canary["tree"]],
        [observation["base"], observation["base_tree"]],
        "wrong protected baseline",
    )
    _fresh_hosted(trust, history, observation["hosted"])
    _verified_collection(trust, history, observation)
    challenge = observation["challenge"]
    require(
        instant(history[-1]["utc"])
        < instant(session["observed_at"])
        <= instant(challenge["issued"])
        and challenge["nonce"] != adoption["challenge"]["nonce"]
        and observation["review_id"] != adoption["review"]
        and all(
            row["record"]["review"] != observation["review_id"]
            and row["record"]["challenge"]["nonce"] != challenge["nonce"]
            for row in history
            if row["event"] == "challenge"
        ),
        "premature or reused owner challenge",
    )
    _fresh_identity(trust, history, "challenge", "review", observation["review_id"])
    same(history, journal.history(), "changed prior canary journal")
    same(state, recover(trust, journal), "changed prior journal status")


def _personal(
    archive: str,
    action: str,
    enrollment: str,
    pin: str,
    ssh: str,
    vault: str,
    mirror: tuple[str, str] | None = None,
    prior: tuple[str, str, str] | None = None,
) -> bytes:
    paths = [Path(p) for p in (enrollment, ssh, vault)]
    require(
        sha(pin)
        and all(p.is_absolute() and not p.anchor.startswith(("//", "\\\\")) for p in paths),
        "missing personal deployment pins",
    )
    spec, verifier, storage = paths
    _direct(storage)
    trust = Trust(_bytes(spec), pin, archive, verifier, storage)
    require("personal" in trust.config(), "requires a personal deployment")
    request = wire(sys.stdin.buffer.read(MAX_BYTES + 1))
    if action == "owner-preflight":
        if mirror is None:
            raise ValueError("missing independent mirror")
        git = _reader(mirror[0], trust.config()["git"], mirror[1])
        observation = _document(trust, request["observation"])
        if observation["number"] == 51:
            if prior is None:
                raise ValueError("missing canary journal")
            events, anchor = Path(prior[0]), Path(prior[1])
            for location in (events, anchor):
                require(not location.anchor.startswith(("//", "\\\\")), "network journal")
                _direct(location)
            _canary(trust, git, observation, Journal(events, anchor, pin), prior[2])
            retained_adoption(trust, _document(trust, observation["continuity"])["post"][0])
        else:
            require(prior is None, "unrelated canary journal")
        compare(git, observation, trust)
        return canonical(preflight(trust, request, datetime.now(UTC)))
    subject = preparation(trust, request, datetime.now(UTC))
    proof = _document(trust, request["personal_evidence"])
    retained_adoption(trust, _document(trust, proof["continuity"])["post"][0])
    return canonical(
        dict(
            mode="offline",
            action=action,
            subject=subject,
            authority_granted=False,
            retry=False,
        )
    )


def _audit(
    archive: str,
    action: str,
    enrollment: str,
    pin: str,
    ssh: str,
    vault: str,
    ledger: str,
    witness: str,
    tip: str,
) -> bytes:
    paths = [Path(p) for p in (enrollment, ssh, vault, ledger, witness)]
    require(
        sha(pin)
        and sha(tip)
        and all(p.is_absolute() and not p.anchor.startswith(("//", "\\\\")) for p in paths),
        "missing independent pins or local storage",
    )
    spec, verifier, storage, events, anchor = paths
    trust = Trust(_bytes(spec), pin, archive, verifier, storage)
    journal = Journal(events, anchor, pin)
    state = recover(trust, journal)
    same(state["tip"], tip, "unexpected recovery checkpoint")
    if "personal" in trust.config():
        records = journal.history()
        if records and records[0]["event"] == "canary-armed":
            retained_adoption(trust, _adoption(trust, records[0]["record"]["source"]))
    result = dict(
        mode="offline",
        event=state["event"],
        stopped=state["stopped"],
        sequence=state["sequence"],
        tip=tip,
        authority_granted=False,
        retry=False,
    )
    if action == "packet":
        journal.require_open()
        require(state["event"] == "challenge", "no pending challenge")
        row = journal.history()[-1]
        same(row["digest"], tip, "moved challenge")
        binding = row["record"]["binding"]
        keys = wire(sys.stdin.buffer.read(MAX_BYTES + 1))
        proof = verify_packet(trust, binding, _bundle(trust, keys, TECHNICAL), datetime.now(UTC))
        result.update(subject=digest(binding), packet=proof)
    same(recover(trust, journal), state, "recovery state changed")
    return canonical(result)


def main(archive_sha256: str, arguments: list[str]) -> None:
    """Output only the requested data or a fixed refusal, never raw input errors."""
    try:
        identity = _identity(archive_sha256)
        match arguments:
            case ["personal-plan"]:
                data = canonical(provision())
            case ["personal-trial", pin, vault]:
                storage = Path(vault)
                require(
                    sha(pin) and not storage.anchor.startswith(("//", "\\\\")), "invalid trial pins"
                )
                _direct(storage)
                trial = TrialCollector(pin, archive_sha256, storage).read()["trial"]
                same(trial["base"], wire(identity)["revision"], "wrong trial build")
                data = canonical(
                    dict(
                        mode="offline",
                        action="personal-trial",
                        collector=pin,
                        authority_granted=False,
                        deployment_ready=False,
                    )
                )
            case ["owner-handoff"]:
                proof = handoff(wire(sys.stdin.buffer.read(MAX_BYTES + 1)))
                data = canonical(dict(mode="offline", authority_granted=False, **proof))
            case ["identity"]:
                data = identity
            case ["policy"]:
                data = POLICY_BYTES
            case ["render", verifier, executor]:
                data = canonical(render(_app(verifier), _app(executor)))
            case ["transition", binary, expected, store, base, head, pin]:
                data = canonical(transition(_reader(binary, expected, store), base, head, pin=pin))
            case ["owner-history", binary, expected, store, ("50" | "51") as pr, base, head, pin]:
                data = canonical(
                    history(_reader(binary, expected, store), int(pr), base, head, pin=pin)
                )
            case [
                ("recover" | "packet") as action,
                enrollment,
                pin,
                ssh,
                vault,
                ledger,
                anchor,
                tip,
            ]:
                data = _audit(
                    archive_sha256, action, enrollment, pin, ssh, vault, ledger, anchor, tip
                )
            case ["owner-preflight", enrollment, pin, ssh, vault, binary, store]:
                data = _personal(
                    archive_sha256, "owner-preflight", enrollment, pin, ssh, vault, (binary, store)
                )
            case [
                "owner-preflight",
                enrollment,
                pin,
                ssh,
                vault,
                binary,
                store,
                ledger,
                witness,
                tip,
            ]:
                data = _personal(
                    archive_sha256,
                    "owner-preflight",
                    enrollment,
                    pin,
                    ssh,
                    vault,
                    (binary, store),
                    (ledger, witness, tip),
                )
            case ["personal-preparation", enrollment, pin, ssh, vault]:
                data = _personal(
                    archive_sha256, "personal-preparation", enrollment, pin, ssh, vault
                )
            case ["readback", verifier, executor]:
                data = _compare(_app(verifier), _app(executor))
            case _:
                raise ValueError("unknown command")
        sys.stdout.buffer.write(data)
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        RuntimeError,
        IndexError,
        OverflowError,
        StopIteration,
    ):
        raise SystemExit("offline diagnostic refused") from None
