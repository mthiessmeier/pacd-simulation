"""Challenge mission consequences and custody through the public diagnostic readers."""

import csv
import json
from fractions import Fraction
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import (
    MISSION_METRIC_FILE,
    MODEL_ERROR_METRIC_FILE,
    SERVICE_INTERRUPTION_FILE,
)
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command

FLAG = "--mission-discrepancies"
STATIC = "static_review"
CORROBORATED = "pacd_corroborated_review"


def _launch(
    ws: IsolatedWorkspace, condition: str, metric: str = MODEL_ERROR_METRIC_FILE
) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / SERVICE_INTERRUPTION_FILE),
        "--baseline",
        str(ws.config_root / "defenders" / (condition + ".yaml")),
        "--metrics",
        str(ws.config_root / "metrics" / metric),
        "--seed",
        "424242",
    ]


def _enroll(ws: IsolatedWorkspace, conditions: list[str]) -> tuple[list[str], list[str], list[str]]:
    scenario = ws.config_root / "scenarios" / SERVICE_INTERRUPTION_FILE
    commit = git_commit(ws.repo_root)
    expected = {}
    for condition in sorted(set(conditions)):
        filename = condition + ".yaml"
        hashes = harness.validate_diagnostic_configuration_files(
            ws.repo_root,
            scenario_file=scenario.name,
            defender_file=filename,
            metric_file=MODEL_ERROR_METRIC_FILE,
        )
        expected[condition] = {
            "scenario": scenario.stem,
            "condition": harness.load_yaml_config(ws.config_root / "defenders" / filename)["name"],
            "code_commit": commit,
            "config_sha256": hashes["config_hash"],
            "seed_registry_sha256": hashes["seed_registry_hash"],
            "events_sha256": canonical_sha256(harness.load_yaml_config(scenario)["events"]),
        }
    ids = [f"{i:032x}" for i in range(1, len(conditions) + 1)]
    slots = [
        {"attempt_id": f"mission-{i}", "invocation_id": value, "seed": 424242}
        for i, value in enumerate(ids, 1)
    ]
    plan = {
        "format": "pacd-development-comparison-plan-v3",
        "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
        "attempts": [
            dict(slot, cell_id=name, comparison_mode="controlled", expected=expected[name])
            for slot, name in zip(slots, conditions, strict=True)
        ],
    }
    register = {"format": "pacd-attempt-register-v1", "attempts": slots}

    def pin(name: str, doc: dict[str, Any]) -> list[str]:
        path = ws.root / (name + ".json")
        path.write_bytes(canonical_json_bytes(doc))
        return ["--" + name, str(path), f"--{name}-sha256", canonical_sha256(doc)]

    return pin("plan", plan), pin("register", register), ids


def _check_reference(run: Path, metrics: dict[str, Any], static: bool) -> None:
    # Service B is down on [1, 3) and [7, 9). Only the static review isolates A at 7.
    a, b = "mission-a", "mission-b"
    both = [a, b]
    expected = [(0, both), (1, [a]), (3, both)]
    expected += [(7, [b]), (7, [])] if static else [(7, [a])]
    source = metrics["mission_model_sensitivity"]
    observations = source["reference_observations"]
    assert [(p["tick"], p["operational_missions"]) for p in observations] == expected
    raw = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
    transitions = [
        json.loads(row["payload_json"])
        for row in raw
        if row["event_type"] == "external_service_change" or row["outcome"] == "mission_effect"
    ]
    assert [p["state_sha256"] for p in observations[1:]] == [
        event.get("state_after_digest", event.get("state_after_sha256")) for event in transitions
    ]
    native = metrics["mission_measurements"]
    with (run / "derived/episode_summary.csv").open(encoding="utf-8", newline="") as handle:
        (csv_row,) = csv.DictReader(handle)
    (row,) = pq.read_table(run / "derived/episode_summary.parquet").to_pylist()
    assert row["mission_measurements_json"] == csv_row["mission_measurements_json"]
    assert json.loads(row["mission_measurements_json"]) == native
    first, second = native["missions"]
    assert [first["available_ticks"], second["available_ticks"]] == [7 if static else 9, 5]
    assert [first["unavailable_ticks"], second["unavailable_ticks"]] == [2 if static else 0, 4]
    censored = {"onset_tick": 7, "restored_tick": None, "observed_ticks": 2, "recovery_ticks": None}
    assert first["recovery_spells"] == ([censored] if static else [])
    assert second["recovery_spells"] == [
        {"onset_tick": 1, "restored_tick": 3, "observed_ticks": 2, "recovery_ticks": 2},
        censored,
    ]
    assert native["totals"]["completed_recovery_count"] == 1
    assert native["totals"]["mean_completed_recovery_ticks"] == 2
    assert native["totals"]["weighted_loss"] == (3 if static else 2)
    assert native["loss_fraction_exact"] == ("1/3" if static else "2/9")
    census = metrics["recovery_distribution"]["census"]
    assert census["censored_counts"] == {"left": 0, "right": 2 if static else 1, "both": 0}
    assert census["maximum_all_spells_exact_ticks"] is None


