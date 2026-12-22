"""Generate the public owner views from the WP00 ledger and dated evidence observations.

The report cannot grant acceptance or integration authority. Reproduction is offline by
default. An additional full-clone audit checks the observed repository revisions.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATUS = ROOT / "status"
LEDGER = "status/REMAINING_SCOPE_RECONCILIATION.csv"
PROJECT = "https://github.com/mthiessmeier/pacd-simulation"
ACTIVE = ("implementation requirement", "acceptance/control requirement")
RESERVED = ("draft methodological definition", "source-explicitly deferred item")
SNAP = "owner_status.json"
HISTORY = "owner_history.json"
HEADING = [
    "OWNER_ACTIONS",
    "ACCEPTANCE_QUEUE",
    "REQUIREMENTS_PROGRESS",
    "CAMPAIGN_INDEX",
    "INTEGRATION_STATUS",
    "CONTROL_ASSURANCE",
]
READY = "Independently verified and recommended for owner acceptance"
WAIT = "Technically implemented, awaiting verification"
INTEGRATED = "Formally accepted and integrated"
PENDING = "Owner accepted, pending integration"
PARTIAL = "Partially implemented"
DEFERRED = "Scientifically reserved or deferred"
OPEN = "Open"
Context = dict[str, Any]
Row = dict[str, str]


def require(test: bool, reason: str) -> None:
    if not test:
        raise ValueError(reason)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def identity(value: str, length: int = 40) -> bool:
    return bool(re.fullmatch(rf"[0-9a-f]{{{length}}}", value)) and len(set(value)) > 1


def unique(items: list[tuple[str, Any]]) -> Context:
    require(len(items) == len(dict(items)), "duplicate observation key")
    return dict(items)


def load_data(raw: bytes) -> Any:
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def ordered(items: list[str], name: str) -> set[str]:
    result = set(items)
    require(len(result) == len(items), "duplicate " + name)
    return result


def source(raw: bytes) -> dict[str, Row]:
    entries = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    require(len(entries) == 558, "source unit count changed")
    ordered([r["source_unit_id"] for r in entries], "source unit")
    rows: dict[str, Row] = {}
    for r in entries:
        state = r["requirement_status"]
        require(
            r["current_reconciliation_state"] in (state, "RECONCILED"),
            "contradictory reconciliation states",
        )
        if r["unit_category"] not in ACTIVE + RESERVED:
            require(state == "context", "unexpected governed category")
            continue
        key = r["requirement_id"]
        require(
            bool(re.fullmatch(r"R-(WO|TM|MD|EC|FM)-\d{3}", key)) and key not in rows,
            "duplicate or invalid requirement",
        )
        require(
            bool(r["acceptance_criteria"].strip() and r["original_text"].strip()),
            "missing original criterion",
        )
        expected = {RESERVED[0]: {"draft methodology"}, RESERVED[1]: {"source-explicitly deferred"}}
        require(
            state
            in expected.get(
                r["unit_category"], {"partial", "open", "not yet evidenced", "accepted complete"}
            ),
            "unexpected state",
        )
        rows[key] = r
    require(
        Counter(r["unit_category"] for r in rows.values())
        == dict(zip(ACTIVE + RESERVED, (147, 192, 119, 3), strict=True)),
        "category counts",
    )
    return rows


def family(schedule: str, letter: str) -> set[str]:
    field = next(
        line.split("|")[2]
        for line in schedule.splitlines()
        if line.startswith("| " + letter + ". ")
    )
    result: set[str] = set()
    for group in field.split():
        for span in group[2:].split(","):
            ends = span.split("-")
            result.update(f"R-{group[:2]}-{i:03d}" for i in range(int(ends[0]), int(ends[-1]) + 1))
    return result


def evidence_hash(key: str, row: Row) -> str:
    return sha(
        json.dumps(
            [key, row["original_text"], row["acceptance_criteria"]], ensure_ascii=False
        ).encode()
    )


def verify_recommendations(
    snapshot: Context, rows: dict[str, Row], campaigns: dict[str, Context], excluded: set[str]
) -> dict[str, Context]:
    """A package needs criterion-level evidence and two dispositions on one revision."""
    result: dict[str, Context] = {}
    for item in snapshot["recommendations"]:
        key = item["id"]
        require(
            key not in result and key not in excluded and key in rows,
            "duplicate or ineligible recommendation",
        )
        head = item["head"]
        require(
            head in campaigns and snapshot["technical"].get(key) == head, "no implementation record"
        )
        campaign = campaigns[head]
        require(
            key in (campaign["advanced"] or [])
            and item["criterion_sha256"] == evidence_hash(key, rows[key]),
            "unsupported criterion",
        )
        require(
            item["evidence_sha256"] == campaign["digest"]
            and item["base"] == campaign["base"]
            and item["tree"] == campaign["tree"],
            "stale evidence binding",
        )
        for field in (
            "package",
            "capability",
            "positive",
            "negative",
            "compatibility",
            "evidence",
            "limitations",
            "rationale",
            "accept",
            "defer",
        ):
            require(
                bool(item.get(field, "").strip())
                and item[field].casefold() not in ("unknown", "pending", "none", "n/a"),
                "incomplete recommendation",
            )
        roles = ("behavior", "compatibility", "validation")
        require(set(item["proofs"]) == set(roles), "incomplete review roles")
        signers = set()
        for role in roles:
            proof = item["proofs"][role]
            require(
                proof["disposition"] == "pass"
                and proof["role"] == role
                and proof["id"] == key
                and all(proof[k] == item[k] for k in ("head", "base", "tree", "criterion_sha256"))
                and identity(proof["digest"], 64)
                and bool(proof["issuer"].strip())
                and proof in campaign.get("verified_scope", []),
                "missing independent evidence",
            )
            signers.add(proof["issuer"])
        require(
            len(signers) == len(roles) and not item["outstanding"], "unresolved or shared review"
        )
        result[key] = item
    return result


def reconcile(
    snapshot: Context, history: list[Context], raw: bytes, schedule: str
) -> tuple[list[Row], dict[str, Context]]:
    rows = source(raw)
    require(
        snapshot["version"] == 1
        and identity(snapshot["main"])
        and sha(raw) == snapshot["ledger_sha256"],
        "stale ledger observation",
    )
    # Authority comes from the dated decision and the integrated ledger, never a campaign count.
    accepted = ordered(snapshot["accepted"], "integrated acceptance")
    require(
        accepted == {k for k, r in rows.items() if r["requirement_status"] == "accepted complete"},
        "formal acceptance drift",
    )
    follow = snapshot["pending"]
    pending = ordered(follow["ids"], "pending acceptance")
    require(
        not accepted & pending
        and pending <= rows.keys()
        and all(rows[k]["unit_category"] in ACTIVE for k in pending),
        "overlapping or invalid owner dispositions",
    )
    if pending:
        require(
            follow["pr"] == 48
            and pending
            == set(
                (
                    "R-FM-023 R-MD-070 R-MD-071 R-MD-075 R-MD-081 R-MD-082 R-MD-087 "
                    "R-MD-088 R-MD-090 R-MD-094 R-MD-095 R-MD-096 R-MD-103 R-MD-107"
                ).split()
            ),
            "decision roster",
        )
        require(
            follow["main"] == snapshot["main"] and identity(follow["ledger_sha256"], 64),
            "stale decision base",
        )
    prs = {p["number"]: p for p in snapshot["open_prs"]}
    require(
        len(prs) == len(snapshot["open_prs"])
        and all(identity(p["head"]) and identity(p["base"]) for p in prs.values()),
        "ambiguous PR identity",
    )
    campaigns: dict[str, Context] = {}
    for c in history + snapshot["campaigns"]:
        head = c["head"]
        require(
            head not in campaigns
            and all(identity(c[k]) for k in ("head", "base", "tree"))
            and identity(c["digest"], 64),
            "invalid campaign or stale digest",
        )
        require(
            ordered(c["advanced"] or [], "campaign requirement") <= rows.keys(),
            "unknown mapped requirement",
        )
        if c["pr"] in prs and "merge" not in c:
            require(all(c[k] == prs[c["pr"]][k] for k in ("head", "base")), "stale PR evidence")
        campaigns[head] = c
    if pending:
        require(
            follow["head"] == prs[48]["head"]
            and campaigns[follow["head"]]["pr"] == 48
            and follow["implementation"] in campaigns,
            "stale #48",
        )
        require(set(campaigns[follow["head"]]["advanced"]) == pending, "wrong acceptance evidence")
    else:
        require(
            follow["head"] == follow["main"] == snapshot["main"]
            and follow["ledger_sha256"] == snapshot["ledger_sha256"],
            "stale integrated decision",
        )
        disposition = [c for c in campaigns.values() if c["pr"] == 48 and "merge" in c]
        require(
            len(disposition) == 1
            and len(disposition[0]["advanced"]) == 14
            and set(disposition[0]["advanced"]) <= accepted,
            "integrated decisions not accounted for",
        )
    owner = snapshot["owner_blocks"]
    tech = snapshot["technical_blocks"]
    done = snapshot["technical"]
    standing = family(schedule, "Q")
    reserved = family(schedule, "R")
    reserved.update(k for k, r in rows.items() if r["unit_category"] in RESERVED)
    require(
        set(owner) | set(tech) | set(done) <= rows.keys()
        and not (set(owner) | set(tech) | set(done)) & (accepted | pending),
        "unknown or disposed work",
    )
    require(
        {"R-MD-084", "R-MD-109"} <= set(owner)
        and rows["R-MD-109"]["requirement_status"] == "partial"
        and rows["R-EC-061"]["requirement_status"] == "draft methodology",
        "reserved decision drift",
    )
    for key, head in done.items():
        require(
            head in campaigns and key in (campaigns[head]["advanced"] or []),
            "unsubstantiated implementation",
        )
    blocked = accepted | pending | set(owner) | set(tech) | standing | reserved
    ready = verify_recommendations(snapshot, rows, campaigns, blocked)
    queue = []
    for k, r in sorted(rows.items()):
        state = r["requirement_status"]
        status = PARTIAL if state == "partial" else OPEN
        if k in accepted:
            status = INTEGRATED
        elif k in pending:
            status = PENDING
        elif k in ready:
            status = READY
        elif k in done:
            status = WAIT
        elif r["unit_category"] in RESERVED:
            status = DEFERRED
        implementation = (
            r["accepted_commit"]
            if k in accepted
            else (follow["implementation"] if k in pending else done.get(k, ""))
        )
        queue.append(
            dict(
                requirement_id=k,
                category=r["unit_category"],
                source_unit_id=r["source_unit_id"],
                formal_ledger_state=state,
                classification=status,
                implementation=implementation,
                standing_control="Standing control" if k in standing else "",
                scientific="Scientifically reserved or deferred" if k in reserved else "",
                owner_block="Blocked by an owner decision" if k in owner else "",
                owner_reason=owner.get(k, ""),
                technical_block="Blocked by a technical dependency" if k in tech else "",
                technical_reason=tech.get(k, ""),
                dependencies=r["dependencies"],
                package=ready.get(k, {}).get("package", ""),
                criterion_sha256=evidence_hash(k, r),
                acceptance_criteria=r["acceptance_criteria"],
                decision_source="#48"
                if k in pending
                else ("Integrated ledger" if k in accepted else ""),
            )
        )
    return queue, ready


def table(labels: list[str], body: list[list[str]]) -> str:
    def line(values: list[str]) -> str:
        return (
            "| " + " | ".join(str(v).replace("|", r"\|").replace("\n", " ") for v in values) + " |"
        )

    return "\n".join([line(labels), line(["---"] * len(labels)), *(line(row) for row in body)])


def link(n: int) -> str:
    return f"[#{n}]({PROJECT}/pull/{n})"


def rev(h: str) -> str:
    return f"`{h[:12]}`"


def csv_view(queue: list[Row]) -> str:
    data = io.StringIO()
    writer = csv.DictWriter(data, list(queue[0]), lineterminator="\n")
    writer.writeheader()
    for row in queue:
        require(
            not any(v.lstrip().startswith(("=", "@", "+", "-")) for v in row.values()),
            "unsafe spreadsheet value",
        )
        writer.writerow(row)
    return data.getvalue()


def packages(ready: dict[str, Context], rows: dict[str, Row]) -> str:
    if not ready:
        return (
            "No routine acceptance request. Each candidate still needs independently "
            "supported evidence for every part of the original criterion."
        )
    lines = []
    for name in sorted({r["package"] for r in ready.values()}):
        lines.append(f"### {name}\n\nOne proposed owner decision for the following criteria.")
        for key, r in ready.items():
            if r["package"] != name:
                continue
            fields = [
                ["Original requirement", rows[key]["original_text"]],
                ["Original criterion", rows[key]["acceptance_criteria"]],
            ]
            fields.extend(
                [k.capitalize(), r[k]]
                for k in (
                    "head",
                    "base",
                    "tree",
                    "positive",
                    "negative",
                    "compatibility",
                    "evidence",
                    "limitations",
                )
            )
            fields.extend(
                [role.title(), f"{proof['disposition']} · {proof['issuer']} · {proof['digest']}"]
                for role, proof in r["proofs"].items()
            )
            fields.extend(
                [
                    ["Recommendation", "Accept. " + r["rationale"]],
                    ["Accept", r["accept"]],
                    ["Defer", r["defer"]],
                ]
            )
            lines.append(
                f"#### {key} · {r['capability']}\n\n"
                + table(["Decision evidence", "Record"], fields)
            )
    return "\n\n".join(lines)


def history_view(items: list[Context]) -> str:
    out = []
    for c in items:
        src = c["source"]
        if src.startswith(PROJECT + "/pull/"):
            src = link(c["pr"])
        advanced = c["advanced"]
        n = "Unknown" if advanced is None else str(len(advanced))
        ids = ", ".join(advanced or [])
        capability = c["capability"]
        checks = (
            f"{c['validation']} Behavior — {c['behavior']} Compatibility — {c['compatibility']}"
        )
        out.append(
            [c["date"] + " · " + rev(c["head"]), capability, n, checks, c["limitation"], src]
        )
        if ids:
            out[-1][1] += f"<br>{ids}"
    return table(
        [
            "Date and revision",
            "Capability and mapped requirements",
            "IDs",
            "Validation and review",
            "Limits",
            "Source",
        ],
        out,
    )


def rollup(q: list[Row]) -> str:
    group = []
    for cat, title in [
        (ACTIVE[0], "Implementation"),
        (ACTIVE[1], "Acceptance/control"),
        ("", "Total"),
    ]:
        members = [r for r in q if not cat or r["category"] == cat]
        counts = Counter(r["classification"] for r in members)
        group.append(
            [
                title,
                str(len(members)),
                *(str(counts[col]) for col in (INTEGRATED, PENDING, READY, WAIT, PARTIAL, OPEN)),
            ]
        )
        require(sum(int(v) for v in group[-1][2:]) == len(members), "nonexclusive progress")
    return table(
        [
            "Category",
            "Total",
            "Accepted on main",
            "Accepted off main",
            "Recommended",
            "Awaiting verification",
            "Partial",
            "Open",
        ],
        group,
    )


def ordered_controls(snapshot: Context) -> str:
    rows = []
    valid = {"Proposed", "Implemented", "Activated", "Independently verified", "Degraded"}
    require(snapshot["stage"] == 1, "activation requires independent protected state")
    for item in snapshot["controls"]:
        require(
            item["state"] in valid and item["evidence"].strip() and item["limit"].strip(),
            "control observation missing",
        )
        require(
            item["state"] not in ("Activated", "Independently verified"),
            "activation evidence outside observation scope",
        )
        rows.append([item[k] for k in ("name", "state", "evidence", "limit")])
    require(len(ordered([r[0] for r in rows], "control")) >= 8, "incomplete control coverage")
    return table(["Control", "Observed state", "Evidence", "Still required"], rows)


def dashboard(s: Context, h: list[Context], raw: bytes, schedule: str) -> dict[str, str]:
    queue, ready = reconcile(s, h, raw, schedule)
    rows = source(raw)
    q = [r for r in queue if r["category"] in ACTIVE]
    total = len(q)
    active = Counter(r["classification"] for r in q)
    a, b, p = active[INTEGRATED], active[PENDING], active[READY]
    full = rollup(q)
    main = s["main"]
    f = s["pending"]
    controls = ordered_controls(s)

    def ids(col: str) -> str:
        return ", ".join(r["requirement_id"] for r in q if r["classification"] == col) or "None"

    def mapping(obj: dict[str, str]) -> str:
        return "\n".join(f"- {k} — {v}" for k, v in sorted(obj.items())) or "None recorded."

    pending = (
        f"{link(48)} carries {b} existing owner decisions against {rev(f['implementation'])}. "
        "These are already accepted. Their integration is separate. "
        f"See the [recorded decision]({PROJECT}/blob/{f['head']}/status/"
        "DECISIONS.md#december-1-owner-acceptance-of-14-requirements)."
        if b
        else "No prior acceptance remains pending integration."
    )
    summary = (
        f"Of **{total} governed requirements**, **{a}** are accepted on main "
        f"and **{b}** are owner accepted pending integration. "
        f"That leaves **{total - a - b}** without formal acceptance. "
        f"**{p}** are recommended for a new owner decision."
    )
    next_items = packages(ready, rows)
    action = f"""# Owner decisions

