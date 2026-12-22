"""Challenge producer drift and forecast alignment with the original synthetic deliveries."""

import json
import math
from fractions import Fraction
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.configuration import CalibrationStudy
from pacd_sim.constants import CALIBRATION_METRIC_FILE, SENSING_EVIDENCE_FILE
from pacd_sim.hypotheses.update import BeliefState
from pacd_sim.metrics.calibration import CalibrationEpisode, calibration_from_rows, score_forecasts
from pacd_sim.metrics.summarize import summary_from_raw_table
from pacd_sim.reproducibility import evidence_validation
from pacd_sim.reproducibility.canonical import canonical_json, canonical_sha256
from pacd_sim.reproducibility.receipts import verify_execution_receipt

from .test_approval_burden import Command


def _launch(
    ws: IsolatedWorkspace, command: Command, *, passive: bool = False, seed: int = 424242
) -> Path:
    cfg = ws.config_root
    scenario = "sensor_delayed" if passive else "repeated_readings"
    baseline = "static_review" if passive else "diagnostic_baseline"
    metric = SENSING_EVIDENCE_FILE if passive else CALIBRATION_METRIC_FILE
    return Path(
        command(
            "diagnostic",
            "--scenario",
            str(cfg / f"scenarios/diagnostic_{scenario}.yaml"),
            "--baseline",
            str(cfg / f"defenders/{baseline}.yaml"),
            "--metrics",
            str(cfg / "metrics" / metric),
            "--seed",
            str(seed),
        )["run_dir"]
    )


def _row_digest(row: dict[str, Any]) -> str:
    fields = {k: v for k, v in row.items() if k not in ("created_at", "run_id")}
    fields["payload_json"] = json.loads(row["payload_json"])
    return canonical_sha256([fields])


@pytest.mark.reproducibility
@pytest.mark.parametrize("seed", [424242, 424243])
def test_forecasts_and_scores_from_original_observations(
    isolated_workspace: IsolatedWorkspace, command: Command, seed: int
) -> None:
    run = _launch(isolated_workspace, command, seed=seed)
    rows = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
    calibration = command("metrics", str(run))["metrics"]["calibration"]
    forecasts = calibration["forecasts"]
    starts = [i for i, row in enumerate(rows) if row["event_type"] == "observation"]
    assert len(starts) == len(forecasts) == 5
    predictions = []
    user = 0.1
    for i, forecast in zip(starts, forecasts, strict=True):
        source, hypothesis = rows[i], rows[i + 3]
        event = json.loads(source["payload_json"])
        assert hypothesis["event_type"] == "hypothesis"
        assert forecast["source_sequence"] == source["sequence"]
        assert forecast["forecast_sequence"] == hypothesis["sequence"]
        assert forecast["event_id"] == event["event_id"]
        assert forecast["subject_id"] == source["entity_id"] == hypothesis["entity_id"]
        assert forecast["tick"] == source["tick"] == hypothesis["tick"]
        assert forecast["source_semantic_sha256"] == _row_digest(source)
        assert forecast["forecast_semantic_sha256"] == _row_digest(hypothesis)
        if event["event_kind"] == "benign_administrative":
            assert source["entity_id"] == "identity-synthetic-admin"
            expected = 0.1 * (1 - (1 - event["signal"]) / 2)
        else:
            assert event["event_kind"] == "simulated_adversary"
            assert source["entity_id"] == "identity-synthetic-user"
            user += (1 - user) * event["signal"]
            expected = user
        assert forecast["probability"] == expected
        assert json.loads(hypothesis["payload_json"])["compromise_probability"] == expected
        predictions.append(Fraction(str(expected)))

    assert [(f["tick"], f["release_tick"], f["outcome"]) for f in forecasts] == [
        (2, 3, False),
        (3, 4, True),
        (3, 4, True),
        (4, None, None),
        (5, 6, None),
    ]
    assert predictions[1] < predictions[2] <= predictions[3] <= predictions[4] <= 1
    scores = calibration["scores"]
    assert [scores[k] for k in ("issued", "scored", "unlabelled", "release_after_horizon")] == [
        5,
        3,
        1,
        1,
    ]
    a, b, c = predictions[:3]
    assert a < Fraction(1, 4) and min(b, c) >= Fraction(3, 4)
    errors = [a, 1 - b, 1 - c]
    squared = sum(err**2 for err in errors)
    assert scores["brier_sum_exact"] == str(squared)
    assert scores["brier_mean_exact"] == str(squared / 3)
    assert scores["expected_calibration_error_exact"] == str(sum(errors) / 3)
    assert [bin_["count"] for bin_ in scores["bins"]] == [1, 0, 0, 2]
    confidence = [1 - a, b, c]
    cap = Fraction(99, 100)
    log_loss = -sum(math.log(min(p, cap)) for p in confidence) / 3
    assert scores["clipped_probabilities"] == sum(p > cap for p in confidence)
    assert float(scores["mean_natural_log_loss_decimal34"]) == pytest.approx(log_loss, abs=1e-14)
    for cutoff, point in zip((0.5, 0.75, 0.9), scores["confidence_coverage"], strict=True):
        count = sum(p >= Fraction(str(cutoff)) for p in confidence)
        assert point["threshold"] == cutoff
        assert count == point["covered"] == point["correct"]
        assert point["coverage_exact"] == str(Fraction(count, 3))
        assert point["abstained"] == 3 - count


