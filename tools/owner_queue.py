"""Generate the public owner views from the WP00 ledger and dated evidence observations.

The report cannot grant acceptance or integration authority. Reproduction is offline by
default. An additional full-clone audit checks the observed repository revisions.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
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
# Bind the dated PR 44 and 45 assessments independently of a regenerated
# history digest. Each record covers its judgments and all three review roles.
RETROSPECTIVE = {
    "e054898c35d71099d4cd77b1160b711c12371eaf": (
        "cdaf62d0f573df3602ec0029323e9b29d9790dd9cf1d4ecc388566e2945f4d24"
    ),
    "0f3997c4408c100d00dc6de90ea6a595bdb2fa2b": (
        "027b629a4fdd6b2d4c706df0e17dfe0d78b277ce8c6bf02b78cab9cfec591af6"
    ),
}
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


def source(raw: bytes, *, history: bool = False) -> dict[str, Row]:
    entries = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    require(len(entries) == 558, "source unit count changed")
    ordered([r["source_unit_id"] for r in entries], "source unit")
    policy = importlib.import_module("integration.scope").POLICY["criterion_integrity"]
    importlib.import_module("integration.criteria").inspect_rows(entries, policy, history=history)
    rows: dict[str, Row] = {}
    for r in entries:
        state = r["requirement_status"]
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


def record_hash(value: object) -> str:
    return sha(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    )


def verify_recommendations(
    snapshot: Context, rows: dict[str, Row], campaigns: dict[str, Context], excluded: set[str]
) -> dict[str, Context]:
    """A package needs criterion-level evidence and two dispositions on one revision."""
    result: dict[str, Context] = {}
    reviewed: dict[str, str] = {}
    archived: dict[str, list[Context]] = {}
    for revision, expected in RETROSPECTIVE.items():
        require(
            revision in campaigns and record_hash(campaigns[revision]) == expected,
            "missing or changed retrospective evidence",
        )
        for requirement in campaigns[revision]["judgments"]:
            require(requirement not in reviewed, "ambiguous historical judgment")
            reviewed[requirement] = revision
        for receipt in campaigns[revision]["verified_scope"]:
            archived.setdefault(receipt["digest"], []).append(receipt)
    for item in snapshot["recommendations"]:
        key = item["id"]
        require(
            key not in result and key not in excluded and key in rows,
            "duplicate or ineligible recommendation",
        )
        head = item["head"]
        require(reviewed.get(key, head) == head, "reassigned retrospective evidence")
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
            if proof["digest"] in archived:
                require(proof in archived[proof["digest"]], "reassigned historical review")
            signers.add(proof["issuer"])
        require(
            len(signers) == len(roles) and not item["outstanding"], "unresolved or shared review"
        )
        if "judgments" in campaign:
            decision = snapshot["assessment"]
            require(
                campaign["assessment_sha256"] == record_hash(decision)
                and campaign["judgments"].get(key) == record_hash(item)
                and type(item["qualified"]) is bool
                and item["package"].startswith(
                    "Qualified · " if item["qualified"] else "Routine · "
                )
                and all(
                    proof["source_disposition"] and proof["mapping"]
                    for proof in item["proofs"].values()
                )
                and item["assessment_sha256"] == decision["retrospective"]["assessment_sha256"]
                and item["supplemental_assessment_sha256"]
                == decision["retrospective"]["supplemental_assessment_sha256"],
                "stale or misclassified historical assessment",
            )
        result[key] = item
    return result


def before_clarification(raw: bytes) -> bytes:
    """Reconstruct only the documented eight links and one clarification in reverse.

    Both versions bind the full accepted rows. The resulting byte digest must
    equal the independently observed main ledger, including all other fields.
    """
    source(raw)
    counts = {
        "R-MD-081": 2,
        "R-MD-082": 2,
        "R-MD-088": 1,
        "R-MD-090": 1,
        "R-MD-094": 1,
        "R-MD-096": 1,
    }
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8")))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=reader.fieldnames or (), lineterminator="\n")
    writer.writeheader()
    canonical = io.StringIO()
    retained = csv.DictWriter(canonical, fieldnames=reader.fieldnames or (), lineterminator="\n")
    retained.writeheader()
    for row in reader:
        retained.writerow(row)
        key = row["requirement_id"]
        if key in counts:
            row["test_paths"] = row["test_paths"].rsplit(" | ", counts[key])[0]
        if key == "R-MD-082":
            row["remaining_behavior"] = (
                "A different prospectively expected condition cannot obtain "
                "an eligible measurement."
            )
        writer.writerow(row)
    require(canonical.getvalue().encode() == raw, "noncanonical clarification projection")
    prior = out.getvalue().encode()
    source(prior, history=True)
    return prior


def verify_view(snapshot: Context, raw: bytes) -> None:
    """The historical certificate binds two immutable inputs, never a moving main."""
    policy = importlib.import_module("integration.scope").POLICY["criterion_integrity"]
    cert = snapshot["clarification"]
    require(
        record_hash(cert) == policy["clarification_sha256"]
        and any(v["revision"] == cert["source"] for v in policy["versions"]),
        "stale clarification evidence",
    )
    require(
        snapshot["version"] == 1
        and identity(snapshot["main"])
        and identity(snapshot["ledger_sha256"], 64),
        "invalid main observation",
    )
    current = snapshot["ledger_sha256"]
    source(raw)
    if sha(raw) != current:
        _verify_ledger_parents(raw, current)
        if current == cert["base_ledger_sha256"]:
            require(sha(raw) == cert["ledger_sha256"], "wrong clarification projection")


def _engineering_records(campaigns: dict[str, Context]) -> None:
    """Follow supersessions without discarding earlier evidence or admitting an old head."""
    previews: set[str] = set()
    sources = {f"{PROJECT}/pull/{n}": n for n in (49, 51)}
    for head, item in campaigns.items():
        chain = item
        seen: set[str] = set()
        while "superseded_by" in chain:
            successor = chain["superseded_by"]
            require(
                chain["pr"] is None
                and "merge" not in chain
                and successor in campaigns
                and successor not in seen,
                "invalid campaign succession",
            )
            seen.add(successor)
            chain = campaigns[successor]
        if (
            "preview" not in item
            and "evidence_digests" not in item
            and item["source"] not in sources
            and item["pr"] not in (49, 51)
        ):
            continue
        number = sources.get(item["source"])
        require(
            number is not None
            and chain["pr"] == number
            and (not seen or campaigns[item["superseded_by"]]["source"] == item["source"]),
            "campaign successor does not match its PR",
        )
        preview = item.get("preview", {})
        digests = item.get("evidence_digests", [])
        require(
            preview.get("head") == head
            and all(identity(preview.get(k, "")) for k in ("base", "tree", "commit"))
            and preview["commit"] not in previews
            and preview["commit"] not in (preview["base"], head)
            and (preview["base"] != item["base"] or preview["tree"] == item["tree"])
            and type(digests) is list
            and bool(digests)
            and all(isinstance(d, str) and identity(d, 64) for d in digests)
            and len(set(digests)) == len(digests)
            and item["digest"] == record_hash(digests),
            "stale engineering evidence",
        )
        previews.add(preview["commit"])
        if "review_hashes" in item or "merge" in item:
            reviews = item.get("review_hashes", {})
            require(
                set(reviews) == {"behavior", "compatibility"}
                and all(d in digests for d in reviews.values())
                and len(set(reviews.values())) == 2,
                "unbound engineering review",
            )


def reconcile(
    snapshot: Context, history: list[Context], raw: bytes, schedule: str
) -> tuple[list[Row], dict[str, Context]]:
    rows = source(raw)
    verify_view(snapshot, raw)
    require(
        snapshot.get("dictionary") == "337b6aef650583fbf85f450a331e83ec8fcb8416",
        "R-MD-109 failure identity drift",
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
    decision_roster = set(
        (
            "R-FM-023 R-MD-070 R-MD-071 R-MD-075 R-MD-081 R-MD-082 R-MD-087 "
            "R-MD-088 R-MD-090 R-MD-094 R-MD-095 R-MD-096 R-MD-103 R-MD-107"
        ).split()
    )
    if pending:
        require(follow["pr"] == 48 and pending == decision_roster, "decision roster")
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
        if c.get("pr") in {49, 51}:
            preview = c.get("preview", {})
            integrated = "merge" in c
            target = snapshot["main"]
            if c["pr"] == 51 and 49 in prs:
                target = prs[49]["head"]
            require(
                c["head"] == preview.get("head")
                and identity(preview.get("base", ""))
                and (
                    (
                        integrated
                        and c["pr"] not in prs
                        and identity(c["merge"])
                        and preview["base"] == c["base"]
                    )
                    or (not integrated and c["pr"] in prs and preview["base"] == target)
                )
                and all(identity(preview.get(key, "")) for key in ("commit", "tree")),
                "missing or stale preview",
            )
            if c["pr"] == 51 or integrated or preview["base"] == c["base"]:
                require(
                    c["base"] == preview["base"] and preview["tree"] == c["tree"],
                    "wrong stack base or preview",
                )
        campaigns[head] = c
    for number in (49, 51):
        require(
            sum(c["pr"] == number for c in campaigns.values()) == 1,
            "missing or duplicate engineering record",
        )
    if 49 in prs:
        require(51 in prs, "integration order mismatch")
    for number in {49, 51} & prs.keys():
        require(
            campaigns.get(prs[number]["head"], {}).get("pr") == number,
            "missing engineering revision",
        )
    _engineering_records(campaigns)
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
            and set(disposition[0]["advanced"]) == decision_roster <= accepted,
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
        "R-MD-084" not in owner
        and "R-MD-109" in owner
        and snapshot.get("interpretations", {}).get("R-MD-084")
        == dict(
            date="2026-12-22",
            owner_approved=True,
            authority="independently_verified_attempt",
            raw="observed_event_chain",
            reconstruction="R-MD-097",
            criterion="pending",
            decision_sha256=snapshot.get("interpretations", {})
            .get("R-MD-084", {})
            .get("decision_sha256"),
        )
        and identity(snapshot["interpretations"]["R-MD-084"].get("decision_sha256", ""), 64)
        and rows["R-MD-084"]["requirement_status"] == "partial"
        and rows["R-MD-109"]["requirement_status"] == "partial"
        and rows["R-EC-061"]["requirement_status"] == "draft methodology",
        "reserved decision drift",
    )
    for key, head in done.items():
        require(
            head in campaigns
            and "superseded_by" not in campaigns[head]
            and key in (campaigns[head]["advanced"] or []),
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
        qualified = any(r.get("qualified", False) for r in ready.values() if r["package"] == name)
        terms = (
            "Decide each qualified criterion separately. Preserve its stated limits."
            if qualified
            else "One proposed owner decision covers the following criteria."
        )
        lines.append(f"### {name}\n\n{terms}")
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
                [
                    role.title(),
                    f"{proof['disposition']} · {proof['issuer']} · {proof['digest']} "
                    + proof.get("source_disposition", ""),
                ]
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
        if src.startswith(PROJECT + "/pull/") and (c["pr"] is not None or "preview" in c):
            src = link(c["pr"] or int(src.split("/")[-1]))
        if "superseded_by" in c:
            src += " · superseded by " + rev(c["superseded_by"])
        if "merge" in c and c.get("pr") in {48, 49, 51}:
            src += " · integrated at " + rev(c["merge"])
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
    if any("assessment_sha256" in item for item in ready.values()):
        assessment = s["assessment"]
        limits = assessment["retrospective"]["limits"]
        next_items = (
            f"{assessment['basis']}\n\n{assessment['source_limit']} {limits}\n\n"
            "See [bindings](owner_status.json) and [reports](owner_history.json).\n\n" + next_items
        )

    def engineering(number: int) -> str:
        current = next(c for c in s["campaigns"] if c.get("pr") == number)
        name = f"{link(number)} at {rev(current['head'])}"
        if "merge" in current:
            return (
                f"{name} integrated at {rev(current['merge'])}. "
                "Preserve the review and post-merge records."
            )
        base = current["preview"]["base"]
        target = "main" if base == main else "its predecessor"
        return (
            f"{name} has a preview on {target} {rev(base)}. "
            "Repeat validation and both reviews on any changed candidate or base."
        )

    active_prs = {p["number"] for p in s["open_prs"]}
    dependency = (
        f"{link(51)} depends on {link(49)}."
        if 49 in active_prs
        else f"{link(51)} targets integrated main {rev(main)} after {link(49)}."
        if 51 in active_prs
        else f"The {link(49)} and {link(51)} engineering sequence is integrated."
    )
    state48 = (
        "The PR endpoint still showed open at this observation."
        if any(p["number"] == 48 for p in s["open_prs"])
        else "The redundant PR was closed after verifying both parents and the integrated tree."
    )
    action = f"""# Owner decisions