{summary}

{pending}

## R-MD-084 · How should completion be recorded?

**Recommendation** — Keep separate fields for the raw event chain and the
verified attempt. A final raw marker means event recording reached its end.
Only a valid receipt after independent verification may release completed
measurements. This preserves late failures even when the raw chain looks complete.

| Option | Consequence |
| --- | --- |
| Keep two fields | Readers can distinguish late failures. The verified outcome governs. |
| Use only verified status | One public field is simpler. Raw progress is harder to compare. |
| Defer | Keep the safeguards and withhold acceptance until the interpretation is settled. |

This is a decision on interpretation. The [ledger](REMAINING_SCOPE_RECONCILIATION.csv)
still records partial implementation. None of the options converts a failed run
into a completion.

## Qualified history

Keep **R-MD-109** partial. The original invocation at {rev(s["dictionary"])} failed
without a receipt. Its contemporaneous cause is unknown. Preserve the original
91/92 separately from two subsequent successful repeats, the later 92/92 sweep
and the successor 93/93 cohort. Defer reconsideration until the owner decides
how that failure bears on the original limitations criterion. No new vote is
requested on that incomplete row.

## Integration

**Stage 1** permits sanitized branch and PR updates. The standing bootstrap
authorization has been recorded. Operational prerequisites are listed in
[control assurance](CONTROL_ASSURANCE.md). Historical PRs retain separate
dispositions. No automatic integration is enabled.

