"""Validate the WP00 ledger against the supplied v1.0 handoff. Read-only, standard library."""

import csv
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

CATEGORIES = {
    "implementation requirement",
    "acceptance/control requirement",
    "draft methodological definition",
    "source-explicitly deferred item",
    "historical instruction",
    "explanatory material",
    "table header",
    "duplicate/cross-reference",
}
STATES = {
    "accepted complete",
    "partial",
    "open",
    "not yet evidenced",
    "source-explicitly deferred",
    "draft methodology",
    "context",
}
SOURCE_FIELDS = (
    "source_unit_id",
    "source_alias",
    "source_file",
    "source_section",
    "source_export_line",
    "unit_kind",
    "original_metric_id",
    "original_text",
    "scope_disposition",
    "package_source_file",
)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def check(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def check_phase_routes(schedule: str, rows: list[dict[str, str]]) -> None:
    outstanding = {
        row["requirement_id"]
        for row in rows
        if row["unit_category"] in {"implementation requirement", "acceptance/control requirement"}
        and row["requirement_status"] in {"open", "partial", "not yet evidenced"}
    }
    routed: set[str] = set()
    for line in schedule.splitlines():
        if not re.match(r"^\| [A-Z]\. ", line):
            continue
        for group in line.split("|")[2].split():
            match = re.fullmatch(r"(WO|TM|EC|FM|MD)([0-9,-]+)", group)
            if match is None:
                raise ValueError(f"Invalid phase routing group {group}")
            for span in match[2].split(","):
                bounds = re.fullmatch(r"(\d{3})(?:-(\d{3}))?", span)
                if bounds is None:
                    raise ValueError(f"Invalid requirement range {span}")
                start = int(bounds[1])
                end = int(bounds[2] or bounds[1])
                check(start <= end, f"Reversed phase routing range {span}")
                for number in range(start, end + 1):
                    requirement = f"R-{match[1]}-{number:03}"
                    check(requirement not in routed, f"Duplicate phase routing for {requirement}")
                    routed.add(requirement)
    check(routed == outstanding, f"Phase routing differs: {sorted(routed ^ outstanding)}")
    print(f"{len(routed)} unique outstanding requirements routed exactly once")


def main(package: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    template = package / "08_SOURCE_UNIT_RECONCILIATION.csv"
    check(
        hashlib.sha256(template.read_bytes()).hexdigest()
        == "259209d49e39ae3524fa8d2071a46f13182dcdc51965b12a39eebbaa4d03dd2f",
        "template differs from the preserved handoff",
    )
    original = read_rows(template)
    inventory = read_rows(package / "repository_snapshot/docs/PHASE2_ORIGINAL_SCOPE_INVENTORY.csv")
    rows = read_rows(root / "status/REMAINING_SCOPE_RECONCILIATION.csv")
    sources = {row["source_unit_id"] for row in original}
    check(len(sources) == len(rows) == len(inventory) == len(original) == 558, "source count")
    check(original[0].keys() == rows[0].keys(), "schema")
    exports = {
        path: (package / path).read_text(encoding="utf-8").splitlines()
        for path in {r["package_source_file"] for r in original}
    }
    register = json.loads((package / "07_WORK_PACKAGE_REGISTER.json").read_text(encoding="utf-8"))
    packages = {p["id"] for p in register["work_packages"]}
    streams = {f"SC-{i:02}" for i in range(1, 19)}
    seen_packages: set[str] = set()
    seen_streams: set[str] = set()
    requirement_ids: set[str] = set()
    links: set[str] = set()
    evidence_paths(rows, root)
    for row, orig, archived in zip(rows, original, inventory, strict=True):
        unit = row["source_unit_id"]
        for field in SOURCE_FIELDS:
            check(row[field] == orig[field], f"{unit} changed {field}")
            if field in archived:
                check(orig[field] == archived[field], f"{unit} source inventory mismatch {field}")
        source_line = exports[row["package_source_file"]][int(row["source_export_line"]) - 1]
        check(source_line.strip() == row["original_text"], f"{unit} source line")
        category, state = row["unit_category"], row["requirement_status"]
        check(category in CATEGORIES and state in STATES, f"{unit} classification")
        check("PENDING_RECONCILIATION" not in row["current_reconciliation_state"], unit)
        ids = set(re.findall(r"R-(?:WO|TM|MD|EC|FM)-\d{3}(?:[.][a-z0-9]+)?", row["requirement_id"]))
        links.update(ids)
        if category != "duplicate/cross-reference":
            requirement_ids.update(ids)
        if category in {
            "implementation requirement",
            "acceptance/control requirement",
            "draft methodological definition",
            "source-explicitly deferred item",
            "duplicate/cross-reference",
        }:
            check(bool(ids), f"{unit} lacks requirement link")
        wp = set(re.findall(r"WP\d{2}", row["work_package_ids"]))
        sc = set(re.findall(r"SC-\d{2}", row["workstream_ids"]))
        check(wp <= packages and sc <= streams, f"{unit} unknown allocation")
        seen_packages.update(wp)
        seen_streams.update(sc)
        if state not in {"context", "source-explicitly deferred"}:
            check(bool(wp and sc), f"{unit} missing allocation")
        if state in {
            "partial",
            "open",
            "not yet evidenced",
            "draft methodology",
            "accepted complete",
        }:
            for field in ("remaining_behavior", "acceptance_criteria", "dependencies"):
                check(bool(row[field].strip()), f"{unit} missing {field}")
        if state == "accepted complete":
            for field in (
                "code_paths",
                "test_paths",
                "accepted_commit",
                "review_record",
                "implementation_and_acceptance_evidence",
            ):
                check(bool(row[field].strip()), f"{unit} lacks accepted evidence in {field}")
    check(links <= requirement_ids, f"dangling requirement links {links - requirement_ids}")
    check(seen_packages == packages and seen_streams == streams, "scope coverage")
    families = {"SEC": 7, "MIS": 6, "POL": 7, "SAF": 6, "GOV": 5, "CAL": 6, "GEN": 5, "OPS": 5}
    metrics = Counter(row["original_metric_id"] for row in rows if row["original_metric_id"])
    check(
        metrics == Counter(f"{f}-{i:03}" for f, n in families.items() for i in range(1, n + 1)),
        "metric IDs",
    )
    print(
        f"{len(rows)} source units, {len(metrics)} metric IDs, "
        f"{len(seen_streams)} workstreams, {len(seen_packages)} packages"
    )
    print("Unit categories", dict(Counter(r["unit_category"] for r in rows)))
    print("Unit states", dict(Counter(r["requirement_status"] for r in rows)))
    check_phase_routes((root / "docs/AUTONOMOUS_PHASES.md").read_text(encoding="utf-8"), rows)
    subprocess.run(
        [sys.executable, "-B", str(root / "tools/owner_queue.py"), "--check"],
        cwd=root,
        check=True,
    )


def audit_commits(revisions: list[str]) -> None:
    """Inspect older immutable snapshots with this checkout's policy. No candidate imports."""
    import importlib
    import io

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "tools"))
    try:
        integrity = importlib.import_module("integration.criteria")
        policy = importlib.import_module("integration.scope").POLICY["criterion_integrity"]
    finally:
        sys.path.pop(0)

    def git(*args: str) -> bytes:
        return subprocess.check_output(
            ["git", "--no-optional-locks", "--no-replace-objects", *args], cwd=root
        )

    for ref in revisions:
        check(bool(re.fullmatch("[0-9a-f]{40}", ref)), "full commit SHA required")
        check(git("rev-parse", ref + "^{commit}").decode().strip() == ref, "unexpected revision")
        raw = git("show", ref + ":" + integrity.LEDGER)
        result = integrity.observe(
            raw, git("show", ref + ":" + integrity.DECISIONS), policy, history=True
        )
        evidence_paths(
            list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)),
            root,
        )
        print(
            "Historical comparison only",
            ref,
            result["version"],
            result["accepted"],
            result["criteria"],
        )


