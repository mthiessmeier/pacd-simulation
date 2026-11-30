"""Native synthetic calibration at a declared reference time with no responder access to labels."""

import csv
import json
import math
from fractions import Fraction
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.configuration import CalibrationRules
from pacd_sim.constants import CALIBRATION_METRIC_FILE
from pacd_sim.metrics.calibration import IssuedForecast, score_forecasts
from pacd_sim.metrics.summarize import CALIBRATION_SUMMARY_SCHEMA, summarize_raw_events
from pacd_sim.reproducibility.canonical import canonical_json

from .test_approval_burden import Command


def _args(ws: IsolatedWorkspace) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios/diagnostic_repeated_readings.yaml"),
        "--baseline",
        str(ws.config_root / "defenders/diagnostic_baseline.yaml"),
    ]


@pytest.mark.reproducibility
def test_raw_calibration_fields_from_the_original_separate_forecasts_and_labels(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
) -> None:
    ws = isolated_workspace
    ordinary = Path(command(*_args(ws))["run_dir"])
    run = Path(
        command(*_args(ws), "--metrics", str(ws.config_root / "metrics" / CALIBRATION_METRIC_FILE))[
            "run_dir"
        ]
    )
    assert command("verify", str(run))["valid"]
    assert "calibration" not in command("metrics", str(ordinary))["metrics"]
    view = command("metrics", str(run))["metrics"]["calibration"]
    raw = pq.read_table(run / "raw/events.parquet")
    original = pq.read_table(ordinary / "raw/events.parquet").to_pylist()
    fields = [
        "event_type",
        "tick",
        "entity_id",
        "action_id",
        "outcome",
        "disposition",
        "payload_json",
    ]
    assert [[r[k] for k in fields] for r in original[:-1]] == [
        [r[k] for k in fields] for r in raw.to_pylist()[:-1]
    ]
    staged = view["forecasts"]
    assert [(f["tick"], f["status"], f["outcome"]) for f in staged] == [
        (2, "scored", False),
        (3, "scored", True),
        (3, "scored", True),
        (4, "unlabelled", None),
        (5, "release_after_horizon", None),
    ]
    ps = [
        Fraction(str(json.loads(row["payload_json"])["compromise_probability"]))
        for row in original
        if row["event_type"] == "hypothesis"
    ]
    assert [f["probability"] for f in staged] == [float(p) for p in ps]
    assert ps[1] != ps[2] and staged[1]["source_sequence"] != staged[2]["source_sequence"]
    scores = view["scores"]
    assert (
        scores["issued"],
        scores["scored"],
        scores["unlabelled"],
        scores["release_after_horizon"],
    ) == (5, 3, 1, 1)
    brier = (ps[0] ** 2 + (1 - ps[1]) ** 2 + (1 - ps[2]) ** 2) / 3
    assert Fraction(scores["brier_mean_exact"]) == brier
    assert [b["count"] for b in scores["bins"]] == [1, 0, 0, 2]
    assert Fraction(scores["expected_calibration_error_exact"]) == (ps[0] + 2 - ps[1] - ps[2]) / 3
    expected_log = (
        -(math.log1p(-float(ps[0])) + math.log(float(ps[1])) + math.log(float(ps[2]))) / 3
    )
    assert float(scores["mean_natural_log_loss_decimal34"]) == pytest.approx(
        expected_log, abs=1e-14
    )
    assert [c["covered"] for c in scores["confidence_coverage"]] == [3, 3, 2]
    assert [c["selective_accuracy_exact"] for c in scores["confidence_coverage"]] == ["1"] * 3
    physical = pq.read_table(run / "derived/episode_summary.parquet")
    assert physical.schema.equals(CALIBRATION_SUMMARY_SCHEMA, check_metadata=True)
    with (run / "derived/episode_summary.csv").open(encoding="utf8", newline="") as f:
        (csv_row,) = csv.DictReader(f)
    assert (
        csv_row["calibration_json"]
        == physical.to_pylist()[0]["calibration_json"]
        == canonical_json(view)
    )
    restored = ws.root / "restored-calibration"
    summarize_raw_events(run / "raw/events.parquet", restored, workspace_root=ws.root)
    for name in ("episode_summary.csv", "episode_summary.parquet"):
        assert (restored / name).read_bytes() == (run / "derived" / name).read_bytes()
    rows = raw.to_pylist()
    idx = next(i for i, row in enumerate(rows) if row["event_type"] == "hypothesis")
    row = rows[idx]
    wrong = canonical_json(json.loads(row["payload_json"]) | {"compromise_probability": 1})
    for name, changed in [
        ("score", rows[:idx] + [row | {"payload_json": wrong}] + rows[idx + 1 :]),
        ("subject", rows[:idx] + [row | {"entity_id": "other-subject"}] + rows[idx + 1 :]),
        (
            "missing-forecast",
            [r | {"sequence": i} for i, r in enumerate(rows[:idx] + rows[idx + 1 :], 1)],
        ),
    ]:
        source, dest = ws.root / (name + ".parquet"), ws.root / name
        pq.write_table(pa.Table.from_pylist(changed, schema=raw.schema), source)
        with pytest.raises(ValueError):
            summarize_raw_events(source, dest, workspace_root=ws.root)
        assert not dest.exists()


