"""Coordinator for protected installations only. No token storage or candidate execution.

Each call is a separate bounded operation. Trusted services provide the live
observations, independently checked permission grants and two single-purpose
App operations. No method accepts a repository name, REST path or script from a PR.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from . import verify
from .attest import canonical
from .bootstrap import ACTIVATION, TrialCollector, application_expiry, commissioning, readback
from .journal import Journal, _direct, _new
from .rules import ATTESTED, REPOSITORY, REPOSITORY_ID, Object, number, require
from .scope import POLICY, Git, digest, oid
from .trust import TECHNICAL, Trust, fields, instant, rehash, same, stamp, wire
from .validation import _base_collection
from .verify import hosted, subject, verify_packet


class AdoptionReader(Protocol):
    def retained_adoption(self, address: str) -> str:
        """Rehash the historical Git archive independently and return the verified scope."""
        ...


class Services(AdoptionReader, Protocol):
    """Authenticated RPCs, each with its own scope. No generic write or token API."""

    def bootstrap_witness(self, repository_id: int) -> str:
        """Read the completed reservation digest from independent owner custody."""
        ...

    def current(self, pin: str) -> bool:
        """Independent real-time revocation and installation integrity check."""
        ...

    def observe(self, pr: int) -> Object:
        """Direct current PR and main, checks and reviews. No cached PR body or workflow data."""
        ...

    def attest_admin(self, request: Object) -> bytes:
        """An isolated reader independently reconstructs the requested live snapshot."""
        ...

    def check(self, head: str) -> list[Object]:
        """All runs with the required evidence name and any colliding statuses."""
        ...

    def publish(self, permit: Object) -> int:
        """Dedicated check App. Reverify the one outstanding journal reservation locally."""
        ...

    def merge(self, permit: Object) -> str:
        """Separate merge App. Recheck live base, SHA and authorization at dispatch."""
        ...

    def integrated(self, pr: int) -> Object:
        """Return real main, merge object, PR disposition and completed post-merge checks."""
        ...

    def record_window(self, reservation: str) -> AbstractContextManager[None]:
        """Finish queueing, then serialize the write with suspension, revocation and updates."""
        ...

    def record(self, receipt: Object, reservation: str, expires: datetime) -> Object:
        """Commit once under the same lock. Recheck reservation and expiry at the write."""
        ...


def _utc() -> datetime:
    return datetime.now(UTC)


def _receipt_hashes(receipts: dict[str, bytes]) -> Object:
    return {role: hashlib.sha256(raw).hexdigest() for role, raw in receipts.items()}


def _artifact(trust: Trust, key: str) -> bytes:
    rehash(trust.vault, key)
    data = (trust.vault / key).read_bytes()
    require(hashlib.sha256(data).hexdigest() == key, "artifact changed")
    return data


def _bundle(trust: Trust, inventory: Object, roles: tuple[str, ...]) -> dict[str, bytes]:
    return {k: _artifact(trust, v) for k, v in fields(inventory, *roles).items()}


def _admin(
    trust: Trust, entry: Object, kind: str, main: str, observation: str, now: datetime
) -> list[int]:
    raw = _artifact(trust, entry["record"]["admin"])
    request = fields(
        wire(raw)["payload"]["subject"],
        "kind",
        "requested",
        "nonce",
        "prior",
        "main",
        "observation",
    )
    same(
        [request[k] for k in ("kind", "prior", "main", "observation")],
        [kind, entry["prior"], main, observation],
        "wrong administrative proof",
    )
    require(
        instant(request["requested"]) <= instant(entry["utc"]) <= now
        and 0
        <= (now - instant(request["requested"])).total_seconds()
        < POLICY["maximum_live_seconds"],
        "expired administrative request",
    )
    return list(readback(trust, request, raw, now))


def _retain(trust: Trust | TrialCollector, item: Object) -> str:
    """Append validated public metadata to protected, content-addressed storage."""
    _direct(trust.vault)
    data = canonical(item)
    wire(data)
    key = digest(item)
    path = trust.vault / key
    if not path.exists():
        _new(path, data)
    rehash(trust.vault, key)
    return key


def _checkpoint(trust: Trust, binding: Object) -> None:
    for key in ("scope", "observation"):
        rehash(trust.vault, binding[key])


def _cause(exc: Exception) -> tuple[str, int]:
    # Never copy exception text, arbitrarily supplied types, paths or arguments.
    code = "internal"
    for kind, label in (
        (TimeoutError, "timeout"),
        (ConnectionError, "connection"),
        (OSError, "storage-or-transport"),
        (KeyError, "missing-field"),
        (TypeError, "type"),
        (ValueError, "refusal"),
    ):
        if isinstance(exc, kind):
            code = label
            break
    source = exc.__traceback__
    line = 0
    while source is not None:
        if source.tb_frame.f_code.co_filename == _cause.__code__.co_filename:
            line = source.tb_lineno
        source = source.tb_next
    return code, line


def _closeout(trust: Trust, receipt: Object, result: Object) -> None:
    """Verify four distinct, linked private projections of this integration."""
    fields(result, "binding", "registry", "requirements", "progress", "baseline", "recovery")
    baseline = receipt["integrated"]
    binding = digest(receipt)
    same([result["binding"], result["baseline"]], [binding, baseline], "wrong closeout")
    roles = {
        "registry": dict(pr=receipt["pr"], audit=receipt["audit"], evidence=receipt["evidence"]),
        "requirements": dict(tree=receipt["tree"], policy=receipt["policy"], dispositions=[]),
        "progress": dict(
            candidate=receipt["candidate"],
            parents=receipt["parents"],
            post_check=receipt["after"],
            registry=result["registry"],
            requirements=result["requirements"],
        ),
        "recovery": dict(
            progress=result["progress"],
            registry=result["registry"],
            requirements=result["requirements"],
            mode="read-only",
            resume=False,
        ),
    }
    for name, data in roles.items():
        same(
            wire(_artifact(trust, result[name])),
            dict(
                version=1,
                role=name,
                repository=REPOSITORY,
                binding=binding,
                baseline=baseline,
                data=data,
            ),
            "invalid or substituted closeout document",
        )


def _claim(identities: set[int], value: int, label: str) -> None:
    require(number(value) and value not in identities, f"invalid or reused {label}")
    identities.add(value)


def _fresh_identity(
    trust: Trust, history: list[Object], event: str, key: str, identity: int
) -> None:
    previous: set[int] = set()
    if "personal" in trust.config():
        source = history[0]["record"]["source"]
        original = wire(_artifact(trust, _adoption(trust, source)))
        _claim(previous, original[key], key)
        _claim(previous, _trial_identity(trust, source)[key], key)
    for entry in history:
        if entry["event"] == event:
            _claim(previous, entry["record"][key], key)
    _claim(previous, identity, key)


def _safe_post(value: Object) -> Object:
    """Keep only bounded public identifiers and protocol values, even on failure."""
    from .rules import HOSTED
    from .scope import sha

    def identifiers(item: object) -> bool:
        return type(item) is str and len(item) == 40 and not (set(item) - set("0123456789abcdef"))

    def accepted(item: object, allowed: tuple[str, ...]) -> bool:
        return type(item) is str and item in allowed

    def count(item: object) -> bool:
        return type(item) is int and 0 <= item < 2**53

    def flag(item: object) -> bool:
        return type(item) is bool

    def outcome(item: object) -> bool:
        return accepted(
            item,
            (
                "success",
                "failure",
                "neutral",
                "skipped",
                "cancelled",
                "timed_out",
                "stale",
                "action_required",
                "startup_failure",
            ),
        )

    def status(item: object) -> bool:
        return accepted(
            item, ("queued", "pending", "in_progress", "completed", "waiting", "requested")
        )

    def job(item: object) -> bool:
        return subset(
            item,
            dict(
                id=count,
                name=lambda v: accepted(v, HOSTED),
                app=count,
                run=count,
                attempt=count,
                head=identifiers,
                conclusion=outcome,
                status=status,
                skips=count,
            ),
        )

    def run(item: object) -> bool:
        return subset(
            item,
            dict(
                workflow=lambda v: accepted(v, (POLICY["workflow"],)),
                workflow_sha256=sha,
                event=lambda v: accepted(v, ("push", "pull_request")),
                run=count,
                attempt=count,
                jobs=lambda v: type(v) is list and len(v) <= len(HOSTED) and all(job(j) for j in v),
                head=identifiers,
                base=identifiers,
                tree=identifiers,
                status=status,
                conclusion=outcome,
                tested=identifiers,
                app=count,
                repository_id=count,
            ),
        )

    def subset(item: object, schema: dict[str, Callable[[object], bool]]) -> bool:
        return (
            type(item) is dict
            and len(item) <= len(schema)
            and all(type(k) is str and k in schema and schema[k](v) for k, v in item.items())
        )

    schema: dict[str, Callable[[object], bool]] = dict(
        repository_id=count,
        main=identifiers,
        merged=flag,
        pr=count,
        head=identifiers,
        head_ref_tip=identifiers,
        parents=lambda v: type(v) is list and len(v) <= 2 and all(identifiers(p) for p in v),
        tree=identifiers,
        merge_commit=identifiers,
        hosted=run,
        receipt=sha,
        protected=flag,
        method=lambda v: accepted(v, ("merge", "squash", "rebase")),
    )
    if subset(value, schema):
        return value
    retained = {
        k: value[k]
        for k, check in schema.items()
        if type(value) is dict and k in value and check(value[k])
    }
    return dict(version=1, failure="malformed-integration-observation", retained=retained)


def _witness(trust: Trust, after: Object) -> None:
    body = {k: v for k, v in after.items() if k != "receipt"}
    same(
        wire(_artifact(trust, after["receipt"])),
        dict(version=1, role="post-merge", repository=REPOSITORY, observation=body),
        "wrong post-merge witness",
    )


def _claim_hosted(run: Object, runs: set[int], jobs: set[int]) -> None:
    """A hosted run or job cannot witness another event, even on a later attempt."""
    current = {job["id"] for job in run["jobs"]}
    require(run["run"] not in runs and jobs.isdisjoint(current), "reused hosted run or job")
    runs.add(run["run"])
    jobs.update(current)


def _commission_session(trust: Trust, source: Object) -> Object:
    request = wire(_artifact(trust, source["preparation"]))
    evidence = wire(_artifact(trust, request["personal_evidence"]))
    return wire(_artifact(trust, evidence["continuity"]))


def _adoption(trust: Trust, source: Object) -> str:
    """The witnessed governance result used to commission this service."""
    (address,) = _commission_session(trust, source)["post"]
    return str(address)


def _retained_scope(trust: Trust, reader: AdoptionReader, source: Object) -> None:
    if "personal" in trust.config():
        address = _adoption(trust, source)
        adoption = wire(_artifact(trust, address))
        request = wire(_artifact(trust, adoption["request"]))
        scope = wire(_artifact(trust, request["observation"]))["scope"]
        same(reader.retained_adoption(address), scope, "unverified retained adoption")


def _trial_identity(trust: Trust, source: Object) -> Object:
    """Read the exact trial identities covered by the verified commissioning packet."""
    evidence = source["evidence"]

    def stimulus(name: str) -> Object:
        row = wire(_artifact(trust, evidence[name]["evidence"]))
        return dict(row["result"]["stimulus"])

    reviewed = stimulus("owner-merge")
    return dict(
        hosted=reviewed["hosted"],
        review=reviewed["review"],
        check=reviewed["evidence"]["check"],
        alternate=stimulus("alternate-workflow")["run"],
    )


def _adoption_hosted(trust: Trust, source: Object, runs: set[int], jobs: set[int]) -> None:
    if "personal" in trust.config():
        adoption = wire(_artifact(trust, _adoption(trust, source)))
        _claim_hosted(adoption["pull_request"], runs, jobs)
        _claim_hosted(adoption["hosted"], runs, jobs)
        trial = _trial_identity(trust, source)
        _claim_hosted(trial["hosted"], runs, jobs)
        _claim(runs, trial["alternate"], "hosted run or job")


def _adoption_collection(trust: Trust, adoption: Object, canary: Object) -> None:
    """Recollect on the adopted merge, matching every approved parameterized node."""
    validator = wire(_artifact(trust, adoption["validation"]))["payload"]
    archive = wire(_artifact(trust, validator["details"]["gate_log"]))
    (gate,) = (row for row in archive["entries"] if row["name"] == "test-collection")
    scope = dict(
        base=adoption["main"],
        base_tree=adoption["tree"],
        inventory=validator["subject"]["inventory"],
    )
    same(
        _base_collection(trust, canary["base_collection"], scope),
        gate["result"],
        "adoption collection changed",
    )


def _fresh_hosted(trust: Trust, history: list[Object], run: Object) -> None:
    runs: set[int] = set()
    jobs: set[int] = set()
    for row in history:
        record = row["record"]
        if row["event"] == "canary-armed":
            _adoption_hosted(trust, record["source"], runs, jobs)
            continue
        if row["event"] == "challenge":
            prior = wire(_artifact(trust, record["binding"]["observation"]))
        elif row["event"] == "recording":
            prior = wire(_artifact(trust, record["after"]))
        else:
            continue
        _claim_hosted(prior["hosted"], runs, jobs)
    _claim_hosted(run, runs, jobs)


def _post_state(after: Object, binding: Object, integrated: str) -> None:
    fields(
        after,
        "repository_id",
        "main",
        "merged",
        "pr",
        "head",
        "head_ref_tip",
        "parents",
        "tree",
        "merge_commit",
        "hosted",
        "receipt",
        "protected",
        "method",
    )
    same(
        [
            after[k]
            for k in (
                "repository_id",
                "main",
                "merged",
                "pr",
                "head",
                "head_ref_tip",
                "parents",
                "tree",
                "merge_commit",
                "protected",
                "method",
            )
        ],
        [
            REPOSITORY_ID,
            integrated,
            True,
            binding["pr"],
            binding["head"],
            binding["head"],
            binding["parents"],
            binding["integration_tree"],
            integrated,
            True,
            "merge",
        ],
        "integrated state mismatch",
    )
    hosted(
        after["hosted"],
        event="push",
        head=integrated,
        tree=after["tree"],
        base=binding["base"],
    )


def _merge_receipt(record: Object, after: Object, prior: str) -> Object:
    binding = record["binding"]
    return dict(
        repository=REPOSITORY,
        pr=binding["pr"],
        integrated=record["integrated"],
        tree=after["tree"],
        parents=after["parents"],
        candidate=binding["head"],
        policy=binding["policy"],
        mode=binding["challenge"]["mode"],
        evidence=record["technical"],
        check=record["check"],
        after=digest(after),
        witness=after["receipt"],
        audit=prior,
    )


def _eligible_window(trust: Trust, history: list[Object], observed: Object, mode: str) -> None:
    reference = observed["base_collection"]
    if mode == "canary":
        same(reference, history[0]["record"]["canary"]["base_collection"], "unapproved baseline")
        if "personal" in trust.config():
            original = wire(_artifact(trust, _adoption(trust, history[0]["record"]["source"])))
            same(observed["base_tree"], original["tree"], "wrong adopted tree")
    else:
        first = next((e for e in history if e["event"] == "verified"), None)
        require(
            first is not None
            and first["record"]["mode"] == "canary"
            and instant(observed["opened"]) > instant(first["utc"]),
            "routine PR must be opened after verified canary",
        )
        _verified_collection(trust, history, observed)


def _verified_collection(trust: Trust, history: list[Object], observed: Object) -> None:
    """Reproduce the last verified validator's complete list, including parameter IDs."""
    reference = observed["base_collection"]
    prior = next(e["record"] for e in reversed(history) if e["event"] == "publishing")
    receipt = wire(_artifact(trust, prior["receipts"]["validation"]))
    log = wire(_artifact(trust, receipt["payload"]["details"]["gate_log"]))
    (collection,) = (row for row in log["entries"] if row["name"] == "test-collection")
    same(
        [observed["base_tree"], wire(_artifact(trust, reference))["result"]],
        [prior["binding"]["integration_tree"], collection["result"]],
        "previously verified collection changed",
    )