def _check_variants(metrics: dict[str, Any], static: bool) -> None:
    source = metrics["mission_model_sensitivity"]
    report = metrics["mission_discrepancies"]
    assert report["format"] == "pacd-mission-discrepancies-v1"
    assert report["source_sha256"] == canonical_sha256(source)
    assert report["study_sha256"] == source["study_sha256"]
    assert report["truth_scenario_sha256"] == source["truth_scenario_sha256"]
    assert report["direction"] == "variant_minus_reference"
    assert report["horizon_ticks"] == 9 and report["reference_possible_weighted_ticks_exact"] == "9"
    assert report["reference_loss_fraction_exact"] == ("1/3" if static else "2/9")
    # Weights are (1/2, 1/2), (3/4, 1/4), (1/4, 3/4), (1/4, 3/4).
    # Omitting dependency A removes its exposure in the first and last alternatives.
    expected = [
        ("omit-session-support", "-1", "0", "none"),
        ("emphasize-a", "1/2", "-1", "partial"),
        ("emphasize-b", "-1/2", "1", "partial"),
        ("omit-support-emphasize-b", "-1", "1", "complete"),
    ]
    for item, case, (name, a, b, offset) in zip(
        report["variants"], source["variants"], expected, strict=True
    ):
        assert item["name"] == name
        assert item["definition_sha256"] == canonical_sha256(case["definition"])
        assert item["variant_possible_weighted_ticks_exact"] == "9"
        if not static:
            a, offset = "0", "none"
        tick_change = -2 if static and name.startswith("omit") else 0
        assert item["per_mission"] == [
            {
                "mission_id": "mission-" + label,
                "unavailable_ticks_error": ticks,
                "weighted_loss_error_exact": loss,
                "loss_fraction_contribution_error_exact": str(Fraction(loss) / 9),
            }
            for label, ticks, loss in (("a", tick_change, a), ("b", 0, b))
        ]
        total = Fraction(a) + Fraction(b)
        assert item["weighted_loss_error_exact"] == str(total)
        assert item["loss_fraction_error_exact"] == str(total / 9)
        assert item["variant_loss_fraction_exact"] == str(((3 if static else 2) + total) / 9)
        assert item["weighted_loss_cancellation"] == item["loss_fraction_cancellation"] == offset


