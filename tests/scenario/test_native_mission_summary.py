"""Raw-only mission peers, independent time integrals and receipt-gated release."""

import csv
import json
import subprocess
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from conftest import IsolatedWorkspace

from pacd_sim.constants import MISSION_METRIC_FILE
from pacd_sim.metrics.summarize import MISSION_SUMMARY_SCHEMA, summarize_raw_events
from pacd_sim.reproducibility.canonical import canonical_json
from pacd_sim.reproducibility.manifest import semantic_summary_hash

from .test_approval_burden import Command


def _run(ws: IsolatedWorkspace, command: Command, scenario: str, condition: str) -> Path:
    return Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / f"scenarios/{scenario}.yaml"),
            "--baseline",
            str(ws.config_root / f"defenders/{condition}.yaml"),
            "--metrics",
            str(ws.config_root / "metrics" / MISSION_METRIC_FILE),
        )["run_dir"]
    )


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    ("scenario", "condition", "horizon", "down", "spells", "fraction"),
    [
        (
            "diagnostic_service_interruptions",
            "static_review",
            9,
            [2, 4],
            [[(7, None)], [(1, 3), (7, None)]],
            "1/3",
        ),
        ("diagnostic_review_override_retain", "static_review", 8, [2, 0], [[(6, None)], []], "1/8"),
        ("diagnostic_mission_recovery_rollback", "static_review", 8, [0, 0], [[(6, 6)], []], "0"),
        ("diagnostic_review_override_veto", "static_review", 8, [0, 0], [[], []], "0"),
    ],
)
def test_mission_fields_match_timed_outages(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    condition: str,
    horizon: int,
    down: list[int],
    spells: list[list[tuple[int | None, int | None]]],
    fraction: str,
) -> None:
    ws = isolated_workspace
    root = _run(ws, command, scenario, condition)
    assert command("verify", str(root))["valid"]
    metrics = command(
        "metrics", str(root), "--mission-impact", "--mission-recovery", "--function-availability"
    )["metrics"]
    observed = metrics["mission_measurements"]
    assert observed["status"] == "measured" and observed["horizon_ticks"] == horizon
    assert observed["loss_fraction_exact"] == fraction
    missions = observed["missions"]
    assert [m["mission_id"] for m in missions] == ["mission-a", "mission-b"]
    assert [m["unavailable_ticks"] for m in missions] == down
    assert [m["available_ticks"] for m in missions] == [horizon - n for n in down]
    assert [m["weighted_loss"] for m in missions] == [n / 2 for n in down]
    assert [
        [(s["onset_tick"], s["restored_tick"]) for s in m["recovery_spells"]] for m in missions
    ] == spells
    assert metrics["guarded_review"]["mission_impact"]["loss_fraction_exact"] == fraction
    totals = observed["totals"]
    durations = [b - a for group in spells for a, b in group if a is not None and b is not None]
    assert totals["completed_recovery_count"] == len(durations)
    assert totals["completed_recovery_sum_ticks"] == sum(durations)
    assert totals["mean_completed_recovery_ticks"] == (
        sum(durations) / len(durations) if durations else None
    )
    assert totals["available_function_ticks"] == 2 * horizon - sum(down)
    assert totals["possible_function_ticks"] == 2 * horizon
    assert totals["weighted_loss"] == sum(down) / 2
    assert totals["possible_weighted_ticks"] == horizon
    derived = root / "derived"
    table = pq.read_table(derived / "episode_summary.parquet")
    assert table.schema.equals(MISSION_SUMMARY_SCHEMA, check_metadata=True)
    (row,) = table.to_pylist()
    csv_file = derived / "episode_summary.csv"
    with csv_file.open(newline="", encoding="utf8") as handle:
        (csv_row,) = csv.DictReader(handle)
    assert (
        csv_row["mission_measurements_json"]
        == canonical_json(observed)
        == row["mission_measurements_json"]
    )
    assert semantic_summary_hash(csv_file) == row["summary_semantic_hash"]
    target = ws.root / "var/tmp/mission-rebuilt"
    summarize_raw_events(root / "raw/events.parquet", target, workspace_root=ws.root)
    for name in ("episode_summary.csv", "episode_summary.parquet"):
        assert (derived / name).read_bytes() == (target / name).read_bytes()


def test_initial_outage_restores_with_unknown_onset(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    path = ws.config_root / "scenarios/diagnostic_credential_lifecycle.yaml"
    source = yaml.safe_load(path.read_bytes())
    source["credentials"][0]["active"] = False
    source["credential_schedule"] = source["credential_schedule"][1:]
    path.write_text(canonical_json(source), encoding="utf8")
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=PACD Test",
            "-c",
            "user.email=pacd-test@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "Pin an initially unavailable synthetic service",
            "--",
            str(path.relative_to(ws.repo_root)),
        ],
        cwd=ws.repo_root,
        check=True,
    )
    root = _run(ws, command, path.stem, "static_review")
    observed = command("metrics", str(root))["metrics"]["mission_measurements"]
    second = observed["missions"][1]
    assert second["unavailable_ticks"] == 6 and second["available_ticks"] == 3
    assert second["recovery_spells"] == [
        {"onset_tick": None, "restored_tick": 4, "observed_ticks": 4, "recovery_ticks": None},
        {"onset_tick": 7, "restored_tick": None, "observed_ticks": 2, "recovery_ticks": None},
    ]
    assert observed["totals"]["completed_recovery_count"] == 0
    assert observed["totals"]["mean_completed_recovery_ticks"] is None


def test_unmodeled_is_distinct_from_measured_zero(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    root = _run(isolated_workspace, command, "diagnostic_identity_smoke", "diagnostic_baseline")
    observed = command("metrics", str(root))["metrics"]["mission_measurements"]
    assert observed["status"] == "not_modeled"
    assert observed["missions"] is None and observed["loss_fraction_exact"] is None


def test_physical_mission_peers_reject_changed_source_events(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    root = _run(ws, command, "diagnostic_service_interruptions", "static_review")
    table = pq.read_table(root / "raw/events.parquet")
    rows = table.to_pylist()
    first = next(i for i, row in enumerate(rows) if row["event_type"] == "external_service_change")
    changed = rows[first]
    declaration = json.loads(rows[-1]["payload_json"])
    declaration["evaluator_config"]["scenario"]["missions"][0]["criticality"] = 0.9
    for label, alteration in [
        (
            "missing",
            [r | {"sequence": i} for i, r in enumerate(rows[:first] + rows[first + 1 :], 1)],
        ),
        ("wrong-time", rows[:first] + [changed | {"tick": 0}] + rows[first + 1 :]),
        (
            "wrong-source",
            rows[:first] + [changed | {"source_module": "harness.run"}] + rows[first + 1 :],
        ),
        ("weight", rows[:-1] + [rows[-1] | {"payload_json": canonical_json(declaration)}]),
    ]:
        raw, destination = ws.root / (label + ".parquet"), ws.root / label
        pq.write_table(pa.Table.from_pylist(alteration, schema=table.schema), raw)
        with pytest.raises(ValueError):
            summarize_raw_events(raw, destination, workspace_root=ws.root)
        assert not destination.exists()