## Acceptance packages

{next_items}
"""
    acceptance = f"""# Acceptance queue

{summary}

{full}

## Decisions already made

{pending}

**Pending integration** · {ids(PENDING)}

**Formally accepted and integrated** · {ids(INTEGRATED)}

## Independent recommendations

{next_items}

## Engineering follow-up

**Technically implemented, awaiting verification** · {ids(WAIT)}

This field marks a bounded implementation with a traceable revision and
outstanding criterion checks. It conveys no review verdict. Remaining
partial and open items stay with engineering.

[Download the full CSV](ACCEPTANCE_QUEUE.csv). Each governed row appears
once, with its source unit and original criterion. The CSV also carries 119
draft methods and three explicitly deferred items outside the governed totals.
Use the [source ledger](REMAINING_SCOPE_RECONCILIATION.csv) for the original
wording, remaining behavior and dependencies. The formal ledger state stays
separate from the dated engineering classification. Standing controls, technical
dependencies, owner blocks and scientific reservations can overlap other states.
"""
    primary = sum(bool(r["standing_control"]) for r in q)
    official = Counter(r["formal_ledger_state"] for r in q)
    progress = f"""# Requirements progress

{summary}

{full}

The main ledger has {official["partial"]} partial, {official["open"]} open and
{official["not yet evidenced"]} not yet evidenced before the overlay of pending
owner decisions and technical verification. The table puts the last category
under open. The [CSV](ACCEPTANCE_QUEUE.csv) retains each source status.
The 558 original units include 339 governed requirements, 119 draft definitions,
three deferred items and 97 contextual units including 23 cross-references.