def evidence_paths(rows: list[dict[str, str]], root: Path) -> None:
    trees: dict[str, set[str]] = {}
    for row in rows:
        unit = row["source_unit_id"]
        revision = row["accepted_commit"] or "d5a29699e14409bfd54d30c51117c81077639ee6"
        check(re.fullmatch(r"[a-f0-9]{40}", revision) is not None, f"{unit} evidence revision")
        if revision not in trees:
            git = ["git", "--no-optional-locks", "--no-replace-objects"]
            check(
                subprocess.check_output([*git, "cat-file", "-t", revision], cwd=root).strip()
                == b"commit",
                f"{unit} evidence must name a commit",
            )
            listing = subprocess.check_output([*git, "ls-tree", "-r", "-z", revision], cwd=root)
            trees[revision] = {
                item.split(b"\t", 1)[1].decode("utf-8")
                for item in listing.split(b"\0")
                if item.startswith((b"100644 blob ", b"100755 blob "))
            }
        for column in ("code_paths", "test_paths"):
            refs = row[column].split(" | ") if row[column] else []
            check(len(set(refs)) == len(refs), f"{unit} repeated {column}")
            for path in refs:
                check(path in trees[revision], f"{unit} missing {path} at {revision}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--audit-commits":
        check(len(sys.argv) > 2, "supply at least one revision")
        audit_commits(sys.argv[2:])
    else:
        main(Path(sys.argv[1]))