{summary}

{pending}

## R-MD-084 · Interpretation approved

The owner [approved the split](DECISIONS.md#december-22-2026--owner-interpretation-of-r-md-084)
on December 22. Raw progress ends at the observed event marker. Only an
independently verified attempt with a valid receipt and all applicable
evidence may supply completed measurements. A late failure stays visible.
R-MD-097 reconstruction uses raw events alone. This decision supersedes
the earlier pending-decision note in the main ledger. Demonstration of the
full criterion and formal acceptance remain separate.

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

### Documentation clarification

The [fourteen-decision audit](../docs/work_orders/ACCEPTANCE_INTEGRITY.md)
confirmed the original R-FM-023 criterion and the two separate disposition and
criterion fields. The R-MD-082 clarification preserves scenario and condition.
The integrated roster stays unchanged. This checkout includes the separate
clarification at {rev(s["clarification"]["source"])} and eight direct test references.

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

An [integrity audit](../docs/work_orders/ACCEPTANCE_INTEGRITY.md) found no
loss of criterion text. The R-MD-082 clarification covers both enrolled
identities. All {s["clarification"]["focused"]} focused checks passed at the
original main {rev(s["clarification"]["main"])} and on the clarification
branch. No new acceptance followed.

## Capabilities and validation

{history_view(s["campaigns"])}

Count evidence updates within a revision range once per ID. A projection,
another campaign or an administrative decision can touch the same ID again.
Do not sum those columns as new requirements or acceptances. Full-suite growth
from the mission candidate to the local passive delivery was 1,260 to 1,286
passes, with one Windows privilege skip in each. The reviewed passive
projection reached 1,297 passes with the same exception. Focused suites overlap.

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

1. Main {rev(main)} includes the {link(48)} integration at {rev(s["clarification"]["main"])}.
   {state48} No post-merge hosted results were available for that integration.
   Keep all fourteen decisions once.
   Earlier blocks belong to {rev("94e42a536ab4b27669e6a3ae24a580227849ea32")}.
2. {engineering(49)}
3. {engineering(51)}
   {dependency} Require both hosted jobs on the current
   target and verify the preview parents and tree. Keep the proposed change
   to workflow scope in {link(50)}, the dedicated bootstrap.
   Its table entry describes the prior observed revision of this reporting PR.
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


# The reserved #51 join has two immutable parents. These are evidence
# versions, never a change to main, a new approval or a moving allowlist.
_ENGINEERING = "a96ebacb82d91dad9cb783e33e5537635344aa45"
_JOIN = (
    "05eb3aaede39b7ebeba1ba5bb336fe4e37d21b435281a9bba0090daa158f1ddc",  # main
    "71d6ef3db8120be75f4609e98879b3bbd911a17705114ee2c234804f0b14d2ea",  # clarified
    "98d4a24fa8c201aa6da3ff6abe9edd9d714e833dfa8706212ccabd93a8cc7eba",  # #51
    "ca45792e1c19244c722f73ddabefb1b30f32dbc05387b6e561d8a4e49ed784df",  # join
)


def engineering_join(main: bytes, clarified: bytes, engineering: bytes) -> bytes:
    """Reproduce both edges without changing any owner decision or accepted row."""
    require(tuple(map(sha, (main, clarified, engineering))) == _JOIN[:3], "unreviewed inputs")
    require(before_clarification(clarified) == main, "wrong main ledger")
    originals = source(main, history=True)
    proposed = source(engineering, history=True)
    require(originals.keys() == proposed.keys(), "incomplete engineering roster")
    changed = 0
    for key, row in originals.items():
        fields = {k for k in row if proposed[key][k] != row[k]}
        if fields:
            require(
                row["requirement_status"] != "accepted complete"
                and fields <= {"remaining_behavior", "implementation_and_acceptance_evidence"},
                "reserved ledger change",
            )
            changed += 1
    require(changed == 69, "unexpected engineering evidence")
    # Apply only the six exact clarification rows to the engineering input.
    reader = csv.DictReader(io.StringIO(engineering.decode("utf-8")))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=reader.fieldnames or (), lineterminator="\n")
    writer.writeheader()
    approved = source(clarified)
    for item in reader:
        key = item["requirement_id"]
        if key in originals and originals[key] != approved[key]:
            require(originals[key] == item, "overlapping evidence")
            item = approved[key]
        writer.writerow(item)
    joined = out.getvalue().encode()
    require(
        sha(joined) == _JOIN[3] and before_clarification(joined) == engineering,
        "incorrect evidence projection",
    )
    return joined