## Capabilities and validation

{history_view(s["campaigns"])}

Count evidence updates within a revision range once per ID. A projection,
another campaign or an administrative decision can touch the same ID again.
Do not sum those columns as new requirements or acceptances. Full-suite growth
from the mission candidate to the local passive delivery was 1,260 to 1,286
passes, with one Windows privilege skip in each. Focused suites overlap.

## Remaining work

{primary} requirements are routed through the standing engineering controls.
These obligations recur. Reserve protocol decisions and keep R-EC-061 draft.
See [all scheduled families](../docs/AUTONOMOUS_PHASES.md) for the entire
backlog. The following dependencies are explicit blockers. Ordinary package
dependencies appear separately in the CSV.

{mapping(s["technical_blocks"])}

### Owner decisions affecting engineering

{mapping(s["owner_blocks"])}
"""
    index = f"""# Campaign index

Start with [the current work](REQUIREMENTS_PROGRESS.md). The private registry
is the recovery source. This public index contains no executable authority.
The [historical observations](owner_history.json) and [current observations](owner_status.json)
include full revisions, trees, source references and SHA-256 digests.

## Recent campaigns and open dispositions

{history_view(s["campaigns"])}

## Reviewed history and merge records

The table preserves {len(h)} source revisions across {len({c["pr"] for c in h})}
merged PRs. Unknown review scope stays unknown. Earlier single or combined
reviews cannot satisfy the new two-role integration policy. The ID column
counts linked ledger evidence changes between each recorded base and head.
Zero indicates no change in that evidence column. It does not measure the
amount of code written. A missing comparable ledger is marked unknown.

