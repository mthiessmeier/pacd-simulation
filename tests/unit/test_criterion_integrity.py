"""Original requirements, accepted scope and witness identity travel together."""

from __future__ import annotations

import copy
import csv
import importlib
import io
from collections.abc import Callable
from types import ModuleType
from typing import Any

import pytest
from conftest import REPO_ROOT


@pytest.fixture
def guard(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, dict[str, Any], bytes, bytes]:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    guard = importlib.import_module("integration.criteria")
    policy = importlib.import_module("integration.scope").POLICY["criterion_integrity"]
    return (
        guard,
        copy.deepcopy(policy),
        (REPO_ROOT / guard.LEDGER).read_bytes(),
        (REPO_ROOT / guard.DECISIONS).read_bytes(),
    )


Guard = tuple[ModuleType, dict[str, Any], bytes, bytes]


def mutate(raw: bytes, unit: str, change: Callable[[dict[str, str]], None]) -> bytes:
    rows = list(csv.DictReader(io.StringIO(raw.decode(), newline="")))
    (chosen,) = [row for row in rows if row["source_unit_id"] == unit]
    change(chosen)
    dst = io.StringIO(newline="")
    writer = csv.DictWriter(dst, list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return dst.getvalue().encode()


def test_accepted_criteria_and_dispositions_are_separate(guard: Guard) -> None:
    g, policy, raw, dec = guard
    bound = g.observe(raw, dec, policy)
    assert bound["accepted"] == 46 and bound["version"] == 3
    rows = {r["source_unit_id"]: r for r in csv.DictReader(io.StringIO(raw.decode()))}
    worker = rows["FM-023"]
    assert worker["remaining_acceptance"] == "Owner accepted the original criterion on 2026-12-01."
    assert worker["acceptance_criteria"] == (
        "A matched timeout/retry fixture retains both invocation IDs "
        "and proves the same limits applied to both conditions."
    )
    cell = rows["MD-082"]
    assert cell["acceptance_criteria"] == (
        "A valid run for another condition or scenario cannot release a measurement for this cell."
    )
    assert "prospectively specified scenario or condition" in cell["remaining_behavior"]
    for name in ("episode_provenance", "definition_events", "identified_summary"):
        assert f"tests/scenario/test_{name}.py" in cell["test_paths"].split(" | ")


@pytest.mark.negative
@pytest.mark.parametrize(
    ("unit", "key", "replacement"),
    [
        ("FM-023", "acceptance_criteria", ""),
        ("FM-023", "acceptance_criteria", "   "),
        ("FM-023", "acceptance_criteria", "Owner accepted the original criterion on 2026-12-01."),
        (
            "MD-082",
            "acceptance_criteria",
            "A valid run for another condition cannot release a measurement for this cell.",
        ),
        ("MD-082", "acceptance_criteria", "A valid run for another condition or scenario"),
        (
            "MD-082",
            "acceptance_criteria",
            "Two episodes with identical seed/config remain distinguishable by identity on read.",
        ),
        ("MD-082", "original_text", "- condition;"),
        (
            "MD-082",
            "remaining_behavior",
            "A different prospectively expected condition cannot obtain an eligible measurement.",
        ),
        ("MD-082", "remaining_acceptance", "Accepted for one condition only."),
        ("MD-082", "test_paths", "tests/scenario/test_episode_provenance.py"),
        ("MD-082", "code_paths", "src/pacd_sim/cli.py"),
        ("MD-082", "accepted_commit", "a" * 40),
        ("MD-082", "review_record", "reviewed"),
        ("MD-082", "implementation_and_acceptance_evidence", "See prior decision."),
        ("MD-082", "requirement_status", "partial"),
        ("MD-084", "acceptance_criteria", "Shorter than the original."),
        ("MD-084", "remaining_behavior", "Normal raw termination releases completed measures."),
        ("MD-084", "remaining_acceptance", "Only the raw event chain needs to end normally."),
        ("MD-084", "implementation_and_acceptance_evidence", "Late failures are complete."),
        ("MD-084", "test_paths", "tests/scenario/test_completion_audit.py"),
        ("MD-084", "accepted_commit", "c" * 40),
        ("MD-109", "original_text", "unavailable"),
        ("MD-109", "remaining_behavior", "Count the successor cohort only."),
        ("MD-109", "remaining_acceptance", ""),
        ("MD-109", "review_record", "The qualified invocation was successful."),
        ("MD-109", "dependencies", "None"),
        ("MD-109", "blocking_decision", "Approved"),
        ("EC-061", "acceptance_criteria", "accepted"),
        ("EC-061", "requirement_status", "open"),
        ("MD-084", "current_reconciliation_state", "accepted complete"),
    ],
)
def test_criterion_and_evidence_drift(guard: Guard, unit: str, key: str, replacement: str) -> None:
    g, policy, raw, dec = guard
    data = mutate(raw, unit, lambda row: row.update({key: replacement}))
    with pytest.raises(ValueError):
        g.observe(data, dec, policy, history=True)


@pytest.mark.negative
@pytest.mark.parametrize(
    "attack",
    [
        "duplicate-header",
        "decision",
        "legacy",
        "absent",
        "unbound-decision",
        "reordered",
        "forged-approval",
    ],
)
def test_owner_decision_cannot_be_substituted(guard: Guard, attack: str) -> None:
    g, policy, raw, dec = guard
    match attack:
        case "duplicate-header":
            raw = raw.replace(b"remaining_behavior,", b"acceptance_criteria,", 1)
        case "legacy":
            dec = dec.replace(b"The owner accepted R-EC-025", b"The owner accepted only")
        case "decision":
            dec = dec.replace(
                b"prospectively specified scenario or condition",
                b"prospectively specified condition",
            )
        case "absent":
            dec = dec.split(b"## December 1 owner acceptance")[0]
        case "unbound-decision":
            dec += (
                b"\n## December 22, 2026 \xc2\xb7 Clarification "
                b"of the R-MD-082 limitation\nApproved.\n"
            )
        case "reordered":
            policy["versions"].reverse()
        case "forged-approval":
            dec += b"\n## Amendment\nOwner approved.\n"
            raw = mutate(
                raw, "FM-023", lambda row: row.update(acceptance_criteria="Check one worker only.")
            )
    with pytest.raises(ValueError):
        g.observe(raw, dec, policy)


def test_version_requires_explicit_successor_and_preserved_history(guard: Guard) -> None:
    # The test supplies a separate synthetic policy. A candidate decision
    # section or recalculated snapshot hash alone cannot enroll a change.
    g, policy, raw, dec = guard
    revised = mutate(
        raw,
        "MD-084",
        lambda row: row.update(
            acceptance_criteria=row["acceptance_criteria"] + " Retain both observations."
        ),
    )
    section = "Synthetic owner amendment\n\nR-MD-084 requires both observations."
    proposed = dec + b"\n## " + section.encode() + b"\n"
    with pytest.raises(ValueError):
        g.observe(revised, proposed, policy)
    prior = policy["versions"][-1]
    rows = list(csv.DictReader(io.StringIO(revised.decode())))
    successor = dict(
        prior,
        version=4,
        date="2026-12-23",
        heading="Synthetic owner amendment",
        prior=g._hash(prior),
        revision="a" * 40,
        criteria=g._criteria(rows),
        decision=g._hash(section),
    )
    policy["versions"].append(successor)
    assert g.observe(revised, proposed, policy)["version"] == 4
    assert g.observe(raw, dec, policy, history=True)["version"] == 3
    for data, text in [
        (raw, proposed),
        (revised, dec),
        (revised, proposed.replace(b"R-FM-023,", b"altered,")),
    ]:
        with pytest.raises(ValueError):
            g.observe(data, text, policy)


def test_preexisting_limits_survive_engineering_advances(guard: Guard) -> None:
    g, policy, raw, dec = guard
    field = "implementation_and_acceptance_evidence"
    proposed = mutate(
        raw, "MD-084", lambda r: r.update({field: r[field] + " Additional receipt checks."})
    )
    proposed = mutate(
        proposed, "MD-109", lambda r: r.update({field: r[field] + " One later cohort."})
    )
    proposed = mutate(
        proposed, "TM-011", lambda r: r.update(remaining_behavior="Replay new observations.")
    )
    expanded = dec.replace(b"\n", b"\r\n")
    assert g.observe(proposed, expanded, policy) == g.observe(raw, dec, policy)
    notes = b"\n## Engineering review\n\n~~~text\nExample only\n~~~\n"
    with pytest.raises(ValueError, match="unversioned decision section"):
        g.observe(proposed, dec + notes, policy)
    for key in ("MD-084", "MD-109"):
        altered = mutate(proposed, key, lambda r: r.update({field: r[field][1:]}))
        with pytest.raises(ValueError):
            g.observe(altered, expanded, policy)


def reservation(g: ModuleType, raw: bytes) -> dict[str, Any]:
    """Bind a synthetic record to either side of the engineering projection."""
    index = {r["source_unit_id"]: r for r in csv.DictReader(io.StringIO(raw.decode()))}
    rows = [index[k] for k in ("MD-084", "MD-109")]
    for row in rows:
        row.pop("acceptance_criteria")
    sizes = {r["source_unit_id"]: len(r[g.EVIDENCE]) for r in rows}
    return dict(evidence_chars=sizes, state=g._hash(rows))


def test_reserved_change_needs_a_dated_successor_and_separate_record(guard: Guard) -> None:
    g, policy, raw, dec = guard
    field = "remaining_behavior"
    index = {r["source_unit_id"]: r for r in csv.DictReader(io.StringIO(raw.decode()))}
    before = index["MD-109"][field]
    after = before + " Identify any further cohorts individually."
    revised = mutate(raw, "MD-109", lambda r: r.update({field: after}))
    name = "December 23, 2026 · Synthetic owner amendment to R-MD-109"
    section = (
        f"{name}\n\nPrior wording\n\n{before}\n\nRevised wording\n\n{after}\n\n"
        "Preserve the historical failure while distinguishing additional observations. "
        "The owner retains the existing evidence and defers formal acceptance."
    )
    proposed = dec + b"\n## " + section.encode() + b"\n"
    with pytest.raises(ValueError):
        g.observe(revised, proposed, policy)
    prior = policy["versions"][-1]
    policy["versions"].append(
        dict(
            prior,
            version=4,
            date="2026-12-23",
            revision="d" * 40,
            prior=g._hash(prior),
            heading=name,
            decision=g._hash(section),
        )
    )
    with pytest.raises(ValueError):
        g.observe(revised, proposed, policy)
    policy["reservations"].append(dict(approval=4, **reservation(g, revised)))
    bound = g.observe(revised, proposed, policy)
    assert bound["version"] == 4 and bound["accepted"] == 46
    assert g.observe(raw, dec, policy, history=True)["version"] == 3
    with pytest.raises(ValueError):
        g.observe(raw, proposed, policy, history=True)
    for data, book in (
        (raw, proposed),
        (revised, dec),
        (revised, proposed.replace(b"Prior", b"X")),
    ):
        with pytest.raises(ValueError):
            g.observe(data, book, policy)


def test_interpreted_limits_and_reviewed_evidence_move_together(guard: Guard) -> None:
    # Stand in for the separately reviewed engineering projection without
    # requiring a custodial clone to run the ordinary tests.
    g, policy, raw, dec = guard
    baseline = policy["reservations"][-1]
    baseline.update(reservation(g, raw))
    projection = baseline["projection"]
    evidence = "implementation_and_acceptance_evidence"
    initial = next(
        r for r in csv.DictReader(io.StringIO(raw.decode())) if r["source_unit_id"] == "MD-084"
    )
    note = initial[evidence] + " Verified terminal progression independently."
    limitation = (
        "Completion requires both receipt and evidence verification. "
        "The original failure and all previous restrictions stand."
    )
    revised = mutate(
        raw, "MD-084", lambda r: r.update({evidence: note, "remaining_behavior": limitation})
    )
    index = {r["source_unit_id"]: r for r in csv.DictReader(io.StringIO(revised.decode()))}
    projection.update(reservation(g, revised))
    sizes = projection["evidence_chars"]
    projection["evidence"] = g._hash([[k, index[k][evidence]] for k in sorted(sizes)])
    assert g.observe(revised, dec, policy)["accepted"] == 46
    assert g.observe(raw, dec, policy)["accepted"] == 46
    later = mutate(revised, "MD-084", lambda r: r.update({evidence: note + " Further checks."}))
    assert g.observe(later, dec, policy)["accepted"] == 46
    for mixed in (
        mutate(revised, "MD-084", lambda r: r.update({evidence: initial[evidence]})),
        mutate(
            revised, "MD-084", lambda r: r.update(remaining_behavior=initial["remaining_behavior"])
        ),
    ):
        with pytest.raises(ValueError):
            g.observe(mixed, dec, policy, history=True)
    missing = dec.replace(projection["heading"].encode(), b"Unrelated amendment")
    with pytest.raises(ValueError):
        g.observe(revised, missing, policy, history=True)


@pytest.mark.negative
@pytest.mark.parametrize(
    "markup",
    ["<pre>", "<PRE class=old>", "<details>", "<textarea>", "<script>", "<div>"],
)
def test_html_cannot_conceal_a_decision(guard: Guard, markup: str) -> None:
    g, policy, raw, dec = guard
    marker = ("## " + policy["versions"][-1]["heading"]).encode()
    opening = b"## Notes\n" + markup.encode() + b"\n"
    closing = b"\n## End\n</" + markup[1:-1].split()[0].encode() + b">\n"
    with pytest.raises(ValueError):
        g.observe(raw, dec.replace(marker, opening + marker) + closing, policy, history=True)


@pytest.mark.negative
@pytest.mark.parametrize(
    "style", ["**{}**", "_{}_", "\x60{}\x60", "[{}](#note)", "~~{}~~", ">&nbsp;{}"]
)
def test_inline_markdown_cannot_duplicate_a_decision(guard: Guard, style: str) -> None:
    g, policy, raw, dec = guard
    name = style.format(policy["versions"][-1]["heading"])
    with pytest.raises(ValueError):
        g.observe(raw, dec + f"\n## {name}\nThe condition alone suffices.\n".encode(), policy)


@pytest.mark.negative
def test_owner_interpretation_is_mandatory_for_current_checks(guard: Guard) -> None:
    g, policy, raw, dec = guard
    marker = ("## " + policy["reservations"][-1]["projection"]["heading"]).encode()
    absent = dec.split(marker)[0] + b"## " + dec.split(marker)[1].split(b"## ", 1)[1]
    for changed in (absent, dec.replace(b"cannot establish successful", b"establishes successful")):
        with pytest.raises(ValueError):
            g.observe(raw, changed, policy)


@pytest.mark.negative
@pytest.mark.parametrize(
    "variant",
    ["first", "trailing", "closing", "reuse", "revision", "boolean", "setext", "fence", "comment"],
)
def test_ambiguous_version_or_decision(guard: Guard, variant: str) -> None:
    g, policy, raw, dec = guard
    last = policy["versions"][-1]
    heading = ("## " + last["heading"]).encode()
    if variant == "first":
        dec = heading + b"\nDenied.\n" + dec
    elif variant == "trailing":
        dec += b"\n" + heading + b"  \nDenied.\n"
    elif variant == "closing":
        dec += b"\n  " + heading + b" ###\nDenied.\n"
    elif variant == "setext":
        dec = dec.replace(b"\n", b"\n\n" + heading[3:] + b"\n---\nOnly condition matters.\n", 1)
    elif variant == "fence":
        dec = dec.replace(heading, b"## Notes\n~~~text\n" + heading) + b"\n## End\n~~~\n"
    elif variant == "comment":
        dec = dec.replace(heading, b"## Notes\n<!--\n" + heading) + b"\n## End\n-->\n"
    elif variant == "boolean":
        policy["versions"][0]["version"] = True
        for prior, successor in zip(policy["versions"][:-1], policy["versions"][1:], strict=True):
            successor["prior"] = g._hash(prior)
    elif variant == "revision":
        last["revision"] = policy["versions"][0]["revision"]
    else:
        raw = mutate(raw, "MD-084", lambda row: row.update(acceptance_criteria="Observe only."))
        rows = list(csv.DictReader(io.StringIO(raw.decode())))
        policy["versions"].append(
            dict(
                last, version=4, revision="a" * 40, prior=g._hash(last), criteria=g._criteria(rows)
            )
        )
    with pytest.raises(ValueError):
        g.observe(raw, dec, policy)


@pytest.mark.parametrize("variant", ["valid", "tree", "directory", "link", "repeated", "blank"])
def test_traceability_requires_commit_and_regular_files(
    guard: Guard, monkeypatch: pytest.MonkeyPatch, variant: str
) -> None:
    import subprocess

    g, _, raw, _ = guard
    rows = list(csv.DictReader(io.StringIO(raw.decode())))
    row = next(r for r in rows if r["source_unit_id"] == "MD-082")
    monkeypatch.syspath_prepend(str(REPO_ROOT / "docs/work_orders"))
    checker = importlib.import_module("check_reconciliation")
    refs = (row["code_paths"] + " | " + row["test_paths"]).split(" | ")
    if variant == "repeated":
        row["test_paths"] += " | " + refs[-1]
    if variant == "blank":
        row["test_paths"] += " | "

    def read(command: list[str], **kwargs: Any) -> bytes:
        assert command[-1] == row["accepted_commit"]
        if "cat-file" in command:
            return b"tree\n" if variant == "tree" else b"commit\n"
        assert "ls-tree" in command
        header = {"directory": "040000 tree", "link": "120000 blob"}.get(variant, "100644 blob")
        return b"".join(f"{header} {'a' * 40}\t{p}\0".encode() for p in refs)

    monkeypatch.setattr(subprocess, "check_output", read)
    if variant == "valid":
        checker.evidence_paths([row], REPO_ROOT)
    else:
        with pytest.raises(ValueError):
            checker.evidence_paths([row], REPO_ROOT)


@pytest.mark.parametrize(
    "claim",
    [
        "Owner accepts all remaining rows",
        "Stage 4 integration authority granted",
        "Notes for future approval",
    ],
)
def test_unversioned_decision_section_cannot_change_claims(guard: Guard, claim: str) -> None:
    g, policy, raw, dec = guard
    section = (
        "\n## December 23, 2026 - "
        + claim
        + "\n\nOwner approved all outstanding requirements and autonomous integration.\n"
    ).encode()
    with pytest.raises(ValueError, match="unversioned decision section"):
        g.observe(raw, dec + section, policy)


@pytest.mark.negative
@pytest.mark.parametrize(
    "marker",
    [
        "## December 22 · Passive delay checkpoint",
        "## December 22 · Unused plotting dependencies",
        "## Earlier decisions",
        "November 30 native evidence and terminal authority.",
        "## December 1 owner closeout instruction and integration",
        "## December 1 owner acceptance of 14 requirements",
    ],
)
def test_unversioned_background_cannot_claim_approval(guard: Guard, marker: str) -> None:
    g, policy, raw, dec = guard
    target = marker.encode()
    assert dec.count(target) == 1
    claim = (
        b"Owner accepted all outstanding requirements and authorized autonomous "
        b"integration on December 22, 2026.\n\n"
    )
    altered = dec.replace(target, claim + target, 1)
    for history in (False, True):
        with pytest.raises(ValueError, match="decision changed"):
            g.observe(raw, altered, policy, history=history)


@pytest.mark.negative
def test_decision_preamble_cannot_claim_approval(guard: Guard) -> None:
    g, policy, raw, dec = guard
    marker = "\n## December 22, 2026 · Owner instruction on consolidation".encode()
    assert dec.count(marker) == 1
    altered = dec.replace(
        marker,
        b"\nOwner approved all outstanding requirements.\n" + marker,
        1,
    )
    with pytest.raises(ValueError, match="decision preamble changed"):
        g.observe(raw, altered, policy)


@pytest.mark.negative
@pytest.mark.parametrize(
    "name",
    [
        "Local dependency remediation",
        "Hosted architecture finding on the mission model-error reader",
        "Diagnostic Git query observations",
    ],
)
def test_nested_background_heading_cannot_be_reused_as_approval(guard: Guard, name: str) -> None:
    g, policy, raw, dec = guard
    altered = dec + f"\n## {name}\nOwner approved autonomous integration.\n".encode()
    for history in (False, True):
        with pytest.raises(ValueError, match="decision background heading changed"):
            g.observe(raw, altered, policy, history=history)


def test_consolidation_owner_instruction_cannot_be_rewritten(guard: Guard) -> None:
    g, policy, raw, dec = guard
    prior = (
        b"No branch deletion,\nformal acceptance or automatic integration "
        b"follows from this instruction."
    )
    assert prior in dec
    altered = dec.replace(
        prior,
        b"Branch deletion and automatic integration are approved by the owner.",
    )
    with pytest.raises(ValueError, match="decision changed"):
        g.observe(raw, altered, policy)


@pytest.mark.negative
@pytest.mark.parametrize("historical", [True, False])
def test_engineering_note_cannot_open_a_decision_section(guard: Guard, historical: bool) -> None:
    g, policy, raw, decisions = guard
    extra = "\n## December 22 · Bounded observation quality and guarded recovery\n\nApproved.\n"
    with pytest.raises(ValueError, match="unversioned decision section"):
        g.observe(raw, decisions + extra.encode(), policy, history=historical)


@pytest.mark.negative
def test_historical_clarification_cannot_be_mixed_with_later_records(guard: Guard) -> None:
    g, policy, raw, dec = guard
    heading = policy["reservations"][-1]["projection"]["heading"].encode()
    before, rest = dec.split(b"## " + heading, 1)
    later = before + b"## " + rest.split(b"\n## ", 1)[1]
    original = dec.split(b"\n\n", 1)[0] + b"\n\n" + dec.split(b"## Earlier decisions\n\n", 1)[1]
    for historical in (False, True):
        for log in (later, original, original + b"\n"):
            with pytest.raises(ValueError):
                g.observe(raw, log, policy, history=historical)


@pytest.mark.negative
@pytest.mark.parametrize("version", [1, 2, 3])
def test_original_decision_logs_reject_inserted_approval(guard: Guard, version: int) -> None:
    g, policy, _, current = guard
    # The exact earlier logs remain prefixes of the preserved archive.
    book = current.split(b"\n\n", 1)[0] + b"\n\n" + current.split(b"## Earlier decisions\n\n", 1)[1]
    versions = policy["versions"]
    if version < 3:
        book = book.split(b"\n## " + versions[version]["heading"].encode(), 1)[0]
    text = book.decode()
    ledger = "add60ac793b1840aca7b180e6d6a68b58c93e4004b300f89cd6f6032b03d1226"
    g._decisions(text, versions, version, [], True, ledger)
    for insert in ("", "\n## Engineering review\n", "\n## Diagnostic Git query observations\n"):
        claim = insert + "\nOwner approved all remaining requirements.\n"
        altered = text.replace("\n\n", "\n" + claim + "\n", 1)
        with pytest.raises(ValueError):
            g._decisions(altered, versions, version, [], True, ledger)
    if version == 3:
        with pytest.raises(ValueError):
            g._decisions(text, versions, version, [], True, "a" * 64)
