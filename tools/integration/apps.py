"""One-effect App handlers for separate protected deployments.

Authenticated service bindings are supplied by the operator. The handler has
no general URL, shell, token, forwarding or retry interface. None of these
objects are instantiated by a project workflow or an engineering checkout.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from .attest import canonical
from .bootstrap import ACTIVATION, commissioning
from .controller import (
    AdoptionReader,
    _admin,
    _artifact,
    _bundle,
    _check_run,
    _checkpoint,
    _retained_scope,
    _utc,
    permit_record,
    recover,
)
from .journal import Journal, _bytes, _direct, _new
from .rules import ATTESTED, REPOSITORY, REPOSITORY_ID, Object, number, require
from .scope import POLICY, Git, digest, oid
from .trust import TECHNICAL, Trust, instant, same, stamp, wire
from .verify import subject, verify_packet


class Observations(AdoptionReader, Protocol):
    """Independent real-time readers outside the coordinator and the PR."""

    def current(self, pin: str) -> bool: ...
    def observe(self, pr: int) -> Object: ...
    def check(self, head: str) -> list[Object]: ...

    def claim_dispatch(self, repository_id: int, role: str, reservation: str, marker: str) -> bool:
        """Atomic create-only reservation across restarts, restored spools and replicas."""
        ...

    def dispatch(self, repository_id: int, role: str, reservation: str) -> str:
        """Read back the immutable independent reservation."""
        ...

    def claim_canary(self, repository_id: int, role: str, marker: str) -> bool:
        """Atomic first write to the independent repository-wide witness."""
        ...

    def canary(self, repository_id: int, role: str) -> str:
        """Read the immutable first reservation across installations."""
        ...


class Installation(Protocol):
    """Sealed single-App transport, provisioned outside the development account.

    Bind the grant to this dispatch and its actual installation, suppress
    redirects and retries. For a personal enrollment the sealed transport
    must retain the same installation from grant acquisition through send. Enforce
    the exact API origin, method and path again in the isolated transport.
    Finish all queueing before entering dispatch_window. Serialize that
    window with revocation, repository changes and local suspension. The
    immediate send must enforce expiry, keep the window until disposition
    and never enqueue, forward or retry. If serialization fails, do not send.
    Propagate window and dispatch failures, including on exit.
    Do not reveal credentials, response text or arbitrary headers.
    """

    def grant(self, reservation: str) -> Object: ...
    def dispatch_window(self, reservation: str) -> AbstractContextManager[None]: ...
    def send_now(
        self, reservation: str, method: str, path: str, body: bytes, expires: datetime
    ) -> Object: ...


def _epoch(trust: Trust, history: list[Object], binding: Object) -> list[int]:
    start = history[0]
    when = instant(start["utc"])
    initial = start["record"]
    source = initial["source"]
    scope = commissioning(trust, source, _bundle(trust, initial["receipts"], ACTIVATION), when)
    ids = _admin(trust, start, "activation", source["main"], digest(source), when)
    same(
        initial,
        {
            **scope,
            "source": source,
            "receipts": initial["receipts"],
            "rules": ids,
            "admin": initial["admin"],
        },
        "incorrect commissioning",
    )
    challenges = [e for e in history if e["event"] == "challenge"]
    expected = challenges[-1]["record"]
    same(
        expected,
        dict(
            challenge=binding["challenge"],
            binding=binding,
            review=wire(_artifact(trust, binding["observation"]))["review_id"],
        ),
        "wrong challenge",
    )
    for key in ("number", "head", "nonce"):
        require(
            len({e["record"]["challenge"][key] for e in challenges}) == len(challenges),
            "duplicate request",
        )
    if len(challenges) == 1:
        approved = initial["canary"]
        same(
            [binding["challenge"]["mode"], binding["pr"], binding["base"], binding["head"]],
            ["canary", approved["number"], approved["base"], approved["head"]],
            "wrong canary",
        )
    else:
        previous = history[challenges[-1]["seq"] - 2]
        same(
            [binding["challenge"]["mode"], previous["event"], previous["record"]["integrated"]],
            ["routine", "verified", binding["base"]],
            "wrong baseline",
        )
    return ids


@dataclass(frozen=True)
class Effect:
    trust: Trust
    journal: Journal
    git: Git
    reader: Observations
    app: Installation
    spool: Path
    clock: Callable[[], datetime] = _utc

    def _verify(self, permit: Object, role: str) -> tuple[Object, Object]:
        check = role == "verifier"
        event = "publishing" if check else "merging"
        recover(self.trust, self.journal)
        record = permit_record(self.trust, self.journal, permit, event=event, now=self.clock())
        history = self.journal.history()
        same(history[-1]["digest"], permit["reservation"], "stale journal")
        _retained_scope(self.trust, self.reader, history[0]["record"]["source"])
        binding = record["binding"]
        spec = self.trust.config()
        require(self.reader.current(self.trust.pin) is True, "revoked installation")
        _checkpoint(self.trust, binding)
        ids = _epoch(self.trust, history, binding)
        # The adapter may reuse an observation buffer between callbacks.
        current = wire(canonical(self.reader.observe(binding["pr"])))
        same(
            subject(self.trust, self.git, current, binding["challenge"]),
            binding,
            "changed integration",
        )
        receipts = _bundle(self.trust, record["receipts"], TECHNICAL)
        proof = verify_packet(self.trust, binding, receipts, self.clock())
        technical = dict(binding=binding, technical=proof, receipts=record["receipts"])
        external = digest(technical)
        reviewed = {**technical, "external": external}
        if check:
            same(self.reader.check(binding["head"]), [], "conflicting check")
        else:
            _check_run(self.reader, spec["apps"]["verifier"], binding, external, record["check"])
            published = history[-2]["record"]
            same(
                history[-3]["record"],
                {**reviewed, "admin": published["admin"]},
                "unbound publication",
            )
            reviewed["check"] = record["check"]
            same(published, {**reviewed, "admin": published["admin"]}, "mismatched check")
        same(record, {**reviewed, "admin": record["admin"]}, "bad intent")
        actual = _admin(
            self.trust,
            history[-1],
            "publish" if check else "merge",
            binding["base"],
            binding["observation"],
            self.clock(),
        )
        same(actual, ids, "rule identity changed")
        return record, current

    @contextmanager
    def _authorize(
        self, permit: Object, role: str, current: Object, record: Object, witness: str
    ) -> Iterator[tuple[datetime, datetime]]:
        reservation = permit["reservation"]
        binding = record["binding"]
        source = self.journal.history()[0]["record"]["source"]
        grant = wire(canonical(self.app.grant(reservation)))
        spec = self.trust.config()
        same(
            grant,
            dict(
                reservation=reservation,
                app_id=spec["apps"][role],
                **(
                    {"installation_id": spec["personal"][role + "_installation"]}
                    if "personal" in spec
                    else {}
                ),
                repository_ids=[REPOSITORY_ID],
                permissions=current["permissions"][role],
                isolated=True,
                active=True,
                issued=grant["issued"],
                expires=grant["expires"],
                epoch=spec["epoch"],
            ),
            "wrong installation grant",
        )
        first, last = instant(grant["issued"]), instant(grant["expires"])
        require(
            first <= self.clock() < last and (last - first).total_seconds() <= 3600,
            "invalid grant lifetime",
        )
        if role == "verifier":
            same(self.reader.check(binding["head"]), [], "conflicting check")
        else:
            _check_run(
                self.reader,
                spec["apps"]["verifier"],
                record["binding"],
                record["external"],
                record["check"],
            )
        same(digest(self.reader.observe(binding["pr"])), binding["observation"], "dispatch drift")
        require(self.reader.current(self.trust.pin) is True, "revoked dispatch")
        _checkpoint(self.trust, record["binding"])
        packets = _bundle(self.trust, record["receipts"], TECHNICAL)
        same(
            verify_packet(self.trust, record["binding"], packets, self.clock()),
            record["technical"],
            "changed proofs",
        )
        # Recheck prior verified records after grant acquisition. The final
        # permit check below binds this observation to the still-current tip.
        recover(self.trust, self.journal)
        _retained_scope(self.trust, self.reader, source)
        same(
            self.reader.canary(REPOSITORY_ID, role),
            witness,
            "canary witness changed before dispatch",
        )
        # Burn the one-use intent in an independent service. A local spool
        # alone cannot prevent retry after an interrupted storage rollback.
        ticket = digest(permit)
        require(
            self.reader.claim_dispatch(REPOSITORY_ID, role, reservation, ticket) is True,
            "unwitnessed or previously used dispatch",
        )
        with self.app.dispatch_window(reservation):
            same(
                self.reader.dispatch(REPOSITORY_ID, role, reservation),
                ticket,
                "dispatch witness drift",
            )
            # Even the independent ticket service may have blocked while evidence
            # became unavailable. Fail closed with the ticket spent in that case.
            recover(self.trust, self.journal)
            _retained_scope(self.trust, self.reader, source)
            same(
                self.reader.canary(REPOSITORY_ID, role),
                witness,
                "canary witness changed during reservation",
            )
            # Replay may outlast a review or a hosted check. Read both again
            # before the final clock and permit checks. The live repository
            # rules remain responsible for atomic enforcement during the send.
            if role == "verifier":
                same(self.reader.check(binding["head"]), [], "conflicting check")
            else:
                _check_run(
                    self.reader,
                    spec["apps"]["verifier"],
                    binding,
                    record["external"],
                    record["check"],
                )
            fresh = self.reader.observe(binding["pr"])
            same(digest(fresh), binding["observation"], "dispatch changed during replay")
            require(self.reader.current(self.trust.pin) is True, "revoked dispatch")
            admin = wire(_artifact(self.trust, record["admin"]))["payload"]
            tip = self.journal.history()[-1]
            same(tip["digest"], reservation, "reservation drift")
            live = timedelta(seconds=POLICY["maximum_live_seconds"])
            windows = [(first, last)]
            for start, duration in (
                (tip["utc"], live),
                (admin["subject"]["requested"], live),
                (
                    binding["challenge"]["issued"],
                    timedelta(seconds=POLICY["maximum_receipt_seconds"]),
                ),
            ):
                issued = instant(start)
                windows.append((issued, issued + duration))
            now = self.clock()
            require(first <= now < last, "expired grant")
            for payload in [admin, *(wire(raw)["payload"] for raw in packets.values())]:
                windows.append((instant(payload["issued"]), instant(payload["expires"])))
                require(
                    instant(payload["issued"]) <= now < instant(payload["expires"]),
                    "expired dispatch proof",
                )
            require(
                0
                <= (now - instant(admin["subject"]["requested"])).total_seconds()
                < POLICY["maximum_live_seconds"]
                and 0
                <= (now - instant(record["binding"]["challenge"]["issued"])).total_seconds()
                < POLICY["maximum_receipt_seconds"],
                "expired authorization",
            )
            permit_record(
                self.trust,
                self.journal,
                permit,
                event="publishing" if role == "verifier" else "merging",
                now=now,
            )
            yield max(a for a, _ in windows), min(b for _, b in windows)

    def _canary(self, role: str, record: Object, reservation: str) -> str:
        """Use one immutable slot per service across every enrollment and restart."""
        history = self.journal.history()
        event = "publishing" if role == "verifier" else "merging"
        first = next(entry for entry in history if entry["event"] == event)
        marker = self.spool / "canary-reservation.json"
        data = canonical(
            dict(
                repository_id=REPOSITORY_ID,
                role=role,
                enrollment=self.trust.pin,
                commissioning=history[0]["digest"],
                reservation=first["digest"],
                intent=digest(first["record"]),
                binding=digest(first["record"]["binding"]),
            )
        )
        if record["binding"]["challenge"]["mode"] == "canary":
            require(first["digest"] == reservation, "canary was already used")
            _new(marker, data)
            require(
                self.trust.config()["epoch"] == 1
                and self.reader.claim_canary(REPOSITORY_ID, role, hashlib.sha256(data).hexdigest())
                is True,
                "unwitnessed or previously reserved repository canary",
            )
        else:
            complete = next((entry for entry in history if entry["event"] == "verified"), None)
            require(
                complete is not None
                and complete["record"]["mode"] == "canary"
                and complete["record"]["candidate"] == first["record"]["binding"]["head"],
                "missing completed canary",
            )
        require(_bytes(marker) == data, "missing or changed canary reservation")
        witness = hashlib.sha256(data).hexdigest()
        same(self.reader.canary(REPOSITORY_ID, role), witness, "unexpected canary witness")
        return witness

    def _dispatch(self, raw: bytes, role: str) -> Object:
        _direct(self.spool)
        for d in (self.trust.vault, self.journal.ledger, self.journal.witness):
            require(
                not self.spool.samefile(d)
                and d not in self.spool.parents
                and self.spool not in d.parents,
                "shared App custody",
            )
        attempt = secrets.token_hex(32)

        def note(event: str) -> None:
            _new(
                self.spool / (attempt + "-" + event),
                canonical(
                    dict(
                        role=role,
                        event=event,
                        utc=stamp(self.clock()),
                        attempt=attempt,
                        input=hashlib.sha256(raw).hexdigest(),
                    )
                ),
            )

        note("requested")
        try:
            require(role in {"verifier", "executor"}, "unrecognized effect")
            permit = wire(raw)
            record, current = self._verify(permit, role)
            reservation = permit["reservation"]
            # An interruption, rejection or timeout after this point burns the slot.
            _new(self.spool / reservation, canonical(dict(attempt=attempt, role=role)))
            witness = self._canary(role, record, reservation)
            binding = record["binding"]
            prefix = "/repos/" + REPOSITORY
            if role == "verifier":
                method, path = "POST", prefix + "/check-runs"
                body = dict(
                    name=ATTESTED,
                    head_sha=binding["head"],
                    external_id=record["external"],
                    status="completed",
                    conclusion="success",
                )
            else:
                method, path = "PUT", prefix + f"/pulls/{binding['pr']}/merge"
                body = dict(sha=binding["head"], merge_method="merge")
            payload = canonical(body)
            confirmed = False
            with self._authorize(permit, role, current, record, witness) as (earliest, expires):
                self.journal.require_open()
                require(earliest <= self.clock() < expires, "expired dispatch window")
                # The transport may reuse its response buffer on window exit.
                result = wire(
                    canonical(self.app.send_now(reservation, method, path, payload, expires))
                )
                require(earliest <= self.clock() < expires, "late dispatch confirmation")
                confirmed = True
            # An adapter can suppress an exception or stall during cleanup.
            require(confirmed and earliest <= self.clock() < expires, "unconfirmed dispatch")
            if role == "verifier":
                same(
                    result,
                    dict(
                        **body,
                        id=result["id"],
                        status_code=201,
                        app_id=self.trust.config()["apps"][role],
                    ),
                    "check failed",
                )
                require(number(result["id"]), "invalid check response")
            else:
                same(result, dict(merged=True, sha=result["sha"], status_code=200), "merge failed")
                require(
                    oid(result["sha"]) and result["sha"] not in binding["parents"],
                    "wrong merge identity",
                )
            note("returned")
            return result
        except Exception:
            note("denied-or-uncertain")
            raise


class CheckApp(Effect):
    def publish(self, permit: bytes) -> int:
        value: int = self._dispatch(permit, "verifier")["id"]
        return value


class MergeApp(Effect):
    def merge(self, permit: bytes) -> str:
        value: str = self._dispatch(permit, "executor")["sha"]
        return value
