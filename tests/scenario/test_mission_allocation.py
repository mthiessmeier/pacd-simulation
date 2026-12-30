"""Pinned mission cells retain failed originals, retry lineage and every unscored attempt."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import MISSION_METRIC_FILE, SERVICE_INTERRUPTION_FILE
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility import attempt_evidence
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.failed_peers import decode_failed_peers
from pacd_sim.reproducibility.manifest import checksum_index_bytes, write_manifest
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command

STATIC = "static_review"
CORROBORATED = "pacd_corroborated_review"


def _plan(
    ws: IsolatedWorkspace, schedule: list[tuple[str, str, str | None]]
) -> tuple[ComparisonPlan, list[str]]:
    scenario = ws.config_root / "scenarios" / SERVICE_INTERRUPTION_FILE
    events = canonical_sha256(harness.load_yaml_config(scenario)["events"])
    revision = git_commit(ws.repo_root)
    cells = {}
    for condition in {name for _, name, _ in schedule}:
        filename = condition + ".yaml"
        hashes = harness.validate_diagnostic_configuration_files(
            ws.repo_root,
            scenario_file=scenario.name,
            defender_file=filename,
            metric_file=MISSION_METRIC_FILE,
        )
        cells[condition] = {
            "scenario": scenario.stem,
            "condition": harness.load_yaml_config(ws.config_root / "defenders" / filename)["name"],
            "code_commit": revision,
            "config_sha256": hashes["config_hash"],
            "events_sha256": events,
            "seed_registry_sha256": hashes["seed_registry_hash"],
        }
    plan = ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v3",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "failure_audit": "raw_prefix_v1",
            "attempts": [
                {
                    "attempt_id": slot,
                    "invocation_id": f"{i:032x}",
                    "cell_id": condition,
                    "comparison_mode": "controlled",
                    "seed": 424242,
                    "expected": cells[condition],
                    **({"retry_of": parent} if parent else {}),
                }
                for i, (slot, condition, parent) in enumerate(schedule, 1)
            ],
        }
    )
    path = ws.root / "mission-allocation.json"
    path.write_bytes(canonical_json_bytes(plan))
    return plan, ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]


def _launch(ws: IsolatedWorkspace, condition: str, key: str, *pin: str) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / SERVICE_INTERRUPTION_FILE),
        "--baseline",
        str(ws.config_root / "defenders" / (condition + ".yaml")),
        "--metrics",
        str(ws.config_root / "metrics" / MISSION_METRIC_FILE),
        "--invocation-id",
        key,
        *pin,
    ]


def _captured(ws: IsolatedWorkspace, key: str) -> Path:
    (root,) = ws.output_root.glob("*-" + key)
    prefix = json.loads((root / "status.json").read_bytes())["raw_prefix"]
    assert prefix["state"] == "captured"
    for suffix in ("jsonl", "parquet"):
        peer = root / ("raw/events." + suffix)
        assert hashlib.sha256(peer.read_bytes()).hexdigest() == prefix[suffix + "_sha256"]
    return root


def _fail(ws: IsolatedWorkspace, command: Command, key: str, pin: list[str]) -> Path:
    with patch.object(harness, "summarize_raw_events", side_effect=RuntimeError("stop after raw")):
        result = command(*_launch(ws, STATIC, key, *pin), code=1)
    assert result["status"] == "FAILED"
    return _captured(ws, key)


def _inventory(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


@contextmanager
def _withheld(
    ws: IsolatedWorkspace, peer: Path, *, substitute: bytes | None = None
) -> Iterator[None]:
    """Make one task-created fixture unavailable, preserving its bytes and file identity."""
    held = ws.root / "var/tmp" / (peer.name + ".held")
    assert not held.exists()
    peer.rename(held)
    try:
        if substitute is not None:
            peer.write_bytes(substitute)
        yield
    finally:
        if substitute is not None:
            peer.rename(held.with_suffix(".substitute"))
        assert not peer.exists()
        held.rename(peer)


@pytest.mark.reproducibility
def test_mission_allocation_keeps_distinct_retry_failure_and_foreign_cells(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(
        ws,
        [
            ("original", STATIC, None),
            ("corroborated", CORROBORATED, None),
            ("retry", STATIC, "original"),
            ("invalid-retry", STATIC, "original"),
            ("foreign", STATIC, None),
            ("absent", CORROBORATED, None),
        ],
    )
    slots = plan.attempts
    first, peer, child, sibling, foreign, absent = slots
    # A substituted condition or producer revision cannot consume the declared invocation.
    command(*_launch(ws, CORROBORATED, first.invocation_id, *pin), code=2)
    stale = plan.model_dump(mode="json")
    for item in stale["attempts"]:
        item["expected"]["code_commit"] = "0" * 40
    stale_plan = ws.root / "stale.json"
    stale_plan.write_bytes(canonical_json_bytes(stale))
    old = ["--plan", str(stale_plan), "--plan-sha256", canonical_sha256(stale)]
    command(*_launch(ws, STATIC, first.invocation_id, *old), code=2)
    assert not (ws.root / "var/invocations").exists()

    original = _fail(ws, command, first.invocation_id, pin)
    retained = _inventory(original)
    marker = ws.root / "var/invocations" / first.invocation_id / "ownership.json"
    owner = marker.read_bytes()
    valid = []
    for attempt in (peer, child, sibling):
        args = _launch(ws, attempt.cell_id, attempt.invocation_id, *pin)
        valid.append(Path(command(*args)["run_dir"]))
    assert len(set(valid + [original])) == 4
    for attempt in (first, child):
        command(*_launch(ws, STATIC, attempt.invocation_id, *pin), code=1)
    # An independently valid run under the same key is still foreign to the plan.
    other = command(*_launch(ws, CORROBORATED, foreign.invocation_id))["run_dir"]
    assert command("verify", other)["valid"]
    read = ["metrics", *pin, "--fairness-modes", "--recovery-distribution"]
    initial = command(*read)
    assert initial["completion_fraction"]["numerator"] == 3
    configs = [json.loads((run / "canonical_config.json").read_bytes()) for run in valid]
    assert [canonical_sha256(c) for c in configs] == [
        attempt.expected.config_sha256 for attempt in (peer, child, sibling)
    ]
    assert len({canonical_sha256(c) for c in configs}) == 2
    assert (
        len(
            {
                canonical_sha256({k: v for k, v in c.items() if k != "baseline_definition"})
                for c in configs
            }
        )
        == 1
    )
    assert len({a.expected.events_sha256 for a in slots}) == 1
    assert len({a.expected.seed_registry_sha256 for a in slots}) == 1
    assert all(
        a.seed == 424242 and a.expected.code_commit == first.expected.code_commit for a in slots
    )
    retry_receipt = ws.root / "var/receipts" / (sibling.invocation_id + ".json")
    for missing, reason in (
        (retry_receipt, "completion_without_receipt"),
        (valid[-1] / "seed_registry.json", "completion_verification_failed"),
    ):
        with _withheld(ws, missing):
            report = command(*read)
            assert "metrics" not in command("metrics", str(valid[-1]), code=1)
        rows = report["attempts"]
        assert [r["attempt_id"] for r in rows] == [a.attempt_id for a in slots]
        assert [r["status"] for r in rows] == [
            "FAILED",
            "COMPLETED",
            "COMPLETED",
            "INVALID",
            "INVALID",
            "INCOMPLETE",
        ]
        assert rows[3]["reason"] == reason and rows[3]["exclusion_stage"] == "terminal_verification"
        assert rows[4]["retained_status"] == "COMPLETED"
        assert rows[4]["observed"]["condition"] == peer.expected.condition
        assert rows[4]["reason"] == "plan_binding_mismatch"
        assert rows[5]["invocation_id"] == absent.invocation_id
        assert all(rows[i]["metrics"] is rows[i]["metrics_sha256"] is None for i in (0, 3, 4, 5))
        assert rows[2]["retry_parent_evidence"]["status_sha256"] == retained["status.json"]
        counts: Counter[str] = Counter()
        for i in (1, 2):
            assert rows[i]["observed"] == rows[i]["expected"]
            assert rows[i]["observed_seed"] == 424242
            counts.update(rows[i]["metrics"]["counts"])
        assert report["observed_counts"] == dict(counts)
        assert report["completion_fraction"]["denominator"] == len(slots)
        assert report["completion_fraction"]["numerator"] == 2
        controlled = report["fairness_modes"]["modes"][0]
        assert (
            controlled["registered_attempts"] == len(slots) and controlled["verified_attempts"] == 2
        )
        assert report["planned_recovery_distributions"]["declared_slots"] == len(slots)
    assert command(*read) == initial
    assert _inventory(original) == retained and marker.read_bytes() == owner
    assert hashlib.sha256(Path(pin[1]).read_bytes()).hexdigest() == pin[-1]
    assert git_commit(ws.repo_root) == first.expected.code_commit


@pytest.mark.negative
@pytest.mark.parametrize("suffix", ["jsonl", "parquet"])
def test_retry_requires_the_recorded_failed_raw_peers(
    isolated_workspace: IsolatedWorkspace, command: Command, suffix: str
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(ws, [("original", STATIC, None), ("retry", STATIC, "original")])
    parent, child = plan.attempts
    original = _fail(ws, command, parent.invocation_id, pin)
    before = _inventory(original)
    launch = _launch(ws, STATIC, child.invocation_id, *pin)
    peer = original / ("raw/events." + suffix)
    with _withheld(ws, peer):
        rejected = command(*launch, code=2)
        assert "Retry parent evidence unavailable" in rejected["reason"]
        assert not (ws.root / "var/invocations" / child.invocation_id).exists()
    run = command(*launch)["run_dir"]
    assert command("verify", run)["valid"]
    read = ["metrics", *pin]
    accepted = command(*read)
    assert [r["status"] for r in accepted["attempts"]] == ["FAILED", "COMPLETED"]
    assert accepted["completion_fraction"]["denominator"] == 2
    assert accepted["completion_fraction"]["numerator"] == 1
    for substitute, reason in (
        (None, "retry_parent_unavailable"),
        (b"changed after capture", "retry_parent_binding_mismatch"),
    ):
        with _withheld(ws, peer, substitute=substitute):
            denied = command(*read)
        failed, invalid = denied["attempts"]
        assert failed["status"] == "FAILED"
        assert invalid["status"] == "INVALID" and invalid["metrics"] is None
        assert invalid["reason"] == reason and invalid["retained_status"] == "COMPLETED"
        assert denied["completion_fraction"]["denominator"] == 2
        assert denied["observed_counts"] is None
    assert command(*read) == accepted and _inventory(original) == before


@pytest.mark.negative
@pytest.mark.parametrize(
    ("field", "value", "both_peers"),
    [
        ("run_id", "other-occurrence", False),
        ("run_id", "other-occurrence", True),
        ("code_commit", "1" * 40, True),
        ("condition_id", "2" * 64, True),
        ("sequence", 1, True),
        ("created_at", "2000-01-01T00:00:00.000000+00:00", True),
    ],
)
def test_valid_physical_hashes_cannot_authorize_disagreement_or_wrong_occurrence(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    field: str,
    value: object,
    both_peers: bool,
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(ws, [("original", STATIC, None), ("retry", STATIC, "original")])
    parent, child = plan.attempts

    def perturb(raw: Path, derived: Path, *, workspace_root: Path) -> None:
        # Alter the disposable worker's records before the parent takes its first digest.
        table = pq.read_table(raw)
        rows = table.to_pylist()
        assert rows[-1][field] != value
        rows[-1][field] = value
        raw.with_suffix(".jsonl").write_bytes(
            b"".join(canonical_json_bytes(row) + b"\n" for row in rows)
        )
        if both_peers:
            pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), raw)
        raise RuntimeError("interrupted worker")

    with patch.object(harness, "summarize_raw_events", perturb):
        command(*_launch(ws, STATIC, parent.invocation_id, *pin), code=1)
    _captured(ws, parent.invocation_id)
    rejected = command(*_launch(ws, STATIC, child.invocation_id, *pin), code=2)
    assert "Retry parent evidence unavailable" in rejected["reason"]
    assert not (ws.root / "var/invocations" / child.invocation_id).exists()
    rows = command("metrics", *pin)["attempts"]
    assert [row["status"] for row in rows] == ["FAILED", "INCOMPLETE"]


@pytest.mark.negative
@pytest.mark.parametrize("suffix", ["jsonl", "parquet"])
def test_malformed_captured_pair_cannot_allocate_a_retry(
    isolated_workspace: IsolatedWorkspace, command: Command, suffix: str
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(ws, [("original", STATIC, None), ("retry", STATIC, "original")])
    parent, child = plan.attempts

    def interrupt(raw: Path, derived: Path, *, workspace_root: Path) -> None:
        raw.with_suffix("." + suffix).write_bytes(b"malformed")
        raise RuntimeError("invalid raw output")

    with patch.object(harness, "summarize_raw_events", interrupt):
        command(*_launch(ws, STATIC, parent.invocation_id, *pin), code=1)
    _captured(ws, parent.invocation_id)
    command(*_launch(ws, STATIC, child.invocation_id, *pin), code=2)
    assert not (ws.root / "var/invocations" / child.invocation_id).exists()


@pytest.mark.negative
def test_identical_bytes_substituted_after_decoding_still_change_the_file_identity(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(ws, [("original", STATIC, None), ("retry", STATIC, "original")])
    parent, child = plan.attempts
    original = _fail(ws, command, parent.invocation_id, pin)
    peer = original / "raw/events.parquet"
    identity = peer.stat().st_ino
    launch = _launch(ws, STATIC, child.invocation_id, *pin)
    with ExitStack() as held:

        def exchange(
            peers: Mapping[str, bytes], schema: pa.Schema, count: int
        ) -> tuple[dict[str, object], ...]:
            rows = decode_failed_peers(peers, schema, count)
            held.enter_context(_withheld(ws, peer, substitute=peer.read_bytes()))
            return rows

        with patch.object(attempt_evidence, "decode_failed_peers", exchange):
            denial = command(*launch, code=2)
        assert peer.stat().st_ino != identity
        assert "changed during observation" in denial["reason"]
        assert not (ws.root / "var/invocations" / child.invocation_id).exists()
    assert peer.stat().st_ino == identity
    assert command(*launch)["run_dir"]


@pytest.mark.negative
@pytest.mark.parametrize("missing", ["status.json", "canonical_config.json", "ownership.json"])
def test_retry_rechecks_earlier_ancestor_custody_after_reading_later_peers(
    isolated_workspace: IsolatedWorkspace, command: Command, missing: str
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(
        ws, [("original", STATIC, None), ("retry", STATIC, "original"), ("next", STATIC, "retry")]
    )
    first, second, third = plan.attempts
    original = _fail(ws, command, first.invocation_id, pin)
    middle = _fail(ws, command, second.invocation_id, pin)
    before = _inventory(original), _inventory(middle)
    target = (
        ws.root / "var/invocations" / first.invocation_id / missing
        if missing == "ownership.json"
        else original / missing
    )
    launch = _launch(ws, STATIC, third.invocation_id, *pin)
    seen = []
    with ExitStack() as held:

        def withdraw(
            peers: Mapping[str, bytes], schema: pa.Schema, count: int
        ) -> tuple[dict[str, object], ...]:
            rows = decode_failed_peers(peers, schema, count)
            seen.append(rows[0]["run_id"])
            if seen[-1] == middle.name:
                held.enter_context(_withheld(ws, target))
            return rows

        with patch.object(attempt_evidence, "decode_failed_peers", withdraw):
            denial = command(*launch, code=2)
        assert seen == [original.name, middle.name] and not target.exists()
        assert "Retry parent evidence unavailable" in denial["reason"]
        assert not (ws.root / "var/invocations" / third.invocation_id).exists()
    assert target.is_file()
    run = command(*launch)["run_dir"]
    assert command("verify", run)["valid"]
    report = command("metrics", *pin)
    assert [row["status"] for row in report["attempts"]] == ["FAILED", "FAILED", "COMPLETED"]
    assert all(row["metrics"] is None for row in report["attempts"][:2])
    assert report["completion_fraction"]["denominator"] == 3
    assert report["completion_fraction"]["numerator"] == 1
    assert (_inventory(original), _inventory(middle)) == before


@pytest.mark.reproducibility
def test_late_manifest_and_all_ancestors_are_checked_again_for_each_retry(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(
        ws, [("original", STATIC, None), ("retry", STATIC, "original"), ("next", STATIC, "retry")]
    )
    first, second, third = plan.attempts

    def interrupt(
        run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
    ) -> Path:
        write_manifest(run_dir, manifest, workspace_root=workspace_root)
        raise RuntimeError("late interruption")

    with patch.object(harness, "write_manifest", interrupt):
        command(*_launch(ws, STATIC, first.invocation_id, *pin), code=1)
    (original,) = ws.output_root.glob("*-" + first.invocation_id)
    before = _inventory(original)
    manifest_path = original / "manifest.json"
    damaged = json.loads(manifest_path.read_bytes())
    assert damaged["completion_status"] == "FAILED"
    damaged["artifact_hashes"]["raw/events.jsonl"] = "a" * 64
    with _withheld(ws, manifest_path, substitute=canonical_json_bytes(damaged)):
        result = command(*_launch(ws, STATIC, second.invocation_id, *pin), code=2)
        assert "conflicts with its manifest" in result["reason"]
        assert not (ws.root / "var/invocations" / second.invocation_id).exists()
    middle = _fail(ws, command, second.invocation_id, pin)
    middle_before = _inventory(middle)
    launch = _launch(ws, STATIC, third.invocation_id, *pin)
    peer = original / "raw/events.parquet"
    with _withheld(ws, peer):
        command(*launch, code=2)
        assert not (ws.root / "var/invocations" / third.invocation_id).exists()
    run = command(*launch)["run_dir"]
    assert command("verify", run)["valid"]
    read = ["metrics", *pin]
    accepted = command(*read)
    rows = accepted["attempts"]
    assert [row["status"] for row in rows] == ["FAILED", "FAILED", "COMPLETED"]
    assert rows[1]["retry_parent_evidence"]["failure_manifest_sha256"] == before["manifest.json"]
    assert rows[2]["retry_parent_evidence"]["status_sha256"] == middle_before["status.json"]
    assert accepted["completion_fraction"]["value"] == 1 / 3
    with _withheld(ws, peer):
        rejected = command(*read)
    denied = rejected["attempts"]
    assert [row["retained_status"] for row in denied] == ["FAILED", "FAILED", "COMPLETED"]
    assert [row["status"] for row in denied] == ["FAILED", "INVALID", "INVALID"]
    assert all(row["reason"] == "retry_parent_unavailable" for row in denied[1:])
    assert rejected["completion_fraction"]["denominator"] == 3
    assert rejected["observed_counts"] is None
    assert command(*read) == accepted
    assert _inventory(original) == before and _inventory(middle) == middle_before


@pytest.mark.scenario
def test_explicitly_unavailable_parent_capture_preserves_debugging_retry(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(ws, [("original", STATIC, None), ("retry", STATIC, "original")])
    parent, child = plan.attempts
    with patch.object(harness, "_run_diagnostic_worker", side_effect=RuntimeError("before raw")):
        command(*_launch(ws, STATIC, parent.invocation_id, *pin), code=1)
    (root,) = ws.output_root.glob("*-" + parent.invocation_id)
    status = (root / "status.json").read_bytes()
    assert json.loads(status)["raw_prefix"]["state"] == "unavailable"
    command(*_launch(ws, STATIC, child.invocation_id, *pin))
    report = command("metrics", *pin)
    failed, retry = report["attempts"]
    assert failed["status"] == "FAILED" and failed["metrics"] is None
    assert retry["status"] == "COMPLETED"
    assert retry["retry_parent_evidence"]["status_sha256"] == hashlib.sha256(status).hexdigest()
    assert report["completion_fraction"]["value"] == 0.5


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "decision",
        "erased",
        "policy_digest",
        "action_digest",
        "decision_id",
        "removed_decision",
        "missing_action",
        "semantic",
        "index",
        "retimed",
        "intact",
    ],
)
def test_retry_requires_consistent_writer_evidence(
    isolated_workspace: IsolatedWorkspace, command: Command, fault: str
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(ws, [("original", STATIC, None), ("retry", STATIC, "original")])
    parent, child = plan.attempts

    def conflict(raw: Path, derived: Path, *, workspace_root: Path) -> None:
        table = pq.read_table(raw)
        rows = table.to_pylist()
        decision = next(r for r in rows if r["event_type"] == "safety_decision")
        payload = json.loads(decision["payload_json"])
        if fault == "decision":
            payload["policy_version"] = "unrelated-policy"
        elif fault == "erased":
            decision["action_id"] = decision["policy_version"] = ""
        elif fault == "policy_digest":
            payload["policy_digest"] = "e" * 64
        elif fault == "action_digest":
            payload["action_digest"] = "a" * 64
        elif fault == "decision_id":
            payload["policy_decision_id"] = "foreign-decision"
        elif fault == "removed_decision":
            payload = {"policy_version": payload["policy_version"]}
        elif fault == "missing_action":
            decision["action_id"] = decision["policy_version"] = payload["policy_version"] = ""
        decision["payload_json"] = canonical_json_bytes(payload).decode()
        raw.with_suffix(".jsonl").write_bytes(
            b"".join(canonical_json_bytes(row) + b"\n" for row in rows)
        )
        pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), raw)
        raise RuntimeError("interrupted before summary")

    def stop(
        run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
    ) -> Path:
        # Even a consistent physical index cannot establish an incorrect semantic digest.
        if fault == "semantic":
            manifest = dict(manifest, raw_semantic_hash="a" * 64)
        write_manifest(run_dir, manifest, workspace_root=workspace_root)
        raise RuntimeError("interrupted after writing")

    intercept = (
        patch.object(harness, "summarize_raw_events", conflict)
        if fault
        in {
            "decision",
            "erased",
            "policy_digest",
            "action_digest",
            "decision_id",
            "removed_decision",
            "missing_action",
        }
        else patch.object(harness, "write_manifest", stop)
    )
    with intercept:
        command(*_launch(ws, STATIC, parent.invocation_id, *pin), code=1)
    root = _captured(ws, parent.invocation_id)
    if fault == "index":
        index = root / "SHA256SUMS.txt"
        index.rename(ws.root / "retained-index.txt")
        index.write_bytes(b"contradictory index\n")
    elif fault == "semantic":
        assert json.loads((root / "manifest.json").read_bytes())["raw_semantic_hash"] == "a" * 64
    elif fault == "retimed":
        path = root / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["started_at"] = (
            datetime.fromisoformat(manifest["started_at"]) - timedelta(seconds=1)
        ).isoformat()
        path.rename(ws.root / "retained-manifest.json")
        path.write_bytes(canonical_json_bytes(manifest))
        original = dict(manifest)
        original.pop("failure_type")
        original["completion_status"] = "COMPLETED"
        index = root / "SHA256SUMS.txt"
        index.rename(ws.root / "retained-index.txt")
        index.write_bytes(
            checksum_index_bytes(
                manifest["artifact_hashes"] | {"manifest.json": canonical_sha256(original)}
            )
        )
    before = _inventory(root)
    intact = fault == "intact"
    invocation = child.invocation_id
    command(*_launch(ws, STATIC, invocation, *pin), code=0 if intact else 2)
    assert (ws.root / "var/invocations" / invocation).exists() == intact
    assert (ws.root / "var/receipts" / (invocation + ".json")).exists() == intact
    report = command("metrics", *pin, "--attempt-safety")
    failed, descendant = report["attempts"]
    assert failed["status"] == "FAILED" and failed["metrics"] is None
    assert descendant["status"] == ("COMPLETED" if intact else "INCOMPLETE")
    assert (descendant["metrics"] is not None) == intact
    assert report["completion_fraction"]["numerator"] == int(intact)
    assert report["completion_fraction"]["denominator"] == 2
    assert _inventory(root) == before