@pytest.mark.scenario
def test_release_at_horizon_and_absent_labels_leave_all_predictions_unchanged(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    run = _launch(isolated_workspace, command)
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    declaration = json.loads(rows[-1]["payload_json"])["evaluator_config"]["metric_definition"]
    study = CalibrationStudy.model_validate(declaration["calibration_study"])
    original = calibration_from_rows(rows, study, 5)
    # Change evaluator declarations in memory only. Invert the first outcome,
    # leave the other four forecasts unlabelled and cross the horizon by one tick.
    for release in (5, 6):
        first = study.outcomes[0].model_copy(update={"release_tick": release, "compromised": True})
        changed = CalibrationStudy.model_validate(study.model_dump() | {"outcomes": [first]})
        episode = calibration_from_rows(rows, changed, 5)
        evidence_validation._check_calibration_inputs(rows, changed, 5, episode)
        assert [f.probability for f in episode.forecasts] == [
            f.probability for f in original.forecasts
        ]
        scores = episode.scores
        assert scores["issued"] == 5 and scores["unlabelled"] == 4
        assert scores["scored"] == int(release == 5)
        assert scores["release_after_horizon"] == int(release > 5)
        if release == 5:
            assert episode.forecasts[0].outcome is True
            p = Fraction(str(original.forecasts[0].probability))
            assert scores["brier_mean_exact"] == str((1 - p) ** 2)
        else:
            assert all(f.outcome is None for f in episode.forecasts)
            assert scores["brier_sum_exact"] == "0" and scores["brier_mean_exact"] is None
            assert scores["expected_calibration_error_exact"] is None
            assert scores["mean_natural_log_loss_decimal34"] is None


@pytest.mark.negative
def test_shared_probability_accessor_cannot_validate_its_own_wrong_passive_prior(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _launch(isolated_workspace, command, passive=True)
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    assert summary_from_raw_table(table)["summary_format"] == "episode_sensing_evidence_v1"
    hypotheses = [row for row in rows if row["event_type"] == "hypothesis"]
    assert len(hypotheses) == 7
    for row in hypotheses:
        payload = json.loads(row["payload_json"])
        assert payload["compromise_probability"] == 0.1
        row["payload_json"] = canonical_json(payload | {"compromise_probability": 0.2})
    # Match the erroneous input to the erroneous producer accessor. Reusing that
    # accessor to reconstruct the wire value would accept every changed row.
    monkeypatch.setattr(BeliefState, "compromise_probability", lambda self, subject_id: 0.2)
    with pytest.raises(ValueError, match="reconstructed event semantics"):
        summary_from_raw_table(pa.Table.from_pylist(rows, schema=table.schema))


@pytest.mark.negative
def test_identity_receipt_cannot_validate_faulty_producer_probabilities(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The ordinary profile allows an identity-only receipt. Keep the same
    # accessor fault present during production and every public reader call.
    ws = isolated_workspace
    monkeypatch.setattr(BeliefState, "compromise_probability", lambda self, subject_id: 0.2)
    run = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios/diagnostic_sensor_delayed.yaml"),
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
            "--seed",
            "424242",
        )["run_dir"]
    )
    assert verify_execution_receipt(
        workspace_root=ws.root,
        run_dir=run,
        manifest=json.loads((run / "manifest.json").read_bytes()),
    ).identity_assured
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    issued = [
        json.loads(row["payload_json"])["compromise_probability"]
        for row in rows
        if row["event_type"] == "hypothesis"
    ]
    assert issued == [0.2] * 7
    verification = command("verify", str(run), code=1)
    assert not verification["semantic_content_valid"]
    assert any("reconstructed event semantics" in error for error in verification["errors"])
    assert "metrics" not in command("metrics", str(run), code=1)
    withheld = command("evidence-trace", str(run), "--show-support", code=1)
    assert "evidence_trace" not in withheld and "evidence_support" not in withheld


@pytest.mark.negative
def test_consistent_rescoring_cannot_move_a_forecast_or_substitute_a_label(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _launch(isolated_workspace, command)
    table = pq.read_table(run / "raw/events.parquet")
    assert summary_from_raw_table(table)["summary_format"] == "episode_calibration_v1"
    changes: tuple[dict[str, object], ...] = (
        {"source_semantic_sha256": "a" * 64},
        {"forecast_semantic_sha256": "b" * 64},
        {"event_id": "other-occurrence"},
        {"subject_id": "other-subject"},
        {"probability": 0.25},
        {"release_tick": 3},
        {"outcome": False},
        {"release_tick": 6, "outcome": None, "status": "release_after_horizon"},
    )
    for substitution in changes:

        def shifted(
            rows: list[dict[str, object]],
            study: CalibrationStudy,
            horizon: int,
            change: dict[str, object] = substitution,
        ) -> CalibrationEpisode:
            result = calibration_from_rows(rows, study, horizon)
            forecasts = list(result.forecasts)
            forecasts[1] = forecasts[1].model_copy(update=change)
            return CalibrationEpisode.model_validate(
                result.model_dump()
                | {
                    "forecasts": forecasts,
                    "scores": score_forecasts(forecasts, result.rules, horizon),
                }
            )

        monkeypatch.setattr(evidence_validation, "calibration_from_rows", shifted)
        with pytest.raises(ValueError, match="forecast input"):
            summary_from_raw_table(table)


@pytest.mark.negative
def test_score_and_denominator_drift_cannot_survive_reconstruction(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _launch(isolated_workspace, command)
    table = pq.read_table(run / "raw/events.parquet")
    pristine = evidence_validation.calibration_measurements_from_raw(
        table.to_pylist(), table.schema
    )
    for key in (
        "issued",
        "scored",
        "release_after_horizon",
        "unlabelled",
        "brier_sum_exact",
        "brier_mean_exact",
    ):
        bad = pristine.model_copy(update={"scores": pristine.scores | {key: 0}})
        monkeypatch.setattr(
            evidence_validation, "calibration_from_rows", lambda *_, value=bad: value
        )
        with pytest.raises(ValueError, match="denominator or Brier"):
            summary_from_raw_table(table)
    result = command("metrics", str(run), code=1)
    assert result["status"] == "INVALID" and "metrics" not in result