def recover(trust: Trust, journal: Journal) -> Object:
    """Read historical proofs at their witnessed times. Never resume a dispatch."""
    trust.config()
    require(journal.pin == trust.pin, "wrong enrollment")
    history = journal.history()
    status = journal.status()
    state = _replay(trust, history)
    same(history, journal.history(), "history changed")
    current = journal.status()
    same(current["tip"], status["tip"], "recovery tip changed")
    return dict(**current, **state)


def _confirmation_window(trust: Trust, pending: Object) -> tuple[datetime, datetime]:
    """Intersect the verified intent's deadlines for an immediate acknowledgement."""
    record = pending["record"]
    admin = wire(_artifact(trust, record["admin"]))["payload"]
    start = instant(pending["utc"])
    limit = timedelta(seconds=POLICY["maximum_live_seconds"])
    ends = [
        start + limit,
        instant(admin["expires"]),
        instant(admin["subject"]["requested"]) + limit,
    ]
    if pending["event"] != "recording":
        issued = instant(record["binding"]["challenge"]["issued"])
        ends.append(issued + timedelta(seconds=POLICY["maximum_receipt_seconds"]))
        for raw in _bundle(trust, record["receipts"], TECHNICAL).values():
            ends.append(instant(wire(raw)["payload"]["expires"]))
    return start, min(ends)


