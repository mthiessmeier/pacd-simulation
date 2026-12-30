"""Validate WP00 source, criterion, evidence and decision bindings offline.

The authority argument is the independently pinned policy on protected runners.
Never discover it in the candidate being inspected. Prior versions are for
historical comparison only. A new version requires a separate owner disposition.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from datetime import date

from .attest import canonical
from .rules import Object, require

LEDGER = "status/REMAINING_SCOPE_RECONCILIATION.csv"
DECISIONS = "status/DECISIONS.md"
EVIDENCE = "implementation_and_acceptance_evidence"
Row = dict[str, str]

# Complete decision logs observed on the earlier approval lines, including
# the separately reviewed main and engineering projections. Section checks
# still run. No added prose can borrow the authority of an existing heading.
_HISTORICAL_LOGS = {
    1: {
        "5126e13bb9fd2e5e645be8dcf95f808e060b3b20b73fcf60619ef570991c311f",
        "43905e2d2d4bda59879e8c182a77605b58588f90457122e82537a40b24a25fdd",
        "13c3553f81fa2370ab11f3ff95912a5cc7261a8bd97efd0a724dee5333003003",
        "8eccfb4b53dc2ff44cc18112f5bce23dc3a47672e840e34a734e4add459d82f7",
        "e013e9ef8cbfeafefb485aa2c7b5ff89d41f997cad439ae10a9ffe6018e41e34",
        "8a7c24b9cf6f45c32e9570220609ae1b8a0754b9d36d55ce32e3e8b2019c91b5",
    },
    2: {
        "a626a5e11311bc54795d7ae414ec2dcb5b55c27dba2b30d3583214b2def03548",
        "32bc675ab967fe1f93893f1c9b5cc9e443cc0e42a0376e2f1f2a9e7400739d04",
        "589372ec6be67c990eabbaaad46345072251a8f6b835fea46dc95a152f204ab6",
    },
}


def _hash(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def _criteria(rows: list[Row]) -> str:
    return _hash(
        [[r[k] for k in ("source_unit_id", "requirement_id", "acceptance_criteria")] for r in rows]
    )


def _verbatim(rows: list[Row], authority: Object) -> None:
    require(
        len(rows) == 558 and len({r["source_unit_id"] for r in rows}) == 558,
        "source roster changed",
    )
    require(
        _hash([[r[k] for k in authority["source_fields"]] for r in rows]) == authority["source"],
        "original source or requirement identity changed",
    )


def _check_criterion(row: Row) -> None:
    value = row["acceptance_criteria"]
    require(
        bool(value.strip())
        and not re.fullmatch(
            r"(?:(?:owner|formally)\s+(?:accepted|approved|closed)\b.*|"
            r"(?:accepted|approved|closed|complete|done|deferred|pending|n/a)[. !]*)",
            value.strip(),
            re.I | re.S,
        ),
        "missing or disposition-only acceptance criterion",
    )


def _check_accepted(row: Row) -> None:
    require(
        all(
            row[k].strip()
            for k in (
                "remaining_behavior",
                "test_paths",
                "code_paths",
                "review_record",
                EVIDENCE,
            )
        ),
        "missing accepted evidence",
    )
    require(bool(re.fullmatch("[a-f0-9]{40}", row["accepted_commit"])), "invalid evidence revision")
    for key in ("code_paths", "test_paths"):
        refs = row[key].split(" | ")
        require(
            all(
                p.strip() == p
                and p
                and not p.startswith("/")
                and "\\" not in p
                and ".." not in p.split("/")
                for p in refs
            ),
            "invalid evidence path",
        )


def _heading(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _visible(text: str) -> tuple[str, list[str]]:
    # The register uses plain ATX headings. Refuse ambiguous Markdown rather
    # than guessing whether an HTML block or inline markup changes a decision.
    require(
        not re.search(r"<[a-zA-Z/!?]", text)
        and all(
            c in "\t\n" or unicodedata.category(c) not in {"Cc", "Cf", "Zl", "Zp"} for c in text
        ),
        "ambiguous decision markup",
    )
    headings = []
    visible = []
    fence = ""
    for line in text.split("\n"):
        # Count duplicate titles even in examples. The authoritative occurrence
        # must also be visible outside any fence.
        if re.search(r"(?:^|[ \t>])#{1,6}[ \t]", line):
            require(
                bool(re.fullmatch(r"#{1,6} [^*_\x60~\[\]\\&<>]+", line)),
                "ambiguous decision heading",
            )
            title = re.sub(r"[ \t]+#+[ \t]*$", "", line.split(" ", 1)[1])
            headings.append(_heading(title))
        marker = re.match(r"^ {0,3}(\x60{3,}|~{3,})(.*)$", line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            visible.append("")
        elif marker:
            fence = marker[1]
            require(fence[0] == "~" or "\x60" not in marker[2], "ambiguous decision fence")
            visible.append("")
        else:
            require(
                not re.fullmatch(r"[-=]+", line.lstrip(" >\t").rstrip()),
                "ambiguous Setext decision heading",
            )
            visible.append(line)
    require(not fence, "ambiguous decision markup")
    rendered = "\n".join(visible)
    return rendered, headings


def _decisions(
    text: str,
    versions: list[Object],
    current: int,
    interpretations: list[tuple[Object, bool]],
    history: bool,
    ledger_sha256: str,
) -> None:
    normalized = text.removeprefix("\ufeff").replace("\r\n", "\n")
    segments = normalized.split("\n## ")
    rendered, headings = _visible(normalized)
    background = {
        "PACD Environment Bootstrap — Decision Log",
        "December 22, 2026 · Owner instruction on consolidation",
        "December 21 · Local passive timing",
        "December 22 · Passive delay checkpoint",
        "Local dependency remediation",
        "December 22 · Unused plotting dependencies",
        "Earlier decisions",
        "Mission campaign engineering decisions",
        "Hosted architecture finding on the mission model-error reader",
        "Diagnostic Git query observations",
        "December 1 owner closeout instruction and integration",
    }
    # The version 3 clarification originally lived on a separate branch.
    # Only this exact pair predates the consolidation and interpretation.
    decision_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    original = (
        history
        and current == 3
        and versions[2]["revision"] == "2ad1d09dff161b7ea095c986a9c49623986b3611"
        and ledger_sha256 == "add60ac793b1840aca7b180e6d6a68b58c93e4004b300f89cd6f6032b03d1226"
        and decision_hash == "1377da978c173cc166bb5ab38355f329c8dedd7b52a2eb78f1bf3050c09c22d2"
    )
    if history and current in _HISTORICAL_LOGS:
        require(
            decision_hash in _HISTORICAL_LOGS[current] and len(headings) == len(set(headings)),
            "unreviewed historical decision log",
        )
    current_background = not history or (current >= 3 and not original)
    if not current_background:
        background.add("Engineering review")
        # The historical #51 v2 projection has an additional engineering note.
        # Match the entire reviewed decision file. Keep every decision check below.
        if current == 2 and decision_hash == (
            "589372ec6be67c990eabbaaad46345072251a8f6b835fea46dc95a152f204ab6"
        ):
            background.add("December 22 · Bounded observation quality and guarded recovery")
    authorized = {
        *(_heading(name) for name in background),
        *(_heading(v["heading"]) for v in versions if v["heading"]),
        *(_heading(entry["heading"]) for entry, _ in interpretations),
    }
    require(set(headings) <= authorized, "unversioned decision section")
    if current_background:
        require(
            all(headings.count(_heading(name)) == 1 for name in background),
            "decision background heading changed",
        )

    def section(entry: Object) -> int:
        name = entry["heading"]
        sections = [v.strip() for v in segments if v.startswith(name + "\n")]
        marker = "\n## " + name + "\n"
        require(
            len(sections) == 1
            and headings.count(_heading(name)) == 1
            and rendered.count(marker) == 1
            and _hash(sections[0]) == entry["decision"],
            "decision changed, absent or ambiguous",
        )
        return normalized.index(marker)

    # The background prose is not an owner-approval version, but it can still
    # mislead a reader if a candidate appends an approval claim to a known
    # section. These digests bind every current unversioned top-level section,
    # including its nested headings. Pre-v3 historical snapshots predate some
    # of this prose and continue through the separately pinned approval versions.
    if current_background:
        require(
            _hash(segments[0].strip())
            == "43155307c53cd9de2d1e92ef2ca07b8f9feb1bf9f0fb4960ee3c913dedeaa4de"
            and headings.count(_heading("PACD Environment Bootstrap — Decision Log")) == 1,
            "decision preamble changed",
        )
        background_sections = {
            "December 21 · Local passive timing": (
                "f14234e2b1a018c1fa783f6d6c87eab7467510e8fb519d326771046a9b679c4b"
            ),
            "December 22 · Passive delay checkpoint": (
                "ba44b8c5f59891f464c92fdb9ca317100c4536b0aaa00a6574e22e89d0b8264a"
            ),
            "December 22 · Unused plotting dependencies": (
                "7519f053c091768ba30665354c2ddef799a6de69e3e05b5e0610ef32ee345e5c"
            ),
            "Earlier decisions": "83d6da9d7e3305470d829d45f672ba60838872d91329e7f639cc681d48f4b4f1",
            "Mission campaign engineering decisions": (
                "116eff5804b501c43ab4799cbec6f4fe43d3bf494f13490ffeb9b85caba4c49d"
            ),
            "December 1 owner closeout instruction and integration": (
                "5d4c7988f3e45b8f6e116213a32fb25b93c8af27257cff24ca4a4bc942e65d7c"
            ),
        }
        for name, digest in background_sections.items():
            section({"heading": name, "decision": digest})

    # The recorded consolidation instruction predates a numbered approval
    # version. Keep its authority text immutable under this protected checker.
    consolidation = {
        "heading": "December 22, 2026 · Owner instruction on consolidation",
        "decision": "21babbad90edf9dbf0c226afe7d9dcc3a4eb37cb1a198d76dbab4d5ec4e43cdb",
    }
    if not history or _heading(consolidation["heading"]) in headings:
        section(consolidation)

    require(
        all(_heading(v["heading"]) not in headings for v in versions[current:]),
        "later decision paired with an earlier ledger",
    )
    for interpretation, required in interpretations:
        if current_background or required or _heading(interpretation["heading"]) in headings:
            section(interpretation)
    position = -1
    for version in versions[:current]:
        name = version["heading"]
        if not name:
            # The first 32 decisions predate numbered approval versions.
            # Preserve their full log even when later campaigns prepend entries.
            start = "November 30 native evidence and terminal authority."
            title = "December 1 owner closeout instruction and integration"
            stop = "\n## " + title + "\n"
            require(
                version["version"] == 1 and normalized.count(start) == normalized.count(stop) == 1,
                "missing or ambiguous legacy decision",
            )
            historical = normalized[normalized.index(start) :]
            prefix, separator, closeout = historical.partition(stop)
            legacy = (prefix + separator + closeout.split("\n## ", 1)[0]).strip()
            require(
                bool(separator)
                and _hash(legacy) == version["decision"]
                and "\n\n" + start in rendered
                and stop in rendered
                and headings.count(_heading(title)) == 1,
                "changed legacy decision",
            )
            position = normalized.index(stop)
            continue
        next_position = section(version)
        require(next_position > position, "reordered decision history")
        position = next_position


def _reserved_state(index: dict[str, Row], lengths: dict[str, int]) -> str | None:
    """Protect qualified records while allowing additional implementation notes."""
    protected = []
    require(bool(lengths), "empty reservation")
    for unit, size in sorted(lengths.items()):
        require(unit in index and type(size) is int and size > 0, "invalid reservation")
        # The full criterion is independently bound by the approval version.
        row = {k: v for k, v in index[unit].items() if k != "acceptance_criteria"}
        note = row[EVIDENCE]
        if len(note) < size or (
            len(note) > size and (note[size] != " " or not note[size:].strip())
        ):
            return None
        row[EVIDENCE] = note[:size]
        protected.append(row)
    return _hash(protected)


def _reservation_history(
    index: dict[str, Row], authority: Object
) -> tuple[dict[int, Object], list[Object]]:
    """Select the applicable record without trusting a candidate's disposition."""
    profiles: dict[int, Object] = {}
    projections: list[Object] = []
    prior = 0
    versions = authority["versions"]
    for record in authority["reservations"]:
        approval = record["approval"]
        require(
            type(approval) is int and prior < approval <= len(versions),
            "invalid reservation history",
        )
        profiles[approval] = record
        prior = approval
        if "projection" in record:
            projection = record["projection"]
            projections.append(projection)
            sizes = projection["evidence_chars"]
            require(
                date.fromisoformat(projection["date"]).isoformat() == projection["date"]
                and projection["date"] >= versions[approval - 1]["date"]
                and bool(re.fullmatch("[a-f0-9]{40}", projection["revision"]))
                and sizes.keys() == record["evidence_chars"].keys()
                and all(k in index and type(n) is int and n > 0 for k, n in sizes.items()),
                "invalid interpretation history",
            )
            # A projected evidence record cannot fall back to the earlier
            # residual just because its note extends the earlier prefix.
            notes = [[k, index[k][EVIDENCE][:n]] for k, n in sorted(sizes.items())]
            if _hash(notes) == projection["evidence"]:
                profiles[approval] = projection
    require(1 in profiles, "missing initial reservation")
    return profiles, projections


