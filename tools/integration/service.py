"""Protected installation interfaces. No transport credentials or candidate execution."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from .attest import canonical
from .bootstrap import (
    TrialCollector,
    _document,
    adopted_workflow,
    application_expiry,
    preparation,
    trial_evidence,
    verify_completion,
)
from .controller import (
    _adoption,
    _artifact,
    _bundle,
    _checkpoint,
    _fresh_hosted,
    _post_state,
    _retain,
    _witness,
    recover,
)
from .inspection import retained_adoption, verify_integration
from .journal import Journal, _bytes, _direct, _new
from .owner import _subject as _owner_subject
from .rules import ATTESTED, MAIN, REPOSITORY_ID, Object, number, require
from .scope import POLICY, POLICY_HASH, Git, _workflow, digest, oid, sha
from .trust import APPLICATIONS, TECHNICAL, Trust, fields, instant, same, stamp, wire
from .validation import _repeat
from .verify import subject, trusted_reader, verify_packet


class Reader(Protocol):
    """Read through an independently installed, authenticated observer."""

    def current(self, pin: str) -> bool: ...
    def observe(self, pr: int) -> Object: ...
    def check(self, head: str) -> list[Object]: ...


def trial_probe(
    trust: Trust | TrialCollector,
    trial: int,
    head: str,
    start: datetime,
    observe: Callable[[str], bytes],
    clock: Callable[[], datetime],
) -> Object:
    """Collect a pre-commissioning trial without reaching the production coordinator.

    The protected trial operator provides a dedicated reader of four independently
    produced trial observations. No installation credential or write interface here.
    """
    if isinstance(trust, TrialCollector):
        spec = trust.read()
        same(
            [trial, head],
            [spec["trial"]["repository_id"], spec["trial"]["head"]],
            "wrong trial collector target",
        )
    else:
        spec = trust.config()
        require("personal" not in spec, "separate trial collector required")
    require(
        number(trial)
        and trial != REPOSITORY_ID
        and oid(head)
        and instant(spec["activated_after"]) <= start <= clock(),
        "invalid isolated trial",
    )
    references: Object = {}
    for case in ("complete", "failed", "incomplete", "replay"):
        observed = wire(observe(case))
        references[case] = _retain(trust, observed)
    check = _document(trust, references["complete"])["check"]
    require(number(check), "missing successful trial check")
    probe = dict(
        repository_id=trial,
        head=head,
        observed_at=stamp(clock()),
        check=check,
        app=spec["apps"]["verifier"],
        context=ATTESTED,
        policy=POLICY_HASH,
        archive=trust.archive_sha256,
        complete="success",
        failed="denied",
        incomplete="denied",
        replay="denied",
        required=False,
        observations=references,
        **({"collector": trust.pin} if isinstance(trust, TrialCollector) else {}),
    )
    trial_evidence(trust, probe, trial, start)
    return probe


def capture(
    trust: Trust, binding: Object, run_proof: Object, events: list[bytes], now: datetime
) -> Object:
    """Retain observed outcomes and validate a complete unsigned run before signing.

    The protected observer supplies one canonical envelope per actual operation.
    Retain failures before validation. Neither the candidate nor this service signs.
    """
    spec = trust.config()
    binding = wire(canonical(binding))
    metadata = fields(run_proof, "class", "cpu_only", "isolated", "run", "regression", "coverage")
    role = metadata["run"]["role"]
    require(role in ("validation", "behavior", "compatibility"), "wrong producer")
    references = [_retain(trust, wire(raw)) for raw in events]
    require(len(set(references)) == len(references), "repeated observation")
    index: Object = {}
    entries = []
    for name, key in zip(POLICY["mandatory_gates"], references, strict=True):
        item = fields(wire(_artifact(trust, key)), "record", "status", "skips", "exceptions")
        record = item["record"]
        entries.append(record)
        index[name] = dict(
            status=item["status"],
            artifact=digest(record),
            skips=item["skips"],
            exceptions=item["exceptions"],
        )
    result = dict(**metadata, gate_log=_retain(trust, dict(entries=entries)), gates=index)
    legacy = None
    if binding["challenge"]["mode"] == "owner-preflight":
        # Only the independently reconstructed scope and native base collection
        # can select this path. A run supplies neither a baseline nor an exception.
        stamp(now)
        checked, legacy = _owner_subject(trust, binding["observation"], now)
        same(binding, checked, "unverified owner capture")
        binding = checked
    else:
        require(
            binding["challenge"]["mode"] in ("canary", "routine")
            and number(binding["pr"])
            and binding["pr"] >= spec["first_pr"]
            and binding["lane"] in POLICY["allowed_lanes"],
            "ineligible capture route",
        )
    _repeat(trust, binding, result, role, set(), now, owner_baseline=legacy)
    return result


@dataclass(frozen=True)
class EvidenceService:
    """Stateless read-only check before a coordinator may reserve publication.

    A request selects an existing challenge and four private receipt digests only. The
    response is diagnostic. Only the separately installed CheckApp can post a check.
    """

    trust: Trust
    journal: Journal
    git: Git
    reader: Reader
    clock: Callable[[], datetime]

    def retained_adoption(self, address: str) -> str:
        """Return a historical scope only after re-reading the custodian's vault."""
        require(self.reader.current(self.trust.pin) is True, "revoked deployment")
        return retained_adoption(self.trust, address)

    def evaluate(self, raw: bytes) -> bytes:
        request = fields(wire(raw), "enrollment", "challenge_tip", "receipts")
        trust = self.trust
        require(
            request["enrollment"] == trust.pin and self.reader.current(trust.pin) is True,
            "revoked or foreign enrollment",
        )
        self.journal.require_open()
        state = recover(trust, self.journal)
        require(
            state["event"] == "challenge" and state["tip"] == request["challenge_tip"],
            "stale or consumed challenge",
        )
        history = self.journal.history()
        if "personal" in trust.config():
            self.retained_adoption(_adoption(trust, history[0]["record"]["source"]))
        row = history[-1]
        same(row["digest"], state["tip"], "moved challenge")
        binding = row["record"]["binding"]
        _checkpoint(trust, binding)
        actual = self.reader.observe(binding["pr"])
        same(subject(trust, self.git, actual, binding["challenge"]), binding, "stale evidence")
        packets = _bundle(trust, request["receipts"], TECHNICAL)
        proof = verify_packet(trust, binding, packets, self.clock())
        same(self.reader.check(binding["head"]), [], "occupied check context")
        same(
            digest(self.reader.observe(binding["pr"])), binding["observation"], "changed candidate"
        )
        require(self.reader.current(trust.pin) is True, "revoked during verification")
        same(self.journal.status()["tip"], state["tip"], "moved journal")
        same(verify_packet(trust, binding, packets, self.clock()), proof, "changed evidence")
        same(self.reader.check(binding["head"]), [], "occupied check context")
        same(
            digest(self.reader.observe(binding["pr"])), binding["observation"], "changed candidate"
        )
        require(self.reader.current(trust.pin) is True, "revoked before result")
        same(self.journal.status()["tip"], state["tip"], "moved journal")
        self.journal.require_open()
        # The remote observations may consume what remained of the signed window.
        now = self.clock()
        require(
            0
            <= (now - instant(binding["challenge"]["issued"])).total_seconds()
            < POLICY["maximum_receipt_seconds"],
            "expired challenge",
        )
        for raw_packet in packets.values():
            payload = wire(raw_packet)["payload"]
            require(
                instant(payload["issued"]) <= now < instant(payload["expires"]),
                "expired evidence",
            )
        return canonical(dict(subject=digest(binding), packet=proof, authority_granted=False))


