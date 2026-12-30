"""Controlled parity must survive silent changes to the zero-noise generator."""

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256, create_rng
from pacd_sim.reproducibility.receipts import receipt_path_for
from pacd_sim.telemetry import generator

from .test_approval_burden import Command
from .test_paired_coordination import launch, paired_plan


@pytest.mark.negative
@pytest.mark.parametrize("fault", ["wrong_namespace", "wrong_seed", "consumed"])
def test_silent_generator_change_stops_before_the_first_specialist_call(
    isolated_workspace: IsolatedWorkspace, command: Command, fault: str
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws)
    doc["format"] = "pacd-development-comparison-plan-v3"
    doc["failure_audit"] = "raw_prefix_v1"
    doc["attempts"] = doc["attempts"][:2]
    first, second = doc["attempts"]
    path = ws.root / "streams.json"
    path.write_bytes(canonical_json_bytes(doc))
    pin = canonical_sha256(doc)
    ok = launch(ws, command, path, pin, first)
    visited: list[str] = []

    def changed(seed: int, namespace: str) -> np.random.Generator:
        visited.append(namespace)
        if fault == "wrong_seed":
            return create_rng(seed + 1, namespace)
        if fault == "wrong_namespace":
            return create_rng(seed, namespace + "/alternate")
        rng = create_rng(seed, namespace)
        rng.random()
        return rng

    with (
        patch.object(generator, "create_rng", changed),
        patch("pacd_sim.harness.matched_review.MatchedReviewTeam.propose") as role,
    ):
        rejected = launch(ws, command, path, pin, second, code=1)
    assert rejected["status"] == "FAILED"
    assert visited == ["telemetry/sensor-synthetic-diagnostic/event-guarded-first"]
    role.assert_not_called()
    assert not receipt_path_for(ws.root, second["invocation_id"]).exists()
    report = command("metrics", "--plan", str(path), "--plan-sha256", pin, "--fairness-modes")
    assert [r["status"] for r in report["attempts"]] == ["COMPLETED", "FAILED"]
    assert report["attempts"][1]["metrics"] is None
    assert report["completion_fraction"]["denominator"] == 2
    assert report["fairness_modes"]["eligible_controlled_pairs"] == 0
    (pair,) = report["paired_coordination"]["pairs"]
    assert pair["status"] == "partner_not_completed"
    assert set(pair["independent_minus_coordinated"].values()) == {None}
    with patch.object(
        generator.SyntheticTelemetryGenerator, "generate", side_effect=AssertionError
    ):
        assert command("verify", str(Path(ok["run_dir"])))["valid"]


@pytest.mark.negative
@pytest.mark.parametrize("version", [2, 3])
@pytest.mark.parametrize("declaration", [None, "a" * 64])
def test_asymmetric_metric_dictionary_is_refused_before_either_role_can_be_allocated(
    isolated_workspace: IsolatedWorkspace, command: Command, version: int, declaration: str | None
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws)
    doc["attempts"] = doc["attempts"][:2]
    doc["format"] = f"pacd-development-comparison-plan-v{version}"
    first, second = doc["attempts"]
    if declaration is not None:
        first["expected"]["metric_dictionary_sha256"] = declaration
    second["expected"]["metric_dictionary_sha256"] = "b" * 64
    path = ws.root / "dictionary.json"
    path.write_bytes(canonical_json_bytes(doc))
    pin = canonical_sha256(doc)
    with pytest.raises(ValueError, match="Inconsistent controlled inputs"):
        ComparisonPlan.model_validate(doc)
    for member in (first, second):
        assert launch(ws, command, path, pin, member, code=2)["status"] == "INVALID"
    assert not (ws.root / "var/invocations").exists()
    assert not list(ws.output_root.iterdir())
    assert (
        command("metrics", "--plan", str(path), "--plan-sha256", pin, code=2)["status"] == "INVALID"
    )


@pytest.mark.negative
@pytest.mark.parametrize("change", ["seed", "coverage", "unused_mean"])
def test_silent_detector_substitution_is_rejected_even_when_readings_would_be_identical(
    isolated_workspace: IsolatedWorkspace, command: Command, change: str
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws)
    path = ws.root / "detector.json"
    path.write_bytes(canonical_json_bytes(doc))
    pin = canonical_sha256(doc)
    initialize = generator.SyntheticTelemetryGenerator.__init__

    def altered(
        instance: generator.SyntheticTelemetryGenerator,
        run_seed: int,
        sensor: generator.Sensor,
        profile: generator.DetectorProfile,
    ) -> None:
        if change == "seed":
            run_seed += 1
        elif change == "coverage":
            sensor = sensor.model_copy(update={"coverage": 0.999999})
        else:
            profile = profile.model_copy(update={"adversary_signal_mean": 0.8})
        initialize(instance, run_seed, sensor, profile)

    first = doc["attempts"][0]
    # The benign schedule never uses the adverse mean. Coverage and seed
    # changes are also silent on this full-coverage, zero-noise schedule.
    with (
        patch.object(generator.SyntheticTelemetryGenerator, "__init__", altered),
        patch.object(generator.SyntheticTelemetryGenerator, "generate") as generate,
    ):
        rejected = launch(ws, command, path, pin, first, code=1)
        generate.assert_not_called()
    assert rejected["status"] == "FAILED"
    assert not receipt_path_for(ws.root, first["invocation_id"]).exists()
    report = command("metrics", "--plan", str(path), "--plan-sha256", pin)
    assert report["attempts"][0]["status"] == "FAILED"
    assert report["attempts"][0]["metrics"] is None
    assert report["paired_coordination"]["matched_fraction"]["numerator"] == 0
