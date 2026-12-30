"""One opaque episode occurrence across raw, summary and registered terminal evidence."""

import csv
import hashlib
import json
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.audit.writer import ACCOUNTING_EVENT_SCHEMA, OCCURRENCE_EVENT_SCHEMA
from pacd_sim.constants import ACCOUNTING_METRIC_FILE, OCCURRENCE_METRIC_FILE
from pacd_sim.harness import run as harness
from pacd_sim.metrics.summarize import summary_from_raw_table
from pacd_sim.metrics.terminal import raw_chain_boundary
from pacd_sim.reproducibility import completion
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import semantic_events_hash

from .test_approval_burden import Command
from .test_failed_prefix import _interrupt, _prefix_plan
from .test_mission_allocation import _captured, _inventory, _withheld
from .test_raw_custody import _regenerate, _run


def _episode(run: Path) -> str:
    # Derive the pre-existing one-episode occurrence independently of the writer.
    wire = {"episode_index": 0, "format": "pacd-run-episode-v1", "run_id": run.name}
    return hashlib.sha256(
        json.dumps(wire, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _raw(run: Path) -> list[dict[str, Any]]:
    table = pq.read_table(run / "raw/events.parquet")
    assert table.schema.equals(OCCURRENCE_EVENT_SCHEMA, check_metadata=True)
    assert not table.schema.field("episode_id").nullable
    rows: list[dict[str, Any]] = table.to_pylist()
    assert rows and all(
        row["run_id"] == run.name and row["episode_id"] == _episode(run) for row in rows
    )
    lines = (run / "raw/events.jsonl").read_bytes().splitlines()
    assert lines == [canonical_json_bytes(row) for row in rows]
    return rows


def _rewrite(run: Path, rows: list[dict[str, Any]]) -> None:
    pq.write_table(
        pa.Table.from_pylist(rows, schema=OCCURRENCE_EVENT_SCHEMA),
        run / "raw/events.parquet",
        compression="NONE",
        use_dictionary=False,
        write_statistics=False,
    )
    (run / "raw/events.jsonl").write_bytes(b"".join(canonical_json_bytes(r) + b"\n" for r in rows))


@pytest.mark.reproducibility
def test_equal_inputs_replay_but_each_raw_and_summary_occurrence_is_distinct(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    identities = []
    semantics = []
    for _ in range(2):
        run = _run(ws, command, OCCURRENCE_METRIC_FILE)
        before = _inventory(run)
        raw = _raw(run)
        verified = command("verify", str(run))
        assert verified["valid"] and verified["execution_identity_assured"]
        metrics = command("metrics", str(run), "--terminal-evidence")
        terminal = metrics["terminal_evidence"]
        assert terminal["raw_chain"]["episode_id"] == _episode(run)
        assert terminal["raw_chain"]["last_row_sha256"] == canonical_sha256(raw[-1])
        assert terminal["run_id"] == run.name and terminal["completed_measurements_eligible"]
        (summary,) = pq.read_table(run / "derived/episode_summary.parquet").to_pylist()
        with (run / "derived/episode_summary.csv").open(encoding="utf-8", newline="") as stream:
            (csv_summary,) = csv.DictReader(stream)
        for peer in (summary, csv_summary):
            assert peer["episode_id"] == _episode(run) and peer["run_id"] == run.name
        for peer_path in ("raw/events.parquet", "raw/events.jsonl"):
            assert semantic_events_hash(run / peer_path) == verified["raw_semantic_hash"]
        assert semantic_events_hash(reversed(raw)) == summary["raw_semantic_hash"]
        assert raw == _raw(run)  # Hash normalization must not change the supplied rows.
        assert verified["summary_semantic_hash"] == summary["summary_semantic_hash"]
        identities.append((_episode(run), terminal["evidence_sha256"]))
        semantics.append(
            (
                summary["config_hash"],
                summary["seed"],
                summary["raw_semantic_hash"],
                summary["summary_semantic_hash"],
            )
        )
        _regenerate(ws, run)
        assert before == _inventory(run)
    assert identities[0][0] != identities[1][0] and identities[0][1] != identities[1][1]
    assert semantics[0] == semantics[1]


@pytest.mark.negative
def test_other_occurrences_and_missing_duplicate_or_reassigned_ids_cannot_release(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    run, other = (_run(ws, command, OCCURRENCE_METRIC_FILE) for _ in range(2))
    first, second = _raw(run), _raw(other)
    assert semantic_events_hash(first) == semantic_events_hash(second)
    assert first[0]["episode_id"] != second[0]["episode_id"]
    for edit in (
        "blank",
        "unknown",
        "missing",
        "other",
        "splice",
        "duplicate",
        "mixed-format",
        "empty-run",
    ):
        altered = [dict(row) for row in first]
        if edit == "blank":
            altered[1]["episode_id"] = ""
        elif edit == "unknown":
            altered[1]["episode_id"] = "0" * 64
        elif edit == "missing":
            del altered[1]["episode_id"]
        elif edit == "other":
            for row in altered:
                row["episode_id"] = _episode(other)
        elif edit == "splice":
            altered[1] = second[1]
        elif edit == "mixed-format":
            altered[1]["raw_event_format"] = "episode_accounting_v1"
        elif edit == "empty-run":
            altered[0]["run_id"] = ""
        else:
            altered[1] = altered[0]
        with pytest.raises(ValueError):
            semantic_events_hash(altered)
        with pytest.raises(ValueError):
            summary_from_raw_table(pa.Table.from_pylist(altered, schema=OCCURRENCE_EVENT_SCHEMA))

    original = pq.read_table(run / "raw/events.parquet")
    for table in (
        original.drop(["episode_id"]),
        original.append_column("another_id", original["episode_id"]),
    ):
        with pytest.raises(ValueError):
            summary_from_raw_table(table)
    duplicate = ws.root / "duplicate.jsonl"
    line = canonical_json_bytes(first[0])
    duplicate.write_bytes(b'{"episode_id":"discarded",' + line[1:] + b"\n")
    with pytest.raises(ValueError, match="Duplicate"):
        semantic_events_hash(duplicate)

    # Mutate both physical peers and their ordinary hash closure, keeping the run ID.
    _rewrite(run, [dict(row, episode_id=_episode(other)) for row in first])
    _refresh_integrity_closure(run, ("raw/events.jsonl", "raw/events.parquet"))
    report = command("verify", str(run), code=1)
    assert not report["valid"] and not report["semantic_content_valid"]
    assert any("episode" in err.lower() for err in report["errors"])
    assert "metrics" not in command("metrics", str(run), "--terminal-evidence", code=1)
    assert command("verify", str(other))["valid"]


@pytest.mark.negative
@pytest.mark.parametrize(
    "change",
    [
        "created_at",
        "configuration_hash",
        "source_module",
        "code_commit",
        "scenario_id",
        "start",
        "component",
        "artifact",
    ],
)
def test_paired_completion_requires_attributable_occurrence_rows(
    isolated_workspace: IsolatedWorkspace, command: Command, change: str
) -> None:
    ws = isolated_workspace
    run = _run(ws, command, OCCURRENCE_METRIC_FILE)
    rows = _raw(run)
    read = ["metrics", str(run), "--completion-audit"]
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    with _withheld(ws, run / "derived/episode_summary.csv"):
        refused = command(*read, code=1)
        assert "metrics" not in refused
        chain = refused["completion_audit"]["raw_event_chain"]
        assert chain["basis"] == "paired_files_only"
        assert chain["status"] == "EVENT_CHAIN_COMPLETED"
        assert chain["progress"]["episode_id"] == _episode(run)

    # Refresh the physical and semantic witnesses together. The invalid
    # receipt alone cannot explain a refusal to attribute the raw marker.
    if change == "start":
        manifest["started_at"] = "2000-01-01T00:00:00+00:00"
    elif change == "component":
        manifest["configuration_hashes"]["safety_policy"] = "b" * 64
    elif change == "artifact":
        manifest["artifact_hashes"]["canonical_config.json"] = "b" * 64
    else:
        row = rows[1]
        if change == "created_at":
            row[change] = "2000-01-01T00:00:00.000000+00:00"
            assert semantic_events_hash(rows) == manifest["raw_semantic_hash"]
        elif change == "source_module":
            assert row["event_type"] != "simulated_execution"
            row[change] = "execution.broker"
        elif change == "code_commit":
            row[change] = "a" * 40
        else:
            row[change] = "b" * 64
        _rewrite(run, rows)
        manifest["raw_semantic_hash"] = semantic_events_hash(rows)
    manifest_path.write_bytes(canonical_json_bytes(manifest))
    _refresh_integrity_closure(run, ("raw/events.jsonl", "raw/events.parquet"))
    before = _inventory(run)
    assert _raw(run) == rows
    result = command(*read, code=1)
    assert result["status"] == "INVALID" and "metrics" not in result
    audit = result["completion_audit"]
    assert not audit["verified_attempt"]["completed_measurements_eligible"]
    assert audit["verified_attempt"]["receipt_status"] == "PRESENT_UNVERIFIED"
    assert audit["raw_event_chain"] == {
        "basis": "unestablished",
        "status": "UNESTABLISHED",
        "progress": None,
    }
    assert _inventory(run) == before


@pytest.mark.negative
def test_unverified_chain_needs_its_configuration_through_observation(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    run = _run(ws, command, OCCURRENCE_METRIC_FILE)
    config = run / "canonical_config.json"
    read = ["metrics", str(run), "--completion-audit"]
    before = _inventory(run)
    with _withheld(ws, run / "derived/episode_summary.csv"):
        available = command(*read, code=1)
        assert available["completion_audit"]["raw_event_chain"]["basis"] == "paired_files_only"
        with ExitStack() as held:

            def lose_config(rows: tuple[dict[str, object], ...]) -> dict[str, object]:
                result = raw_chain_boundary(rows)
                held.enter_context(_withheld(ws, config))
                return result

            with patch.object(completion, "raw_chain_boundary", lose_config):
                rejected = command(*read, code=1)
            assert not config.exists() and "metrics" not in rejected
            assert rejected["completion_audit"]["raw_event_chain"]["status"] == "UNESTABLISHED"
        assert command(*read, code=1) == available
    assert _inventory(run) == before


@pytest.mark.negative
@pytest.mark.parametrize("change", ["every_episode", "last_episode", "action_policy", "no_action"])
def test_foreign_identity_before_parent_capture_cannot_admit_a_retry(
    isolated_workspace: IsolatedWorkspace, command: Command, change: str
) -> None:
    ws = isolated_workspace
    plan, pin = _prefix_plan(ws, OCCURRENCE_METRIC_FILE)
    original, retry = plan.attempts
    args = [
        "diagnostic",
        *pin,
        "--metrics",
        str(ws.config_root / "metrics" / OCCURRENCE_METRIC_FILE),
        "--invocation-id",
    ]

    def wrong_episode(raw: Path, derived: Path, *, workspace_root: Path) -> None:
        directory = raw.parents[1]
        rows = pq.read_table(raw).to_pylist()
        assert len(rows) > 1
        foreign = _episode(directory.with_name("another-episode"))
        if change in {"action_policy", "no_action"}:
            action = change == "action_policy"
            selected = next(r for r in rows if bool(r["action_id"]) == action)
            selected["policy_version"] = "substituted-policy"
        else:
            for row in rows if change == "every_episode" else rows[-1:]:
                assert row["episode_id"] != foreign
                row["episode_id"] = foreign
        _rewrite(directory, rows)
        raise RuntimeError("interrupted after peer substitution")

    with patch.object(harness, "summarize_raw_events", wrong_episode):
        command(*args, original.invocation_id, code=1)
    parent = _captured(ws, original.invocation_id)
    before = _inventory(parent)
    refused = command(*args, retry.invocation_id, code=2)
    assert "Retry parent evidence unavailable" in refused["reason"]
    assert not (ws.root / "var/invocations" / retry.invocation_id).exists()
    report = command("metrics", *pin, "--terminal-evidence")
    assert report["completion_fraction"]["denominator"] == 2
    assert [row["status"] for row in report["attempts"]] == ["FAILED", "INCOMPLETE"]
    assert all(row["metrics"] is None for row in report["attempts"])
    assert before == _inventory(parent)


@pytest.mark.reproducibility
def test_failed_capture_and_retry_keep_distinct_episode_keys_and_both_rows(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pins, failed = _interrupt(ws, command, OCCURRENCE_METRIC_FILE)
    read = ["metrics", *pins, "--terminal-evidence", "--attempt-safety"]
    parent, absent = command(*read)["attempts"]
    assert absent["terminal_evidence"]["raw_chain"] is None
    prefix = parent["terminal_evidence"]["raw_chain"]
    assert prefix["episode_id"] == _episode(failed)
    assert not prefix["terminal_marker_observed"] and prefix["last_sequence"] == len(_raw(failed))
    assert parent["attempt_safety"]["prefix_counts"]["policy_prohibitions"] == 1
    assert parent["metrics"] is None and not (failed / "derived/episode_summary.csv").exists()
    assert not (ws.root / "var/receipts" / (plan.attempts[0].invocation_id + ".json")).exists()
    attempt = plan.attempts[1]
    retry = Path(
        command(
            "diagnostic",
            *pins,
            "--metrics",
            str(ws.config_root / "metrics" / OCCURRENCE_METRIC_FILE),
            "--invocation-id",
            attempt.invocation_id,
        )["run_dir"]
    )
    assert _episode(failed) != _episode(retry)
    _raw(retry)
    report = command(*read)
    assert report["completion_fraction"]["denominator"] == 2
    a, b = report["attempts"]
    assert a["terminal_evidence"] == parent["terminal_evidence"]
    assert [a["status"], b["status"]] == ["FAILED", "COMPLETED"]
    assert b["terminal_evidence"]["raw_chain"]["episode_id"] == _episode(retry)
    assert (
        b["terminal_evidence"]
        == command("metrics", str(retry), "--terminal-evidence")["terminal_evidence"]
    )
    with _withheld(ws, failed / "raw/events.parquet"):
        lost = command(*read)
        assert lost["completion_fraction"]["denominator"] == 2
        assert all(row["terminal_evidence"]["raw_chain"] is None for row in lost["attempts"])
    assert command(*read) == report

    rows = _raw(failed)
    _rewrite(failed, [dict(row, episode_id=_episode(retry)) for row in rows])
    status_path = failed / "status.json"
    status = json.loads(status_path.read_bytes())
    for fmt in ("jsonl", "parquet"):
        status["raw_prefix"][fmt + "_sha256"] = hashlib.sha256(
            (failed / f"raw/events.{fmt}").read_bytes()
        ).hexdigest()
    status_path.write_bytes(canonical_json_bytes(status))
    corrupt = command(*read)
    assert corrupt["completion_fraction"]["denominator"] == 2
    assert all(row["terminal_evidence"]["raw_chain"] is None for row in corrupt["attempts"])
    assert all(row["metrics"] is None for row in corrupt["attempts"])


@pytest.mark.reproducibility
def test_prior_accounting_raw_and_terminal_layouts_stay_unchanged(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    run = _run(ws, command, ACCOUNTING_METRIC_FILE)
    table = pq.read_table(run / "raw/events.parquet")
    assert table.schema.equals(ACCOUNTING_EVENT_SCHEMA, check_metadata=True)
    assert "episode_id" not in table.schema.names
    view = command("metrics", str(run), "--terminal-evidence")["terminal_evidence"]
    assert set(view["raw_chain"]) == {
        "last_sequence",
        "last_row_sha256",
        "examined_rows",
        "terminal_marker_observed",
    }
    _regenerate(ws, run)


@pytest.mark.negative
@pytest.mark.parametrize("side", ["raw", "derived"])
def test_parent_refuses_reassigned_episodes_before_issuing_receipt(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    side: str,
) -> None:
    ws = isolated_workspace
    donor = _run(ws, command, OCCURRENCE_METRIC_FILE)
    worker = harness._run_diagnostic_worker
    invocation = "c" * 32

    def faulty(*args: Any, **kwargs: Any) -> harness.RunResult:
        answer = worker(*args, **kwargs)
        run = answer.run_dir
        # The parent still holds a staging path. Check the worker's final identity.
        key = _episode(Path(answer.run_id))
        assert key != _episode(donor)
        if side == "raw":
            rows = pq.read_table(run / "raw/events.parquet").to_pylist()
            assert rows and all(row["episode_id"] == key for row in rows)
            _rewrite(run, [dict(row, episode_id=_episode(donor)) for row in rows])
            _refresh_integrity_closure(run, ("raw/events.jsonl", "raw/events.parquet"))
        else:
            names = ("derived/episode_summary.csv", "derived/episode_summary.parquet")
            for name in names:
                (run / name).write_bytes((donor / name).read_bytes())
            _refresh_integrity_closure(run, names)
        return answer

    monkeypatch.setattr(harness, "_run_diagnostic_worker", faulty)
    result = command(
        "diagnostic",
        "--metrics",
        str(ws.config_root / "metrics" / OCCURRENCE_METRIC_FILE),
        "--seed",
        "424242",
        "--invocation-id",
        invocation,
        code=1,
    )
    assert "ParentSemanticVerificationFailed" in result["reason"]
    (run,) = ws.output_root.glob("*-" + invocation)
    assert json.loads((run / "status.json").read_bytes())["completion_status"] == "FAILED"
    assert not (ws.root / "var/receipts" / (invocation + ".json")).exists()
    assert "metrics" not in command("metrics", str(run), code=1)
    assert command("verify", str(donor))["valid"]