{history_view(list(reversed(h)))}
"""
    prs = table(
        ["PR", "Scope", "Head", "Recorded base", "Status"],
        [
            [link(o["number"]), o["title"], rev(o["head"]), rev(o["base"]), o["checks"]]
            for o in sorted(s["open_prs"], key=lambda i: -i["number"])
        ],
    )
    integration = f"""# Integration status

**Stage 1 · continuous delivery only.** The list reflects a dated readback.
Recheck all live refs before acting. No historical PR receives automatic
merge authority. Published candidate checks are separate from approvals.

{prs}

{pending}

## Integration order and overlaps

1. Main {rev(main)} contains the exact reviewed {link(48)} tree.
   Both parents and the tree were checked. The PR endpoint still reported
   open and no hosted results were returned on the integrated revision.
   Preserve the discrepancy. Do not remerge or request the same decisions.
   Earlier review blocks belong to {rev("94e42a536ab4b27669e6a3ae24a580227849ea32")}.
2. Review {link(49)} against its current base. The local passive implementation
   was projected without private packet locations. Its README overlaps the
   earlier status correction. Reconcile it explicitly and retest any new
   candidate or base. The original local candidate remains preserved.
3. Observation quality and guarded recovery depend on the passive changes.
   Publish only the incremental work. A stack targeting a development branch
   needs fresh main-targeted validation before integration.
