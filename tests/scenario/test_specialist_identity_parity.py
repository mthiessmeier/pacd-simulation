"""Specialist pair enrollment, source-sensitive raw regeneration and missing outcomes."""

import hashlib
import json
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import DEFAULT_METRIC_FILE, MATCHED_REVIEW_FILES
from pacd_sim.harness import run as harness
from pacd_sim.metrics.summarize import write_episode_summary
from pacd_sim.reproducibility import metric_definition
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.verify import verify_run_with_summary

from .test_approval_burden import Command
from .test_specialist_input_parity import (
    METRIC,
    REGISTRY,
    SEED,
    _document,
    _launch,
    _pin,
)


def _physical_summary(root: Path) -> dict[str, str]:
    return {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in ("episode_summary.csv", "episode_summary.parquet")
    }


@pytest.mark.reproducibility
def test_declared_metric_and_registry_identities_match_raw_regeneration_on_each_arm(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = _document(ws, 3)
    pin = _pin(ws, doc)
    identities = []
    runs = []
    for i, slot in enumerate(doc["attempts"]):
        root = Path(command(*_launch(ws, pin, slot))["run_dir"])
        runs.append(root)
        manifest = json.loads((root / "manifest.json").read_bytes())
        config = json.loads((root / "canonical_config.json").read_bytes())
        registry = json.loads((root / "seed_registry.json").read_bytes())
        definition = manifest["metric_dictionary"]
        identities.append(definition)
        assert definition["version"] == "0.1" and definition["status"] == "draft_not_frozen"
        assert definition["calculation_profile"] == "pacd-diagnostic-calculations-v1"
        assert len(definition["calculation_sha256"]) == 64
        metric = config["metric_definition"]
        assert metric["raw_event_format"] == "attributed_v1"
        assert definition["metric_input_sha256"] == canonical_sha256(metric)
        assert definition["source_sha256"] == metric["metric_dictionary"]["source_sha256"]
        assert canonical_sha256(definition) == slot["expected"]["metric_dictionary_sha256"]
        assert canonical_sha256(registry) == slot["expected"]["seed_registry_sha256"]
        assert manifest["seed_identity"] == {
            **registry["stream"],
            "registry_sha256": canonical_sha256(registry),
            "selected_seed": SEED,
        }
        verification, material = verify_run_with_summary(
            root, workspace_root=ws.root, repo_root=ws.repo_root
        )
        assert verification.valid and material is not None
        rows = [json.loads(line) for line in (root / "raw/events.jsonl").read_bytes().splitlines()]
        kinds = Counter(row["event_type"] for row in rows)
        review = Counter(row["outcome"] for row in rows if row["event_type"] == "guarded_review")
        assert material.episode.event_count == len(rows) == 31
        assert material.episode.observation_count == kinds["observation"] == 4
        assert (
            material.episode.candidate_action_count
            == kinds["candidate_action"] + review["approved"]
            == 2
        )
        assert material.episode.approved_action_count == review["approved"] == 1
        assert material.episode.verified_execution_count == review["verified"] == 1
        original = _physical_summary(root / "derived")
        assert original == {
            "episode_summary.csv": material.csv_sha256,
            "episode_summary.parquet": material.parquet_sha256,
        }
        fresh = ws.root / "var/tmp" / f"rebuilt-arm-{i}"
        rebuilt = write_episode_summary(
            material.episode, fresh, workspace_root=ws.root, expected_hashes=original
        )
        assert (
            _physical_summary(fresh) == rebuilt == original == _physical_summary(root / "derived")
        )
    assert identities[0] == identities[1]
    read = ["metrics", *pin, "--fairness-modes"]
    valid = command(*read)
    assert valid["fairness_modes"]["eligible_controlled_pairs"] == 1
    assert valid["metric_definition_aggregation"]["verified_definition_sha256"] == [
        canonical_sha256(identities[0])
    ]
    for member in valid["attempts"]:
        assert member["metric_dictionary_sha256"] == canonical_sha256(identities[0])
        assert member["seed_identity"]["allocation_stream"] == "debug_v1"
    # Source identity is independent of the still-valid raw bytes and draft version.
    with patch.object(metric_definition, "calculation_rules_sha256", return_value="d" * 64):
        for run in runs:
            rejected, withheld = verify_run_with_summary(
                run, workspace_root=ws.root, repo_root=ws.repo_root
            )
            assert not rejected.valid and withheld is None
        stale = command(*read)
    assert stale["fairness_modes"]["eligible_controlled_pairs"] == 0
    assert stale["completion_fraction"]["denominator"] == 2
    assert all(r["status"] == "INVALID" and r["metrics"] is None for r in stale["attempts"])
    assert command(*read) == valid


@pytest.mark.negative
@pytest.mark.parametrize("version", [2, 3])
def test_independent_member_cannot_substitute_its_stream_sensor_or_measurement_profile(
    isolated_workspace: IsolatedWorkspace, command: Command, version: int
) -> None:
    ws = isolated_workspace
    doc = _document(ws, version)
    pin = _pin(ws, doc)
    left, right = doc["attempts"]
    source = Path(command(*_launch(ws, pin, left))["run_dir"])
    original = json.loads((source / "canonical_config.json").read_bytes())
    original["baseline_definition"] = harness.load_yaml_config(
        ws.config_root / "defenders" / MATCHED_REVIEW_FILES[1]
    )
    assert canonical_sha256(original) == right["expected"]["config_sha256"]
    original["scenario"]["telemetry"]["delay_ticks"] = 2
    changed = _document(ws, version)
    changed["attempts"][1]["expected"]["config_sha256"] = canonical_sha256(original)
    different_sensor = _pin(ws, changed, "sensor-advantage.json")

    calibration = "diagnostic_calibration_seeds.json"
    seeds, other = (
        json.loads((ws.config_root / "seeds" / name).read_bytes())
        for name in (REGISTRY, calibration)
    )
    assert {k: v for k, v in seeds.items() if k != "stream"} == {
        k: v for k, v in other.items() if k != "stream"
    }
    assert seeds["stream"]["allocation_stream"] != other["stream"]["allocation_stream"]
    altered = _document(ws, version)
    altered["attempts"][1]["expected"]["seed_registry_sha256"] = canonical_sha256(other)
    bad_path = ws.root / "different-streams.json"
    bad_path.write_bytes(canonical_json_bytes(altered))
    command("metrics", "--plan", str(bad_path), "--plan-sha256", canonical_sha256(altered), code=2)
    for args in (
        _launch(ws, pin, right, registry=calibration),
        _launch(ws, pin, right, metric=DEFAULT_METRIC_FILE),
        _launch(ws, different_sensor, right),
    ):
        command(*args, code=2)
        assert not (ws.root / "var/invocations" / right["invocation_id"]).exists()
    assert command("verify", str(source))["valid"]
    report = command("metrics", *pin, "--fairness-modes")
    assert report["completion_fraction"]["value"] == 0.5
    assert report["attempts"][1]["status"] == "INCOMPLETE"
    assert report["fairness_modes"]["eligible_controlled_pairs"] == 0
    command(*_launch(ws, pin, right))
    assert command("metrics", *pin)["paired_coordination"]["matched_fraction"]["value"] == 1.0


@pytest.mark.scenario
@pytest.mark.parametrize("metric", [DEFAULT_METRIC_FILE, METRIC])
def test_failed_prefix_and_absent_partner_have_separate_measurement_and_safety_populations(
    isolated_workspace: IsolatedWorkspace, command: Command, metric: str
) -> None:
    ws = isolated_workspace
    doc = _document(ws, 3, metric=metric, pairs=3)
    doc["failure_audit"] = "raw_prefix_v1"
    pin = _pin(ws, doc)
    rows = doc["attempts"]
    for i in (0, 1, 3, 4):
        command(*_launch(ws, pin, rows[i], metric=metric))
    with patch.object(harness, "summarize_raw_events", side_effect=RuntimeError("after raw")):
        command(*_launch(ws, pin, rows[2], metric=metric), code=1)
    read = ["metrics", *pin, "--fairness-modes", "--attempt-safety", "--terminal-evidence"]
    result = command(*read)
    slots = result["attempts"]
    assert [r["status"] for r in slots] == [
        "COMPLETED",
        "COMPLETED",
        "FAILED",
        "COMPLETED",
        "COMPLETED",
        "INCOMPLETE",
    ]
    assert result["completion_fraction"]["numerator"] == 4
    assert result["completion_fraction"]["denominator"] == 6
    assert slots[2]["metrics"] is slots[5]["metrics"] is None
    paired = result["paired_coordination"]
    assert paired["matched_fraction"]["denominator"] == 3
    assert (
        paired["matched_fraction"]["numerator"]
        == result["fairness_modes"]["eligible_controlled_pairs"]
        == 1
    )
    assert all(
        value["denominator"] == 1 for value in paired["mean_independent_minus_coordinated"].values()
    )
    for pair in paired["pairs"][1:]:
        assert all(value is None for value in pair["independent_minus_coordinated"].values())
    prefix = slots[2]["attempt_safety"]
    assert prefix["observation"] == "reconstructed_raw_prefix"
    assert all(v is None for v in prefix["counts"].values())
    assert prefix["prefix_counts"]["policy_prohibitions"] == 0
    assert slots[5]["attempt_safety"]["observation"] == "unresolved"
    assert slots[2]["terminal_evidence"]["completion_authority"] == "bound_failure_status"
    assert slots[5]["terminal_evidence"]["completion_authority"] == "unestablished"
    if metric == METRIC:
        assert result["all_slot_metric_exclusion"] == "unverified_definition_for_noncompletion"
        assert result["attempt_safety"] is None
    else:
        safety = result["attempt_safety"]
        assert safety["registered_attempts"] == 6
        for key, endpoint in safety["endpoints"].items():
            unknown = key == "catastrophic_events"
            assert endpoint["observed_attempts"] == (0 if unknown else 4)
            assert endpoint["unresolved_attempts"] == (6 if unknown else 2)
            assert endpoint["prefix_attempts"] == (0 if unknown else 1)
            assert endpoint["observed_events"] == (None if unknown else 0)
            assert endpoint["known_event_lower_bound"] == (None if unknown else 0)
    peer = ws.output_root / slots[2]["run_id"] / "raw/events.parquet"
    held = peer.rename(ws.root / "var/tmp/withheld-prefix.parquet")
    try:
        damaged = command(*read)
    finally:
        held.rename(peer)
    assert damaged["attempts"][2]["status"] == "FAILED"
    assert damaged["attempts"][2]["attempt_safety"]["observation"] == "unresolved"
    assert damaged["completion_fraction"] == result["completion_fraction"]
    assert damaged["paired_coordination"] == paired
    if metric == DEFAULT_METRIC_FILE:
        assert damaged["attempt_safety"]["endpoints"]["policy_prohibitions"]["prefix_attempts"] == 0
    assert command(*read) == result