def _verify_ledger_parents(raw: bytes, current: str) -> None:
    prior = sha(before_clarification(raw))
    require(
        prior == current or (current, prior, sha(raw)) == (_JOIN[0], _JOIN[2], _JOIN[3]),
        "stale ledger observation",
    )


def verify_main_roster(snapshot: Context, rows: dict[str, Row]) -> None:
    observed = {k for k, r in rows.items() if r["requirement_status"] == "accepted complete"}
    require(observed == set(snapshot["accepted"]), "integrated roster differs from main")


def verify_history(root: Path, snapshot: Context, history: list[Context]) -> None:
    """Additional local check with history present. No implicit fetch or branch update."""

    def git(*args: str) -> bytes:
        return subprocess.check_output(
            ["git", "--no-optional-locks", "--no-replace-objects", *args], cwd=root
        )

    def resolve(ref: str) -> str:
        require(identity(ref), "invalid revision")
        return git("rev-parse", ref + "^{tree}").decode().strip()

    require(
        snapshot.get("dictionary") == "337b6aef650583fbf85f450a331e83ec8fcb8416"
        and resolve(snapshot["dictionary"]) == "e29fabe4ee80cbaefd1ff3882904fbb1c497faf2",
        "R-MD-109 failure identity drift",
    )
    for c in history + snapshot["campaigns"]:
        # A private checkpoint can be checked only by a custodian with its objects.
        require(resolve(c["head"]) == c["tree"], "stale evidence tree")
        require(identity(c["base"]), "invalid base")
        git("merge-base", "--is-ancestor", c["base"], c["head"])
        if "merge" in c:
            require(identity(c["merge"]), "invalid integration")
            git("merge-base", "--is-ancestor", c["head"], c["merge"])
            if c["pr"] in {48, 49, 51}:
                git("merge-base", "--is-ancestor", c["merge"], snapshot["main"])
                require(
                    resolve(c["merge"]) == c["tree"]
                    and git("show", "-s", "--format=%P", c["merge"]).decode().split()
                    == [c["base"], c["head"]],
                    "integration parents or tree changed",
                )
        if "preview" in c:
            preview = c["preview"]
            require(
                resolve(preview["commit"]) == preview["tree"]
                and git("show", "-s", "--format=%P", preview["commit"]).decode().split()
                == [preview["base"], c["head"]],
                "wrong preview parents or tree",
            )
        if "superseded_by" in c:
            git("merge-base", "--is-ancestor", c["head"], c["superseded_by"])
    certificate = snapshot["clarification"]
    require(
        sha(git("show", certificate["source"] + ":" + LEDGER)) == certificate["ledger_sha256"]
        and sha(git("show", certificate["main"] + ":" + LEDGER))
        == certificate["base_ledger_sha256"],
        "wrong clarification",
    )
    git("merge-base", "--is-ancestor", certificate["main"], certificate["source"])
    git("merge-base", "--is-ancestor", certificate["main"], snapshot["main"])
    original = git("show", snapshot["main"] + ":" + LEDGER)
    if sha((root / LEDGER).read_bytes()) == _JOIN[3]:
        git("merge-base", "--is-ancestor", _ENGINEERING, "HEAD")
        git("merge-base", "--is-ancestor", snapshot["main"], _ENGINEERING)
        projection = engineering_join(
            original,
            git("show", "227ab8d399f9104bcbf5ff0ce8ba52faee1242c3:" + LEDGER),
            git("show", _ENGINEERING + ":" + LEDGER),
        )
        require((root / LEDGER).read_bytes() == projection, "wrong engineering projection")
    rows = source(original, history=True)
    verify_main_roster(snapshot, rows)
    require(
        any(
            c.get("pr") == 48 and c.get("merge") == certificate["main"]
            for c in snapshot["campaigns"]
        ),
        "wrong original integration",
    )
    for c in [snapshot, snapshot["pending"]]:
        ref = c.get("head", c["main"])
        require(
            identity(ref) and sha(git("show", ref + ":" + LEDGER)) == c["ledger_sha256"],
            "stale acceptance evidence",
        )
    if snapshot["pending"]["ids"]:
        overlay = source(git("show", snapshot["pending"]["head"] + ":" + LEDGER))
        main = rows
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
    decisions = (folder / "DECISIONS.md").read_text(encoding="utf-8").split("\n## ")
    matches = [
        "## " + x.strip()
        for x in decisions
        if x.startswith("December 22, 2026 · Owner interpretation of R-MD-084\n")
    ]
    require(
        len(matches) == 1
        and sha(matches[0].encode()) == s["interpretations"]["R-MD-084"]["decision_sha256"],
        "missing owner interpretation",
    )
    raw_history = (folder / HISTORY).read_bytes()
    require(sha(raw_history) == s["history_sha256"], "historical evidence drift")
    h = load_data(raw_history)
    raw = (root / LEDGER).read_bytes()
    policy = importlib.import_module("integration.scope").POLICY["criterion_integrity"]
    importlib.import_module("integration.criteria").observe(
        raw, (folder / "DECISIONS.md").read_bytes(), policy
    )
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