def _active_main(trust: Trust, git: Git, main: str) -> None:
    """Require the independently mirrored main and its only workflow before installation."""
    trusted_reader(trust, git)
    require(
        git.read("rev-parse", "--is-bare-repository").strip() == b"true"
        and git.read("rev-parse", "--is-shallow-repository").strip() == b"false",
        "invalid owner Git reader",
    )
    target = git.read("rev-parse", "--verify", MAIN + "^{commit}").decode().strip()
    require(target == main and oid(target), "unapproved main")
    spec = trust.config()
    if "personal" in spec:
        prior = POLICY["workflow_predecessor"]["base"]
        head = spec["deployment"]["revision"]
        verify_integration(
            git,
            dict(
                main=main,
                parents=[prior, head],
                base=prior,
                head=head,
                tree=spec["deployment"]["tree"],
            ),
        )
    same(
        dict(main=target, path=POLICY["workflow"], sha256=_workflow(git, target)),
        adopted_workflow(main),
        "unadopted workflow",
    )


@dataclass(frozen=True)
class Reservations:
    """Create-only witness for the independent reader, outside either App spool.

    An installation must provide a single protected namespace for the repository
    across all enrollments. A missing store must never be initialized on demand.
    """

    root: Path

    def reserve_bootstrap(
        self,
        trust: Trust,
        request: Object,
        current_settings: Callable[[], Object],
        clock: Callable[[], datetime],
        *,
        git: Git,
    ) -> str:
        """Owner installation only. Consume once, even if application never completes."""
        _direct(self.root)
        require(
            self.root != trust.vault
            and self.root not in trust.vault.parents
            and trust.vault not in self.root.parents,
            "shared reservation storage",
        )
        request = wire(canonical(request))
        started = clock()
        subject_digest = preparation(trust, request, started)
        _active_main(trust, git, request["main"])
        # Consume before the first external settings read. Even a timeout on that read
        # leaves a durable incident, without a usable application permit.
        intent = self.root / f"{REPOSITORY_ID}-attempted"
        command = canonical(dict(request=digest(request), started=stamp(started)))
        _new(intent, command)
        same(digest(current_settings()), request["backup"], "settings changed after backup")
        same(digest(current_settings()), request["backup"], "settings changed at reservation")
        _active_main(trust, git, request["main"])
        now = clock()
        require(started <= now, "bootstrap clock regressed")
        same(preparation(trust, request, now), subject_digest, "preparation changed")
        marker = self.root / f"{REPOSITORY_ID}-bootstrap"
        expires = application_expiry(trust, request)
        payload = canonical(
            dict(
                subject=subject_digest,
                request=digest(request),
                reserved_at=stamp(now),
                expires=expires,
            )
        )
        _new(marker, payload)
        require(_bytes(intent) == command, "lost bootstrap attempt")
        require(_bytes(marker) == payload, "lost bootstrap witness")
        key = _retain(trust, wire(payload))
        require(now <= clock() < instant(expires), "expired bootstrap permit")
        _new(self.root / f"{REPOSITORY_ID}-ready", key.encode("ascii"))
        return key

    def complete_bootstrap(self, trust: Trust, source: Object, now: datetime) -> None:
        """Publish the independent completion record once. A partial write stops commissioning."""
        _direct(self.root)
        request = wire(_artifact(trust, source["preparation"]))
        completion = fields(wire(_artifact(trust, source["completion"])), "reservation", "receipt")
        marker = self.root / f"{REPOSITORY_ID}-bootstrap"
        require(
            _bytes(marker) == _artifact(trust, completion["reservation"]), "missing reservation"
        )
        require(
            _bytes(self.root / f"{REPOSITORY_ID}-ready")
            == completion["reservation"].encode("ascii"),
            "interrupted bootstrap reservation",
        )
        verify_completion(trust, source, request, now)
        _new(self.root / f"{REPOSITORY_ID}-completed", canonical(completion))

    def bootstrap_witness(self, repository_id: int) -> str:
        _direct(self.root)
        require(repository_id == REPOSITORY_ID, "wrong repository")
        completion = fields(
            wire(_bytes(self.root / f"{repository_id}-completed")), "reservation", "receipt"
        )
        marker = wire(_bytes(self.root / f"{repository_id}-bootstrap"))
        same(digest(marker), completion["reservation"], "bootstrap witness drift")
        require(
            _bytes(self.root / f"{repository_id}-ready") == digest(marker).encode("ascii"),
            "incomplete owner witness",
        )
        return digest(completion)

    def _path(self, repository_id: int, role: str, slot: str) -> Path:
        _direct(self.root)
        require(
            repository_id == REPOSITORY_ID
            and role in APPLICATIONS
            and (slot == "canary" or sha(slot)),
            "invalid witness key",
        )
        return self.root / f"{repository_id}-{role}-{slot}"

    def _claim(self, repository_id: int, role: str, slot: str, marker: str) -> bool:
        require(sha(marker), "invalid reservation")
        path = self._path(repository_id, role, slot)
        try:
            _new(path, marker.encode("ascii"))
        except FileExistsError:
            return False
        return True

    def _read(self, repository_id: int, role: str, slot: str) -> str:
        value = _bytes(self._path(repository_id, role, slot)).decode("ascii")
        require(sha(value), "invalid stored witness")
        return value

    def claim_canary(self, repository_id: int, role: str, marker: str) -> bool:
        return self._claim(repository_id, role, "canary", marker)

    def canary(self, repository_id: int, role: str) -> str:
        return self._read(repository_id, role, "canary")

    def claim_dispatch(self, repository_id: int, role: str, reservation: str, marker: str) -> bool:
        require(sha(reservation), "invalid dispatch")
        return self._claim(repository_id, role, reservation, marker)

    def dispatch(self, repository_id: int, role: str, reservation: str) -> str:
        require(sha(reservation), "invalid dispatch")
        return self._read(repository_id, role, reservation)