@pytest.mark.reproducibility
def test_signed_errors_join_run_plan_register_and_native_peers(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    conditions = [STATIC, CORROBORATED]
    plan, register, ids = _enroll(ws, conditions)
    observed = []
    for condition, key in zip(conditions, ids, strict=True):
        run = command(*_launch(ws, condition), *plan, "--invocation-id", key)["run_dir"]
        assert command("verify", run)["valid"]
        args = ["metrics", run, "--recovery-distribution"]
        plain = command(*args)
        enriched = command(*args, FLAG)
        metrics = enriched["metrics"]
        assert enriched["metrics_sha256"] == canonical_sha256(metrics)
        assert {k: v for k, v in metrics.items() if k != "mission_discrepancies"} == plain[
            "metrics"
        ]
        assert canonical_json_bytes(command(*args)) == canonical_json_bytes(plain)
        _check_reference(Path(run), metrics, condition == STATIC)
        _check_variants(metrics, condition == STATIC)
        observed.append(metrics)
    for pin in (plan, register):
        args = ["metrics", *pin, "--recovery-distribution"]
        legacy = command(*args)
        assert all("mission_discrepancies" not in r["metrics"] for r in legacy["attempts"])
        report = command(*args, FLAG)
        assert report["status_counts"] == legacy["status_counts"]
        assert report["observed_counts"] == legacy["observed_counts"]
        assert [r["metrics"] for r in report["attempts"]] == observed
        assert [r["metrics_sha256"] for r in report["attempts"]] == [
            canonical_sha256(m) for m in observed
        ]
        assert report["report_sha256"] == canonical_sha256(
            {k: v for k, v in report.items() if k != "report_sha256"}
        )
        assert canonical_json_bytes(command(*args)) == canonical_json_bytes(legacy)
    ordinary = command(*_launch(ws, STATIC, MISSION_METRIC_FILE))["run_dir"]
    unsupported = command("metrics", ordinary, FLAG)
    assert unsupported == command("metrics", ordinary)
    assert "mission_discrepancies" not in unsupported["metrics"]


@pytest.mark.negative
def test_failed_foreign_corrupt_and_missing_slots_do_not_supply_plan_errors(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    plan, register, ids = _enroll(ws, [STATIC] * 4)
    for pin in (plan, register):
        for bad in (pin[:2], [*pin[:-1], "0" * 64]):
            rejected = command("metrics", *bad, FLAG, code=2)
            assert rejected["status"] == "INVALID" and "attempts" not in rejected

    def interrupt(*args: object, **kwargs: object) -> None:
        raise RuntimeError("controlled stop after writing both raw peers")

    with monkeypatch.context() as broken:
        broken.setattr(harness, "summarize_raw_events", interrupt)
        failed = command(*_launch(ws, STATIC), *plan, "--invocation-id", ids[0], code=1)
    assert failed["status"] == "FAILED"
    (partial,) = ws.output_root.glob("*-" + ids[0])
    assert (partial / "raw/events.parquet").is_file()
    assert "metrics" not in command("metrics", str(partial), FLAG, code=1)

    # Valid evidence for an unplanned condition is visible by occurrence only.
    foreign = command(*_launch(ws, CORROBORATED), "--invocation-id", ids[1])["run_dir"]
    solo = command("metrics", foreign, FLAG)
    assert solo["metrics"]["mission_discrepancies"]["reference_loss_fraction_exact"] == "2/9"
    run = command(*_launch(ws, STATIC), *plan, "--invocation-id", ids[2])["run_dir"]
    assert command("verify", run)["valid"]
    # Corrupt only this disposable fixture's derived peer, leaving the actual receipt in place.
    (Path(run) / "derived/episode_summary.csv").write_bytes(b"invalid mission measurements")
    assert "metrics" not in command("metrics", run, FLAG, code=1)

    report = command("metrics", *plan, FLAG)
    rows = report["attempts"]
    assert [row["status"] for row in rows] == ["FAILED", "INVALID", "INVALID", "INCOMPLETE"]
    assert (
        rows[1]["retained_status"] == "COMPLETED" and rows[1]["reason"] == "plan_binding_mismatch"
    )
    assert [row["exclusion_stage"] for row in rows] == [
        "retained_terminal_failure",
        "binding",
        "terminal_verification",
        "allocation",
    ]
    assert report["completion_fraction"]["denominator"] == 4 and report["observed_counts"] is None
    assert all(row["metrics"] is row["metrics_sha256"] is None for row in rows)
    registered = command("metrics", *register, FLAG)
    assert registered["completion_fraction"]["denominator"] == 4
    attempts = registered["attempts"]
    assert attempts[1]["metrics"] == solo["metrics"]
    assert all(attempts[i]["metrics"] is None for i in (0, 2, 3))


@pytest.mark.negative
def test_malformed_alternatives_refuse_before_ownership(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    metric = ws.config_root / "metrics" / MODEL_ERROR_METRIC_FILE
    template = harness.load_yaml_config(metric)
    for change, reason in [
        ({"omitted_dependencies": ["unknown-edge"]}, "unknown dependency"),
        ({"changed_weights": [{"mission_id": "mission-a", "weight": 0.5}]}, "changed weight"),
    ]:
        data = json.loads(canonical_json_bytes(template))
        data["mission_model_study"]["variants"][0].update(change)
        metric.write_bytes(canonical_json_bytes(data))
        refused = command(*_launch(ws, STATIC), code=2)
        assert refused["status"] == "INVALID" and reason in refused["reason"]
        assert not list(ws.output_root.iterdir())
        assert not (ws.root / "var/invocations").exists()
