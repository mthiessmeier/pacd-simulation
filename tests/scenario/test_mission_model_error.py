"""Separate malformed mission input from a plausible error on the same realized trajectory."""

import json
from copy import deepcopy
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.configuration import MissionModelStudy, ScenarioConfig
from pacd_sim.constants import (
    MISSION_METRIC_FILE,
    MODEL_ERROR_METRIC_FILE,
    SERVICE_INTERRUPTION_FILE,
)
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.metrics.mission_model_error import ModelObservation, mission_model_sensitivity
from pacd_sim.reproducibility.canonical import canonical_json, canonical_sha256

from .test_approval_burden import Command


def _args(ws: IsolatedWorkspace, metric: str, condition: str) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / SERVICE_INTERRUPTION_FILE),
        "--baseline",
        str(ws.config_root / "defenders" / (condition + ".yaml")),
        "--metrics",
        str(ws.config_root / "metrics" / metric),
    ]


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    ("condition", "truth", "fractions", "down"),
    [
        ("static_review", "1/3", ["2/9", "5/18", "7/18", "1/3"], [2, 4]),
        ("pacd_corroborated_review", "2/9", ["2/9", "1/9", "1/3", "1/3"], [0, 4]),
    ],
)
def test_model_variants_preserve_the_verified_reference_episode(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    condition: str,
    truth: str,
    fractions: list[str],
    down: list[int],
) -> None:
    ws = isolated_workspace
    ordinary = Path(command(*_args(ws, MISSION_METRIC_FILE, condition))["run_dir"])
    studied = Path(command(*_args(ws, MODEL_ERROR_METRIC_FILE, condition))["run_dir"])
    normal_view = command("metrics", str(ordinary))["metrics"]
    assert "mission_model_sensitivity" not in normal_view
    measured = command("metrics", str(studied))["metrics"]
    assert measured["mission_measurements"] == normal_view["mission_measurements"]
    assert measured["mission_measurements"]["loss_fraction_exact"] == truth
    reference = measured["mission_model_sensitivity"]
    study = load_yaml_config(ws.config_root / "metrics" / MODEL_ERROR_METRIC_FILE)[
        "mission_model_study"
    ]
    assert reference["study_sha256"] == canonical_sha256(study)
    assert reference["truth_scenario_sha256"] == canonical_sha256(
        load_yaml_config(ws.config_root / "scenarios" / SERVICE_INTERRUPTION_FILE)
    )
    assert reference["reference_loss"]["loss_fraction_exact"] == truth
    assert [m["unavailable_ticks"] for m in reference["reference_loss"]["per_mission"]] == down
    assert [v["mission_loss"]["loss_fraction_exact"] for v in reference["variants"]] == fractions
    assert [v["name"] for v in reference["variants"]] == [
        "omit-session-support",
        "emphasize-a",
        "emphasize-b",
        "omit-support-emphasize-b",
    ]
    for v in reference["variants"]:
        assert v["definition_sha256"] == canonical_sha256(v["definition"])
        assert len(v["operational_missions_by_observation"]) == len(
            reference["reference_observations"]
        )
    if condition == "static_review":
        masked = reference["variants"][-1]
        assert masked["loss_fraction_error_exact"] == "0"
        assert [m["unavailable_ticks"] for m in masked["mission_loss"]["per_mission"]] == [0, 4]
        # A missing dependency masks A's outage while a different B weight cancels the net error.
        assert masked["operational_missions_by_observation"][-1] == ["mission-a"]
        assert reference["reference_observations"][-1]["operational_missions"] == []

    def scientific_events(root: Path) -> list[dict[str, object]]:
        ignore = {"config_hash", "configuration_hash", "created_at", "run_id"}
        events = pq.read_table(root / "raw/events.parquet").to_pylist()
        return [
            {k: v for k, v in e.items() if k not in ignore}
            for e in events
            if e["event_type"] != "manifest"
        ]

    assert scientific_events(ordinary) == scientific_events(studied)
    assert command("verify", str(studied))["valid"]


def test_malformed_model_study_refused_before_allocation(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    metric_path = ws.config_root / "metrics" / MODEL_ERROR_METRIC_FILE
    config = load_yaml_config(metric_path)
    scenario = load_yaml_config(ws.config_root / "scenarios" / SERVICE_INTERRUPTION_FILE)
    original = json.loads(canonical_json(config["mission_model_study"]))
    for _name, change in [
        ("missing-edge", {"omitted_dependencies": ["missing-edge"]}),
        ("missing-mission", {"changed_weights": [{"mission_id": "missing", "weight": 0.1}]}),
        ("same-weight", {"changed_weights": [{"mission_id": "mission-a", "weight": 0.5}]}),
        ("negative", {"changed_weights": [{"mission_id": "mission-b", "weight": -0.5}]}),
        ("duplicate", {"omitted_dependencies": ["dependency-a", "dependency-a"]}),
        ("empty", {"omitted_dependencies": [], "changed_weights": []}),
    ]:
        source = deepcopy(original)
        source["variants"][0].update(change)
        with pytest.raises(ValueError):
            study = MissionModelStudy.model_validate(source)
            study.bind(ScenarioConfig.model_validate(scenario), canonical_sha256(scenario))
    metric_path.write_text(
        canonical_json(
            config | {"mission_model_study": original | {"truth_scenario_sha256": "a" * 64}}
        ),
        encoding="utf8",
    )
    failed = command(*_args(ws, MODEL_ERROR_METRIC_FILE, "static_review"), code=2)
    assert "exact governed reference" in failed["reason"]
    assert not list(ws.output_root.iterdir())


def test_metric_reads_only_attributed_memberships(isolated_workspace: IsolatedWorkspace) -> None:
    root = isolated_workspace.config_root
    scenario = load_yaml_config(root / "scenarios" / SERVICE_INTERRUPTION_FILE)
    parsed = ScenarioConfig.model_validate(scenario)
    study = MissionModelStudy.model_validate(
        load_yaml_config(root / "metrics" / MODEL_ERROR_METRIC_FILE)["mission_model_study"]
    )
    governed = tuple(m.id for m in parsed.missions)
    inputs = [(variant.name, governed) for variant in study.variants]

    def measure(alternatives: tuple[tuple[str, tuple[str, ...]], ...]) -> dict[str, object]:
        obs = ModelObservation(0, "a" * 64, governed, alternatives)
        return mission_model_sensitivity(study, parsed, canonical_sha256(scenario), [obs], 5)

    report = measure(tuple(inputs))
    assert report["reference_observations"] == [
        {"index": 0, "tick": 0, "state_sha256": "a" * 64, "operational_missions": list(governed)}
    ]
    for wrong in (tuple(reversed(inputs)), tuple(inputs[:-1])):
        with pytest.raises(ValueError, match="every declared alternative"):
            measure(wrong)
