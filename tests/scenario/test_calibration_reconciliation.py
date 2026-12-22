"""Challenge a shared arithmetic fault through the synthetic diagnostic entry point."""

import json
from collections.abc import Sequence
from copy import deepcopy
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.configuration import CalibrationRules
from pacd_sim.constants import CALIBRATION_METRIC_FILE
from pacd_sim.metrics import calibration
from pacd_sim.metrics.calibration import IssuedForecast, score_forecasts
from pacd_sim.metrics.summarize import summarize_raw_events

from .test_approval_burden import Command
from .test_registered_metrics import entry, register


def _launch(ws: IsolatedWorkspace) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios/diagnostic_repeated_readings.yaml"),
        "--metrics",
        str(ws.config_root / "metrics" / CALIBRATION_METRIC_FILE),
        "--seed",
        "424242",
    ]


def _divide_by_issued(
    forecasts: Sequence[IssuedForecast], rules: CalibrationRules, horizon: int
) -> dict[str, object]:
    """Make the producer and its record validator agree on a wrong denominator."""
    scores = score_forecasts(forecasts, rules, horizon)
    assert scores["issued"] == 5 and scores["scored"] == 3
    key = "mean_natural_log_loss_decimal34"
    with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):
        scores[key] = str(Decimal(str(scores[key])) * 3 / 5)
    return scores


@pytest.mark.negative
def test_shared_score_fault_cannot_receive_a_completion_receipt(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    invocation = "c" * 32
    monkeypatch.setattr(calibration, "score_forecasts", _divide_by_issued)
    failure = command(*_launch(ws), "--invocation-id", invocation, code=2)
    assert "Calibration scores differ from independent replay" in failure["reason"]
    (run,) = ws.output_root.glob("*-" + invocation)
    status = json.loads((run / "status.json").read_bytes())
    assert status["completion_status"] == "FAILED"
    assert not (ws.root / "var/receipts" / (invocation + ".json")).exists()
    assert not (run / "derived/episode_summary.parquet").exists()
    assert not (run / "derived/episode_summary.csv").exists()
    assert "metrics" not in command("metrics", str(run), code=1)


@pytest.mark.negative
def test_independent_replay_checks_every_score_before_regeneration(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    run = Path(command(*_launch(ws))["run_dir"])
    raw = run / "raw/events.parquet"
    (original,) = pq.read_table(run / "derived/episode_summary.parquet").to_pylist()
    assert command("verify", str(run))["valid"]
    honest: dict[str, Any] = json.loads(original["calibration_json"])["scores"]
    codes = ("bin", "empty", "weight", "clip", "precision", "curve", "omitted", "extra")
    for code in codes:
        scores = deepcopy(honest)
        if code == "bin":
            scores["bins"][0]["includes_upper"] = True
        elif code == "empty":
            assert scores["bins"][1]["count"] == 0
            scores["bins"][1]["positive_fraction_exact"] = "0"
        elif code == "weight":
            scores["expected_calibration_error_exact"] = "0"
        elif code == "clip":
            scores["clipped_probabilities"] += 1
        elif code == "precision":
            key = "mean_natural_log_loss_decimal34"
            scores[key] = str(Decimal(scores[key]).next_plus(Context(prec=34)))
        elif code == "curve":
            scores["confidence_coverage"][-1]["coverage_exact"] = "2/5"
        elif code == "omitted":
            del scores["bins"]
        else:
            scores["unregistered_score"] = 0
        assert scores != honest
        # The same faulty scorer is used to create and validate the record.
        monkeypatch.setattr(calibration, "score_forecasts", lambda *_, values=scores: values)
        destination = ws.root / code
        with pytest.raises(ValueError, match="Calibration scores differ from independent replay"):
            summarize_raw_events(raw, destination, workspace_root=ws.root)
        assert not destination.exists()
    assert pq.read_table(run / "derived/episode_summary.parquet").to_pylist() == [original]


@pytest.mark.reproducibility
def test_registered_eligibility_keeps_attempts_and_forecasts_separate(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    slots = [entry("observed", 1), entry("absent", 2)]
    path = ws.root / "attempts.json"
    pin = register(path, slots)
    args = ["metrics", "--register", str(path), "--register-sha256", pin]
    result = command(*_launch(ws), "--invocation-id", str(slots[0]["invocation_id"]))
    single = command("metrics", result["run_dir"])
    report = command(*args)
    observed, absent = report["attempts"]
    assert report["completion_fraction"]["value"] == 0.5
    assert observed["metrics"] == single["metrics"]
    assert observed["metrics_sha256"] == single["metrics_sha256"]
    assert absent["status"] == "INCOMPLETE" and absent["metrics"] is None
    scores = observed["metrics"]["calibration"]["scores"]
    assert (scores["issued"], scores["scored"]) == (5, 3)
    assert scores["release_after_horizon"] == scores["unlabelled"] == 1

    with monkeypatch.context() as altered:
        altered.setattr(calibration, "score_forecasts", _divide_by_issued)
        invalid = command(*args)
        assert invalid["completion_fraction"]["value"] == 0
        assert [r["status"] for r in invalid["attempts"]] == ["INVALID", "INCOMPLETE"]
        assert all(r["metrics"] is r["metrics_sha256"] is None for r in invalid["attempts"])
    assert command(*args) == report
