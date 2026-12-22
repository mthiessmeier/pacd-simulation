"""Vary only the governed event labels while observing both specialist interfaces."""

import json
from pathlib import Path

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import MATCHED_REVIEW_FILES
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_specialist_input_parity import (
    METRIC,
    REGISTRY,
    SCENARIO,
    _document,
    _launch,
    _observe_boundaries,
    _pin,
)


@pytest.mark.reproducibility
def test_changing_truth_labels_alone_does_not_change_visible_specialist_inputs(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = _document(ws, 3, pairs=2)
    rows = doc["attempts"]
    alternate = "diagnostic_guarded_adverse.yaml"
    scenarios = ws.config_root / "scenarios"
    benign = harness.load_yaml_config(scenarios / SCENARIO)
    adverse = harness.load_yaml_config(scenarios / alternate)
    labels = ("benign_administrative", "simulated_adversary")
    # Establish exactly what varied in these two existing synthetic scripts.
    standardized = []
    for scenario, kind in zip((benign, adverse), labels, strict=True):
        script = json.loads(canonical_json_bytes(scenario))
        script.pop("name")
        assert [event.pop("kind") for event in script["events"]] == [kind] * 4
        standardized.append(script)
    assert standardized[0] == standardized[1]
    alternate_inputs = [
        harness.validate_diagnostic_configuration_files(
            ws.repo_root,
            seed_file=REGISTRY,
            scenario_file=alternate,
            defender_file=condition,
            metric_file=METRIC,
        )
        for condition in MATCHED_REVIEW_FILES
    ]
    for position, member in enumerate(rows[2:]):
        member["cell_id"] = f"adverse-{position}"
        member["expected"].update(
            scenario=adverse["name"],
            events_sha256=canonical_sha256(adverse["events"]),
            config_sha256=alternate_inputs[position]["config_hash"],
        )
        member["coordination_pair"]["coordinated_config_sha256"] = alternate_inputs[0][
            "config_hash"
        ]
    pin = _pin(ws, doc)
    mislabeled = json.loads(Path(pin[1]).read_bytes())
    mislabeled["attempts"][3]["comparison_mode"] = "system_level"
    invalid = ws.root / "different-mode.json"
    invalid.write_bytes(canonical_json_bytes(mislabeled))
    command(
        "metrics", "--plan", str(invalid), "--plan-sha256", canonical_sha256(mislabeled), code=2
    )
    assert not (ws.root / "var/invocations").exists()

    calls = []
    for i in (2, 0, 3, 1):
        args = _launch(ws, pin, rows[i])
        if i >= 2:
            args[args.index("--scenario") + 1] = str(scenarios / alternate)
        with _observe_boundaries() as trace:
            run = Path(command(*args)["run_dir"])
        assert command("verify", str(run))["valid"]
        raw = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
        observed = [json.loads(r["payload_json"]) for r in raw if r["event_type"] == "observation"]
        assert [item["event_kind"] for item in observed] == [labels[i // 2]] * 4
        assert [v.event_kind for v in trace.observations] == [labels[i // 2]] * 4
        assert len(trace.roles) == 8 and len(trace.components) == 4
        calls.append((trace.roles, trace.components, trace.sensors, trace.profiles))
    assert all(call == calls[0] for call in calls[1:])
    report = command("metrics", *pin, "--fairness-modes")
    assert report["fairness_modes"]["eligible_controlled_pairs"] == 2
    assert [mode["verified_attempts"] for mode in report["fairness_modes"]["modes"]] == [4, 0]
    slots = report["attempts"]
    assert len({row["observed"]["events_sha256"] for row in slots}) == 2
    assert len({row["observed"]["config_sha256"] for row in slots}) == 4
    pairs = report["paired_coordination"]["pairs"]
    ids = {
        pair[role]["decision_inputs_sha256"]
        for pair in pairs
        for role in ("coordinated", "independent")
    }
    assert len(ids) == 1 and None not in ids
    assert [p["independent_minus_coordinated"]["forwarded_referrals"] for p in pairs] == [1, 1]
    detailed = command("metrics", *pin, "--paired-inputs")["paired_coordination"]["pairs"]
    disclosures = [
        pair["input_parity"][side]["inputs"]
        for pair in detailed
        for side in ("coordinated", "independent")
    ]
    assert all(d["visible_readings"] == disclosures[0]["visible_readings"] for d in disclosures)
    assert all(
        d["exogenous"]["streams"] == disclosures[0]["exogenous"]["streams"] for d in disclosures
    )
    assert len({d["exogenous"]["events_sha256"] for d in disclosures}) == 2