def _replay(trust: Trust, history: list[Object]) -> Object:
    """Use the same proof verification for pending and durably witnessed decisions."""
    rules: list[int] = []
    runs: set[int] = set()
    jobs: set[int] = set()
    reviews: set[int] = set()
    checks: set[int] = set()
    candidate = None
    integrated = None
    failure = None
    requests: set[int] = set()
    nonces: set[str] = set()
    heads: set[str] = set()
    for entry in history:
        event = entry["event"]
        record = entry["record"]
        when = instant(entry["utc"])
        previous = history[entry["seq"] - 2] if entry["seq"] > 1 else None
        prior = previous["record"] if previous else {}
        if event in {"published", "post-check", "verified"}:
            first, last = _confirmation_window(trust, history[entry["seq"] - 2])
            require(first <= when < last, "late historical confirmation")
        if event == "canary-armed":
            source = record["source"]
            start = commissioning(
                trust, source, _bundle(trust, record["receipts"], ACTIVATION), when
            )
            rules = _admin(trust, entry, "activation", source["main"], digest(source), when)
            same(rules, start["commissioned_rules"], "commissioned rule identity changed")
            _adoption_hosted(trust, source, runs, jobs)
            if "personal" in trust.config():
                original = wire(_artifact(trust, _adoption(trust, source)))
                _adoption_collection(trust, original, start["canary"])
                nonces.add(original["challenge"]["nonce"])
                _claim(reviews, original["review"], "review")
                _claim(checks, original["check"], "check")
                trial = _trial_identity(trust, source)
                _claim(reviews, trial["review"], "review")
                _claim(checks, trial["check"], "check")
            same(
                record,
                {
                    **start,
                    "receipts": record["receipts"],
                    "source": source,
                    "rules": rules,
                    "admin": record["admin"],
                },
                "mismatched commissioning",
            )
        elif event == "challenge":
            binding = record["binding"]
            _checkpoint(trust, binding)
            observation = wire(_artifact(trust, binding["observation"]))
            challenge = binding["challenge"]
            mode = "canary" if not requests else "routine"
            _eligible_window(trust, history[: entry["seq"] - 1], observation, mode)
            _claim(requests, binding["pr"], "PR")
            require(
                binding["head"] not in heads
                and challenge["nonce"] not in nonces
                and instant(challenge["issued"]) <= when,
                "reused or future challenge",
            )
            heads.add(binding["head"])
            nonces.add(challenge["nonce"])
            baseline = prior["canary"]["base"] if mode == "canary" else prior["integrated"]
            same(
                [challenge["mode"], binding["base"], binding["pr"], binding["head"]],
                [mode, baseline, observation["number"], observation["head"]],
                "wrong challenge lineage",
            )
            if mode == "canary":
                same(
                    [binding["pr"], binding["head"]],
                    [prior["canary"]["number"], prior["canary"]["head"]],
                    "unapproved canary",
                )
            scope = wire(_artifact(trust, binding["scope"]))
            same(
                verify.replay_subject(trust, observation, challenge, scope),
                binding,
                "changed challenge binding",
            )
            _claim_hosted(observation["hosted"], runs, jobs)
            same(record["review"], observation["review_id"], "wrong review binding")
            _claim(reviews, record["review"], "review")
            same(record["challenge"], binding["challenge"], "challenge mismatch")
            candidate = binding["head"]
            integrated = None
        elif event == "published":
            _claim(checks, record["check"], "check")
            published = record["check"]
            same(record, dict(**prior, check=published), "changed publication result")
        elif event in {"publishing", "merging"}:
            if event == "merging":
                same(record["check"], published, "authorization check changed")
                same(record, {**prior, "admin": record["admin"]}, "publication changed at merge")
            else:
                packet = dict(
                    binding=binding, technical=record["technical"], receipts=record["receipts"]
                )
                same(
                    record,
                    dict(**packet, external=digest(packet), admin=record["admin"]),
                    "wrong evidence check binding",
                )
            same(record["binding"], binding, "changed subject")
            technical = verify_packet(
                trust, binding, _bundle(trust, record["receipts"], TECHNICAL), when
            )
            require(technical == record["technical"], "changed technical packet")
            actual = _admin(
                trust,
                entry,
                "publish" if event == "publishing" else "merge",
                binding["base"],
                binding["observation"],
                when,
            )
            same(actual, rules, "changed rules")
        elif event == "post-check":
            integrated = record["integrated"]
            require(
                oid(integrated) and integrated not in binding["parents"], "invalid merge result"
            )
            same(record, dict(**prior, integrated=integrated), "changed merge result")
        elif event == "recording":
            after = wire(_artifact(trust, record["after"]))
            _post_state(after, binding, prior["integrated"])
            same(
                record,
                _merge_receipt(prior, after, entry["prior"]) | {"admin": record["admin"]},
                "wrong recorded integration",
            )
            _claim_hosted(after["hosted"], runs, jobs)
            _witness(trust, after)
            same(record["check"], published, "post-merge authorization check changed")
            same(
                [after["main"], after["receipt"], record["candidate"], record["integrated"]],
                [integrated, record["witness"], candidate, integrated],
                "post-merge mismatch",
            )
            same(
                _admin(trust, entry, "record", record["integrated"], record["after"], when),
                rules,
                "record rules",
            )
            rehash(trust.vault, digest(record))
        elif event == "verified":
            recovery = record["recovery"]
            rehash(trust.vault, digest(recovery))
            same(record, dict(**prior, recovery=recovery), "changed verified result")
            _closeout(trust, prior, recovery)
            same(record, {**prior, "recovery": recovery}, "changed receipt")
            same(
                [recovery["baseline"], recovery["binding"]],
                [integrated, digest(prior)],
                "recovery mismatch",
            )
        elif event == "suspended" and record["attempt"] != "revoke":
            failure = record["failure"]
            if "inline" in record:
                detail = fields(
                    record["inline"],
                    "attempt",
                    "observed",
                    "failure",
                    "prior",
                    "controller_line",
                    "observations",
                )
                same(digest(detail), record["detail"], "changed fallback incident")
            else:
                detail = wire(_artifact(trust, record["detail"]))
            for observed in detail.get("observations", []):
                wire(_artifact(trust, observed))
            same(
                [detail["prior"], detail["failure"], detail["attempt"]],
                [entry["prior"], failure, record["attempt"]],
                "suspension mismatch",
            )
    return dict(candidate=candidate, integrated=integrated, failure=failure)