4. Keep {link(43)} separate. Reconcile six conflict regions across CLI,
   coordination, registered metrics and handoff. Retain v2-only enrollment,
   parent and digest binding, retry and mixed-definition withholding. Recheck
   the 12 selections and verify v3 rejection before a new review.

The [integration policy](CONTROL_ASSURANCE.md) also governs changes to
the harness. Preserve unresolved failures, owner decisions and scopes.
"""
    assurance = f"""# Control assurance

**Stage 1 remains active.** Implementation, activation and independently
demonstrated enforcement are different milestones. Main reported unprotected after
the base changed. Prior readback found no effective rules or listed rulesets.
Earlier successful hosted checks do not demonstrate mandatory enforcement.

{controls}

The [integration bootstrap](../docs/INTEGRATION_CONTROLS.md) explains
credential separation, policy custody and the activation tests. A skipped,
cancelled, stale, unavailable or inconclusive mandatory result blocks
integration. Preserve the historical Windows privilege skip. A junction
test is separate evidence. No live canary or autonomous merge has occurred.
"""
    nav = " · ".join(
        f"[{a}]({b}.md)"
        for a, b in zip(
            ("Owner", "Queue", "Progress", "Campaigns", "PRs", "Controls"), HEADING, strict=True
        )
    )
    views = {"ACCEPTANCE_QUEUE.csv": csv_view(queue)}
    for name, body in zip(
        HEADING, (action, acceptance, progress, index, integration, assurance), strict=True
    ):
        title, content = body.strip().split("\n", 1)
        views[name + ".md"] = (
            f"{title}\n\n{nav}\n\nObserved {s['as_of']} · main {rev(main)} · "
            f"CPU-only synthetic NON_REPORTABLE_DIAGNOSTIC\n{content}\n\n"
            "Generated by `python tools/owner_queue.py --write`. Verify with `--check`.\n"
        )
    return views


def verify_history(root: Path, snapshot: Context, history: list[Context]) -> None:
    """Additional local check with history present. No implicit fetch or branch update."""

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=root)

    def resolve(ref: str) -> str:
        require(identity(ref), "invalid revision")
        return git("rev-parse", ref + "^{tree}").decode().strip()

    for c in history + snapshot["campaigns"]:
        # A private checkpoint can be checked only by a custodian with its objects.
        require(resolve(c["head"]) == c["tree"], "stale evidence tree")
        require(identity(c["base"]), "invalid base")
        git("merge-base", "--is-ancestor", c["base"], c["head"])
        if "merge" in c:
            require(identity(c["merge"]), "invalid integration")
            git("merge-base", "--is-ancestor", c["head"], c["merge"])
    for c in [snapshot, snapshot["pending"]]:
        ref = c.get("head", c["main"])
        require(
            identity(ref) and sha(git("show", ref + ":" + LEDGER)) == c["ledger_sha256"],
            "stale acceptance evidence",
        )
    if snapshot["pending"]["ids"]:
        overlay = source(git("show", snapshot["pending"]["head"] + ":" + LEDGER))
        main = source(git("show", snapshot["main"] + ":" + LEDGER))
        require(
            main.keys() == overlay.keys()
            and all(evidence_hash(k, main[k]) == evidence_hash(k, overlay[k]) for k in main),
            "criterion drift",
        )
        require(
            {key for key, r in overlay.items() if r["requirement_status"] == "accepted complete"}
            == set(snapshot["accepted"]) | set(snapshot["pending"]["ids"]),
            "owner decision mismatch",
        )


def generate(root: Path, *, write: bool = False, check_history: bool = False) -> None:
    folder = root / "status"
    s = load_data((folder / SNAP).read_bytes())
    raw_history = (folder / HISTORY).read_bytes()
    require(sha(raw_history) == s["history_sha256"], "historical evidence drift")
    h = load_data(raw_history)
    raw = (root / LEDGER).read_bytes()
    schedule = (root / "docs/AUTONOMOUS_PHASES.md").read_text(encoding="utf-8")
    views = dashboard(s, h, raw, schedule)
    if check_history:
        verify_history(root, s, h)
    readme = (root / "README.md").read_text(encoding="utf-8")
    for name in views:
        require(f"](status/{name})" in readme, "missing README link for " + name)
    for name, content in views.items():
        path = folder / name
        if write:
            require(
                not path.is_symlink() and path.parent.resolve() == folder.resolve(),
                "untrusted target",
            )
            path.write_text(content, encoding="utf-8", newline="\n")
        else:
            require(
                path.is_file() and path.read_text(encoding="utf-8") == content,
                f"stale owner view {name}",
            )
    print(
        f"{len(views)} synchronized views, {len(h)} historical revisions, "
        "339 governed requirements plus 122 reserved rows"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument(
        "--history",
        action="store_true",
        help="Also check local Git objects including private candidates",
    )
    options = parser.parse_args()
    generate(ROOT, write=options.write, check_history=options.history)