def reconcile(
    trust: Trust,
    journal: Journal,
    tip: str,
    readers: dict[str, Callable[[Object], bytes]],
    clock: Callable[[], datetime],
) -> Object:
    """Read-only reconciliation after a possibly effective merge. No retry or stage change."""
    state = recover(trust, journal)
    require(
        state["tip"] == tip
        and state["event"] in {"merging", "post-check", "recording", "suspended"},
        "unexpected recovery state",
    )
    history = journal.history()
    require(history[-1]["digest"] == tip, "history drift")
    # Only inspect the last candidate. Never reuse an earlier successful merge.
    start = max((i for i, entry in enumerate(history) if entry["event"] == "challenge"), default=-1)
    require(start >= 0, "no candidate")
    pending = history[start:]
    require(
        any(e["event"] == "merging" for e in pending)
        and all(e["event"] != "verified" for e in pending),
        "no unresolved merge",
    )
    binding = pending[0]["record"]["binding"]
    fields(readers, "administration", "recovery")
    started = sampled = clock()
    require(started >= instant(history[-1]["utc"]), "recovery predates incident")
    request = dict(
        kind="reconcile",
        repository_id=REPOSITORY_ID,
        enrollment=trust.pin,
        tip=tip,
        pr=binding["pr"],
        base=binding["base"],
        head=binding["head"],
        requested=stamp(started),
        nonce=secrets.token_hex(32),
    )
    snapshots: list[Object] = []
    proofs: Object = {}
    deadlines = []
    for role in ("administration", "recovery"):
        raw = readers[role](wire(canonical(request)))
        now = clock()
        require(now >= sampled, "recovery clock regressed")
        sampled = now
        answer = trust.receipt(
            raw,
            role,
            request,
            sampled,
            maximum_age=POLICY["maximum_live_seconds"],
            earliest=instant(request["requested"]),
        )
        result = fields(answer, "observation")["observation"]
        require(type(result) is dict, "unavailable readback")
        snapshots.append(result)
        proofs[role] = digest(wire(raw))
        deadlines.append(instant(wire(raw)["payload"]["expires"]))
    after = snapshots[0]
    same(after, snapshots[1], "inconsistent merge observations")
    result = "unresolved"
    if after.get("merged") is True:
        integrated = after["merge_commit"]
        require(oid(integrated) and integrated not in binding["parents"], "ambiguous merge")
        recorded = [e["record"]["integrated"] for e in pending if e["event"] == "post-check"]
        require(not recorded or recorded == [integrated], "different merge")
        _post_state(after, binding, integrated)
        _fresh_hosted(trust, history[: start + 1], after["hosted"])
        for event in pending:
            if event["event"] == "recording":
                same(event["record"]["after"], digest(after), "recorded observation changed")
        _witness(trust, after)
        result = "observed-merged"
    elif after.get("merged") is False:
        same(
            after,
            dict(
                repository_id=REPOSITORY_ID,
                pr=binding["pr"],
                head=binding["head"],
                main=binding["base"],
                merged=False,
                merge_commit=None,
            ),
            "unresolved references",
        )
        require(not any(e["event"] == "post-check" for e in pending), "contradictory merge")
        result = "observed-unmerged"
    snapshot = digest(after)
    same(recover(trust, journal), state, "recovery changed")
    # Each observer must already have archived the exact signed bytes.
    # This read-only operation can neither create nor repair a receipt.
    for key in proofs.values():
        _artifact(trust, key)
    now = clock()
    require(
        sampled <= now < min(deadlines)
        and (now - started).total_seconds() < POLICY["maximum_live_seconds"],
        "expired recovery readback",
    )
    return dict(
        tip=tip,
        observation=snapshot,
        attestations=proofs,
        outcome=result,
        retry=False,
        authority_granted=False,
    )