class Checks(Protocol):
    def check(self, head: str) -> list[Object]: ...


def _check_run(services: Checks, app: int, binding: Object, external: str, identity: int) -> None:
    require(number(identity), "invalid check ID")
    same(
        services.check(binding["head"]),
        [
            dict(
                name=ATTESTED,
                id=identity,
                head_sha=binding["head"],
                app_id=app,
                external_id=external,
                status="completed",
                conclusion="success",
                repository_id=REPOSITORY_ID,
            )
        ],
        "missing, substituted or duplicated approval check",
    )


@dataclass(frozen=True)
class Coordinator:
    trust: Trust
    git: Git
    journal: Journal
    services: Services
    clock: Callable[[], datetime] = _utc

    def _live(self) -> None:
        self.journal.require_open()
        self.trust.config()
        require(
            self.trust.pin == self.journal.pin and self.services.current(self.trust.pin) is True,
            "revoked or untrusted deployment",
        )

    def _append(self, history: list[Object], event: str, record: Object) -> list[Object]:
        if event in {"published", "post-check", "verified"}:
            first, last = _confirmation_window(self.trust, history[-1])
            self._live()
            now = self.clock()
            require(first <= now < last, "expired confirmation")
            utc = stamp(now)
        else:
            utc = stamp(self.clock())
        if event in {"canary-armed", "publishing", "merging", "recording"}:
            snapshot = wire(canonical(record))
            intent = dict(
                seq=len(history) + 1,
                prior=history[-1]["digest"] if history else self.trust.pin,
                event=event,
                utc=utc,
                record=snapshot,
            )
            _replay(self.trust, [*history, intent])
            record = snapshot
        if event == "canary-armed" and "personal" in self.trust.config():
            guard = self._arm_guard(record, instant(utc))
            return self.journal.append(history, event, utc, record, guard=guard)
        return self.journal.append(history, event, utc, record)

    def _arm_guard(self, record: Object, verified_at: datetime) -> Callable[[], None]:
        """Keep the verified window open through replay, durable writes and readback."""
        source = record["source"]
        request = wire(_artifact(self.trust, source["preparation"]))
        admin = wire(_artifact(self.trust, record["admin"]))["payload"]
        live = timedelta(seconds=POLICY["maximum_live_seconds"])
        lifetime = timedelta(seconds=POLICY["maximum_receipt_seconds"])
        deadline = min(
            instant(application_expiry(self.trust, request)),
            instant(admin["subject"]["requested"]) + live,
            instant(admin["expires"]),
            *(
                instant(wire(_artifact(self.trust, key))["payload"]["expires"])
                for key in record["receipts"].values()
            ),
            *(
                instant(wire(_artifact(self.trust, claim["evidence"]))["observed_at"]) + lifetime
                for claim in source["evidence"].values()
            ),
        )
        previous = verified_at

        def check() -> None:
            nonlocal previous
            _retained_scope(self.trust, self.services, source)
            self._live()
            now = self.clock()
            stamp(now)
            require(previous <= now < deadline, "expired personal commissioning")
            previous = now

        return check

    @contextmanager
    def _attempt(
        self, name: str, allowed: set[str], observations: list[str] | None = None
    ) -> Iterator[list[Object]]:
        try:
            history = self.journal.history()
            self._live()
            state = history[-1]["event"] if history else "stage-one"
            require(state in allowed, "out-of-sequence request")
            if history:
                recover(self.trust, self.journal)
                _retained_scope(self.trust, self.services, history[0]["record"]["source"])
                same(self.journal.history(), history, "changed admission history")
            yield history
        except BaseException as exc:
            self.journal.stop()
            if not isinstance(exc, Exception):
                # Keep the interrupted transition for read-only reconciliation.
                raise
            current = self.journal.history()
            failure, line = _cause(exc)
            notice = dict(
                attempt=name,
                observed=current[-1]["event"] if current else "stage-one",
                failure=failure,
            )
            # Keep a bounded incident in the witnessed slot if the independent
            # vault is temporarily unavailable. Never include exception text.
            detail = dict(
                **notice,
                prior=current[-1]["digest"] if current else self.trust.pin,
                controller_line=line,
                observations=observations or [],
            )
            incident = dict(**notice, detail=digest(detail))
            try:
                _retain(self.trust, detail)
            except (OSError, ValueError):
                incident["inline"] = detail
            self._append(current, "suspended", incident)
            raise

    def _read(self, history: list[Object], kind: str, main: str, observation: str) -> str:
        self._live()
        request = dict(
            kind=kind,
            requested=stamp(self.clock()),
            nonce=secrets.token_hex(32),
            prior=history[-1]["digest"] if history else self.trust.pin,
            main=main,
            observation=observation,
        )
        signature = self.services.attest_admin(dict(request))
        ids = readback(self.trust, request, signature, self.clock())
        if history:
            same(list(ids), history[0]["record"]["rules"], "changed ruleset identities")
        result = hashlib.sha256(signature).hexdigest()
        rehash(self.trust.vault, result)
        return result

    def _stored(self, receipts: dict[str, bytes]) -> Object:
        inventory = _receipt_hashes(receipts)
        for key in inventory.values():
            rehash(self.trust.vault, key)
        return inventory

    def arm(self, source: Object, receipts: dict[str, bytes]) -> None:
        with self._attempt("commission", {"stage-one"}) as history:
            record = commissioning(self.trust, source, receipts, self.clock())
            if "personal" in self.trust.config():
                adoption = wire(_artifact(self.trust, _adoption(self.trust, source)))
                _adoption_collection(self.trust, adoption, record["canary"])
            _retained_scope(self.trust, self.services, source)
            same(
                self.services.bootstrap_witness(REPOSITORY_ID),
                source["completion"],
                "missing or invalid one-time bootstrap witness",
            )
            record["receipts"] = self._stored(receipts)
            record["source"] = source
            # Distinct from the independent commissioning evidence, this read
            # establishes the exact rule IDs that must persist for the epoch.
            request = dict(
                kind="activation",
                requested=stamp(self.clock()),
                nonce=secrets.token_hex(32),
                prior=self.trust.pin,
                main=source["main"],
                observation=digest(source),
            )
            proof = self.services.attest_admin(dict(request))
            record["rules"] = list(readback(self.trust, request, proof, self.clock()))
            same(record["rules"], record["commissioned_rules"], "commissioned rules replaced")
            same(
                self.services.bootstrap_witness(REPOSITORY_ID),
                source["completion"],
                "bootstrap witness drift",
            )
            record["admin"] = hashlib.sha256(proof).hexdigest()
            rehash(self.trust.vault, record["admin"])
            _retained_scope(self.trust, self.services, source)
            self._live()
            self._append(history, "canary-armed", record)

    def challenge(self, pr: int) -> Object:
        with self._attempt("challenge", {"canary-armed", "verified"}) as history:
            spec = self.trust.config()
            require(number(pr) and pr >= spec["first_pr"], "historical PR")
            observed = wire(canonical(self.services.observe(pr)))
            head, base = observed["head"], observed["base"]
            mode = "canary" if history[-1]["event"] == "canary-armed" else "routine"
            if mode == "canary":
                approved = history[0]["record"]["canary"]
                same(
                    [pr, head, base],
                    [approved["number"], approved["head"], approved["base"]],
                    "unapproved canary",
                )
            else:
                require(base == history[-1]["record"]["integrated"], "baseline drift")
            _eligible_window(self.trust, history, observed, mode)
            used = [h["record"]["challenge"] for h in history if h["event"] == "challenge"]
            require(all(x["head"] != head and x["number"] != pr for x in used), "candidate replay")
            challenge = dict(
                nonce=secrets.token_hex(32),
                issued=stamp(self.clock()),
                mode=mode,
                number=pr,
                head=head,
                base=base,
                epoch=spec["epoch"],
            )
            if "personal" in spec:
                original = wire(
                    _artifact(self.trust, _adoption(self.trust, history[0]["record"]["source"]))
                )
                used.append(original["challenge"])
            require(all(c["nonce"] != challenge["nonce"] for c in used), "reused challenge")
            binding = subject(self.trust, self.git, observed, challenge)
            scope = verify.inspect_change(self.git, base, head, pin=spec["policy"])
            same(
                [_retain(self.trust, observed), _retain(self.trust, scope)],
                [binding["observation"], binding["scope"]],
                "unretained challenge",
            )
            _fresh_hosted(self.trust, history, observed["hosted"])
            same(self.services.check(head), [], "preexisting evidence check")
            review = observed["review_id"]
            _fresh_identity(self.trust, history, "challenge", "review", review)
            self._current(binding)
            self._append(
                history, "challenge", dict(challenge=challenge, binding=binding, review=review)
            )
            return binding

    def _current(self, binding: Object) -> None:
        observed = self.services.observe(binding["pr"])
        require(digest(observed) == binding["observation"], "change during authorization")
        self._live()

    def _technical(self, binding: Object, receipts: dict[str, bytes]) -> str:
        data = self.services.observe(binding["pr"])
        actual = subject(self.trust, self.git, data, binding["challenge"])
        same(actual, binding, "stale candidate or base")
        _checkpoint(self.trust, binding)
        return verify_packet(self.trust, binding, receipts, self.clock())

    def _issue(
        self, history: list[Object], kind: str, record: Object
    ) -> tuple[list[Object], Object]:
        pending = self._append(history, kind, record)
        _retained_scope(self.trust, self.services, pending[0]["record"]["source"])
        return pending, dict(
            epoch=self.trust.config()["epoch"],
            enrollment=self.trust.pin,
            reservation=pending[-1]["digest"],
            repository=REPOSITORY,
            intent=digest(record),
        )

    def publish(self, receipts: dict[str, bytes]) -> int:
        with self._attempt("publish", {"challenge"}) as history:
            binding = history[-1]["record"]["binding"]
            proof = self._technical(binding, receipts)
            record = dict(binding=binding, technical=proof, receipts=self._stored(receipts))
            external = digest(record)
            record["external"] = external
            record["admin"] = self._read(
                history, "publish", binding["base"], binding["observation"]
            )
            self._current(binding)
            same(self.services.check(binding["head"]), [], "preexisting check")
            pending, permit = self._issue(history, "publishing", record)
            self._live()
            identity = self.services.publish(permit)
            app = self.trust.config()["apps"]["verifier"]
            _check_run(self.services, app, binding, external, identity)
            _fresh_identity(self.trust, pending, "published", "check", identity)
            self._append(pending, "published", {**record, "check": identity})
            return identity

    def integrate(self, receipts: dict[str, bytes]) -> str:
        with self._attempt("merge", {"published"}) as history:
            previous = history[-1]["record"]
            binding = previous["binding"]
            proof = self._technical(binding, receipts)
            same(self._stored(receipts), previous["receipts"], "receipt substitution")
            require(proof == previous["technical"], "changed packet")
            record = {
                **previous,
                "admin": self._read(history, "merge", binding["base"], binding["observation"]),
            }
            app = self.trust.config()["apps"]["verifier"]
            _check_run(self.services, app, binding, record["external"], record["check"])
            self._current(binding)
            pending, permit = self._issue(history, "merging", record)
            self._live()
            integrated = self.services.merge(permit)
            require(
                oid(integrated) and integrated not in (binding["base"], binding["head"]),
                "invalid merge response",
            )
            self._append(pending, "post-check", dict(**record, integrated=integrated))
            return integrated

    def finish(self) -> str:
        """Call when the post-merge jobs finish. A missing or failed result suspends."""
        observations: list[str] = []
        with self._attempt("record", {"post-check"}, observations) as history:
            record = history[-1]["record"]
            binding = record["binding"]
            integrated: str = record["integrated"]
            after = self.services.integrated(binding["pr"])
            # Retain the protected reader's public metadata even when a
            # required field is absent. Never store arbitrary exception text.
            safe = _safe_post(after)
            observations.append(_retain(self.trust, safe))
            require(safe is after, "malformed integrated observation")
            # A reader can recycle its response buffer on the next poll.
            # Validate the bytes we retained, never a borrowed mutable value.
            after = wire(_artifact(self.trust, observations[-1]))
            _post_state(after, binding, integrated)
            _fresh_hosted(self.trust, history, after["hosted"])
            _checkpoint(self.trust, binding)
            _witness(self.trust, after)
            require(
                self.git.binary.resolve(strict=True) == self.git.binary
                and hashlib.sha256(self.git.binary.read_bytes()).hexdigest()
                == self.trust.config()["git"],
                "untrusted Git executable",
            )
            obj = self.git.read("cat-file", "commit", integrated).split(b"\n\n", 1)[0].decode()
            require(
                [x[7:] for x in obj.splitlines() if x.startswith("parent ")] == after["parents"]
                and [x[5:] for x in obj.splitlines() if x.startswith("tree ")] == [after["tree"]],
                "integrated object mismatch",
            )
            receipt = _merge_receipt(record, after, history[-1]["digest"])
            receipt["admin"] = self._read(history, "record", integrated, digest(after))
            _retain(self.trust, receipt)
            pending = self._append(history, "recording", receipt)
            tip = pending[-1]
            with self.services.record_window(tip["digest"]):
                self._live()
                same(
                    _admin(self.trust, tip, "record", integrated, receipt["after"], self.clock()),
                    history[0]["record"]["rules"],
                    "record rules",
                )
                proof = wire(_artifact(self.trust, receipt["admin"]))["payload"]
                expires = min(
                    instant(proof["expires"]),
                    instant(proof["subject"]["requested"])
                    + timedelta(seconds=POLICY["maximum_live_seconds"]),
                )
                latest = self.services.integrated(binding["pr"])
                sanitized = _safe_post(latest)
                observations.append(_retain(self.trust, sanitized))
                require(sanitized is latest, "malformed pre-record observation")
                same(observations[-1], receipt["after"], "main changed before recording")
                self._live()
                same(self.journal.history(), pending, "moved recording reservation")
                self.journal.require_open()
                require(
                    max(instant(proof["issued"]), instant(tip["utc"])) <= self.clock() < expires,
                    "expired recording authority",
                )
                result = wire(
                    canonical(
                        self.services.record(wire(canonical(receipt)), tip["digest"], expires)
                    )
                )
            returned = self.clock()
            _closeout(self.trust, receipt, result)
            observations.append(_retain(self.trust, result))
            require(instant(tip["utc"]) <= returned < expires, "late recording confirmation")
            recover(self.trust, self.journal)
            checked = self.services.integrated(binding["pr"])
            sanitized = _safe_post(checked)
            observations.append(_retain(self.trust, sanitized))
            require(sanitized is checked, "malformed final observation")
            same(observations[-1], receipt["after"], "main changed before closeout")
            _closeout(self.trust, receipt, result)
            self._live()
            self._append(pending, "verified", dict(**receipt, recovery=result))
            return integrated

    def suspend(self) -> None:
        """A local kill switch is available even with the remote authority offline."""
        self.journal.stop()
        self._append(self.journal.history(), "suspended", {"attempt": "revoke"})


def permit_record(
    trust: Trust, journal: Journal, permit: Object, *, event: str, now: datetime
) -> Object:
    """Called inside the corresponding App service, never on the candidate runner."""
    journal.require_open()
    history = journal.history()
    require(
        bool(history)
        and history[-1]["event"] == event
        and event in {"publishing", "merging"}
        and journal.pin == trust.pin,
        "reservation not current",
    )
    tip = history[-1]
    record: Object = tip["record"]
    same(
        permit,
        dict(
            epoch=trust.config()["epoch"],
            enrollment=trust.pin,
            reservation=tip["digest"],
            repository=REPOSITORY,
            intent=digest(record),
        ),
        "wrong protected reservation",
    )
    require(
        0 <= (now - instant(tip["utc"])).total_seconds() < POLICY["maximum_live_seconds"],
        "expired write reservation",
    )
    return record