def _inspect(
    rows: list[Row], authority: Object, history: bool
) -> tuple[Object, list[tuple[Object, bool]]]:
    _verbatim(rows, authority)
    for row in rows:
        _check_criterion(row)
        status = row["requirement_status"]
        require(
            row["current_reconciliation_state"] in (status, "RECONCILED"),
            "contradictory reconciliation states",
        )
        if row["unit_category"] in {
            "draft methodological definition",
            "source-explicitly deferred item",
        }:
            require(
                status
                == (
                    "draft methodology"
                    if row["unit_category"] == "draft methodological definition"
                    else "source-explicitly deferred"
                ),
                "reserved status drift",
            )
    selected = [r for r in rows if r["requirement_status"] == "accepted complete"]
    for row in selected:
        _check_accepted(row)
    state = _hash(selected)
    criteria = _criteria(rows)
    versions = authority["versions"]
    index = {r["source_unit_id"]: r for r in rows}
    profiles, projections = _reservation_history(index, authority)
    previous = authority["source"]
    found = []
    day = None
    decisions = versions + projections
    for key in ("heading", "revision", "decision"):
        require(
            len({entry[key] for entry in decisions}) == len(decisions),
            "reused amendment authorization",
        )
    reservation = profiles[1]
    for i, entry in enumerate(versions, 1):
        reservation = profiles.get(i, reservation)
        current = date.fromisoformat(entry["date"])
        require(
            type(entry["version"]) is int
            and entry["version"] == i
            and type(entry["accepted"]) is int
            and current.isoformat() == entry["date"]
            and entry["prior"] == previous
            and (day is None or day <= current)
            and bool(re.fullmatch("[a-f0-9]{40}", entry["revision"])),
            "broken approval history",
        )
        if i == 1:
            require(entry["criteria"] == authority["criteria"], "invalid initial criterion roster")
        if (
            entry["state"] == state
            and entry["criteria"] == criteria
            and entry["accepted"] == len(selected)
            and _reserved_state(index, reservation["evidence_chars"]) == reservation["state"]
        ):
            found.append((i, reservation))
        day = current
        previous = _hash(entry)
    require(
        len(found) == 1 and (history or found[0][0] == len(versions)),
        "unapproved criteria, evidence, disposition or version",
    )
    matched, applied = found[0]
    bound = dict(
        version=matched,
        criteria=criteria,
        accepted=len(selected),
        state=state,
        source=authority["source"],
        approval=_hash(versions[matched - 1]),
    )
    # Historical trees can predate an interpretation. A projection relying on
    # it must always include its authenticated section, even in history mode.
    interpretations = [(p, not history or p is applied) for p in projections]
    return bound, interpretations


def inspect_rows(rows: list[Row], authority: Object, *, history: bool = False) -> Object:
    """Check original criteria, every accepted row and qualified evidence."""
    return _inspect(rows, authority, history)[0]


def observe(raw: bytes, decisions: bytes, authority: Object, *, history: bool = False) -> Object:
    """Check an exact checkout or Git tree. The result never grants approval."""
    require(
        0 < len(raw) <= 4 * 1024**2 and 0 < len(decisions) <= 2 * 1024**2, "invalid record size"
    )
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        fields = next(reader)
        require(
            fields == authority["schema"] and len(set(fields)) == len(fields),
            "ambiguous ledger schema",
        )
        rows = [dict(zip(fields, values, strict=True)) for values in reader]
    except (csv.Error, StopIteration) as exc:
        raise ValueError("invalid ledger") from exc
    bound, interpretations = _inspect(rows, authority, history)
    _decisions(
        decisions.decode("utf-8"),
        authority["versions"],
        bound["version"],
        interpretations,
        history,
        hashlib.sha256(raw).hexdigest(),
    )
    return bound