def test_calibration_endpoint_clipping_threshold_ties_and_absent_denominator() -> None:
    rules = CalibrationRules.model_validate(
        {
            "bin_edges": [0.0, 0.25, 0.5, 0.75, 1.0],
            "log_clip": 0.01,
            "confidence_thresholds": [0.5, 0.75, 0.9],
        }
    )
    forecasts = [
        IssuedForecast.model_validate(
            {
                "event_id": f"e-{i}",
                "subject_id": "subject",
                "tick": i,
                "release_tick": i,
                "source_sequence": 2 * i + 1,
                "forecast_sequence": 2 * i + 2,
                "source_semantic_sha256": "a" * 64,
                "forecast_semantic_sha256": "b" * 64,
                "status": "scored",
                "outcome": outcome,
                "probability": p,
            }
        )
        for i, (p, outcome) in enumerate(
            [(0.0, True), (0.25, False), (0.5, True), (0.75, True), (0.9, False), (1.0, False)]
        )
    ]
    report = score_forecasts(forecasts, rules, 6)
    bins = report["bins"]
    curve = report["confidence_coverage"]
    assert isinstance(bins, list) and [b["count"] for b in bins] == [1, 1, 1, 3]
    assert isinstance(curve, list) and [c["covered"] for c in curve] == [6, 5, 3]
    assert [c["correct"] for c in curve] == [3, 2, 0]
    assert report["clipped_probabilities"] == 2
    expected = -(2 * math.log(0.01) + 2 * math.log(0.75) + math.log(0.5) + math.log(0.1)) / 6
    assert float(str(report["mean_natural_log_loss_decimal34"])) == pytest.approx(expected)
    tiny_clip = CalibrationRules.model_validate(rules.model_dump() | {"log_clip": 5e-324})
    endpoint = score_forecasts(forecasts[-1:], tiny_clip, 6)
    assert float(str(endpoint["mean_natural_log_loss_decimal34"])) == pytest.approx(
        324 * math.log(10) - math.log(5)
    )
    absent = score_forecasts(
        [
            f.model_copy(update={"outcome": None, "status": "unlabelled", "release_tick": None})
            for f in forecasts
        ],
        rules,
        6,
    )
    assert absent["issued"] == 6 and absent["scored"] == 0 and absent["unlabelled"] == 6
    assert all(
        absent[k] is None
        for k in (
            "brier_mean_exact",
            "expected_calibration_error_exact",
            "mean_natural_log_loss_decimal34",
        )
    )
