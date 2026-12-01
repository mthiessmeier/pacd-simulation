"""Resolve each shipped diagnostic definition at its producer and reject a different planned arm."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
import yaml
from conftest import IsolatedWorkspace

from pacd_sim.constants import (
    BURDEN_METRIC_FILE,
    DEFAULT_BASELINE_FILE,
    DIAGNOSTIC_BASELINE_FILES,
    SENSING_BASELINE_FILES,
    policy_file_for_scenario,
)
from pacd_sim.harness.run import validate_diagnostic_configuration_files
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_comparison_plan import example


@pytest.mark.reproducibility
@pytest.mark.parametrize("baseline", DIAGNOSTIC_BASELINE_FILES)
def test_every_shipped_condition_resolves_to_its_pinned_source(
    isolated_workspace: IsolatedWorkspace, command: Command, baseline: str
) -> None:
    ws = isolated_workspace
    scenario = (
        "diagnostic_identity_smoke.yaml"
        if baseline == DEFAULT_BASELINE_FILE
        else "diagnostic_sensing_nominal.yaml"
        if baseline in SENSING_BASELINE_FILES
        else "diagnostic_guarded_benign.yaml"
    )
    cfg = ws.config_root
    definition = cfg / "defenders" / baseline
    doc = example(ws)
    original = doc["attempts"][0]
    doc["attempts"] = [original]
    revision = original["expected"]["code_commit"]
    controlled_bytes = subprocess.check_output(
        ["git", "show", revision + ":configs/defenders/" + baseline], cwd=ws.repo_root
    )
    selected = yaml.safe_load(controlled_bytes)
    expected_hash = hashlib.sha256(
        json.dumps(selected, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
            "utf8"
        )
    ).hexdigest()
    inputs = validate_diagnostic_configuration_files(
        ws.repo_root,
        scenario_file=scenario,
        defender_file=baseline,
        metric_file=BURDEN_METRIC_FILE,
    )
    script = yaml.safe_load((cfg / "scenarios" / scenario).read_bytes())
    original["expected"].update(
        scenario=script["name"],
        condition=selected["name"],
        config_sha256=inputs["config_hash"],
        events_sha256=canonical_sha256(script["events"]),
        seed_registry_sha256=inputs["seed_registry_hash"],
    )
    switches = [
        "--metrics",
        str(cfg / "metrics" / BURDEN_METRIC_FILE),
        "--scenario",
        str(cfg / "scenarios" / scenario),
        "--policy",
        str(cfg / "policies" / policy_file_for_scenario(scenario)),
        "--baseline",
        str(definition),
        "--invocation-id",
        original["invocation_id"],
    ]
    foreign = next(f for f in DIAGNOSTIC_BASELINE_FILES if f != baseline)
    original["expected"]["condition"] = yaml.safe_load((cfg / "defenders" / foreign).read_bytes())[
        "name"
    ]
    path = ws.root / "condition-definition.json"
    path.write_bytes(canonical_json_bytes(doc))
    wrong = ["--plan", str(path), "--plan-sha256", canonical_sha256(doc)]
    command("diagnostic", *wrong, *switches, code=2)
    assert not (ws.root / "var/invocations" / original["invocation_id"]).exists()
    assert command("metrics", *wrong)["attempts"][0]["metrics"] is None
    original["expected"]["condition"] = selected["name"]
    path.write_bytes(canonical_json_bytes(doc))
    bound = ["--plan", str(path), "--plan-sha256", canonical_sha256(doc)]
    run = Path(command("diagnostic", *bound, *switches)["run_dir"])
    report = command("verify", str(run), "--show-episode-provenance")
    assert report["valid"] and not report["reportable"]
    provenance = report["episode_provenance"]
    assert provenance["condition"] == {
        "name": selected["name"],
        "schema_version": selected["schema_version"],
        "sha256": expected_hash,
    }
    manifest = json.loads((run / "manifest.json").read_bytes())
    assert manifest["code_commit"] == revision == provenance["code_commit"]
    assert (
        manifest["baseline_definition_hash"]
        == manifest["configuration_hashes"]["baseline_definition"]
        == expected_hash
    )
    assert (
        json.loads((run / "canonical_config.json").read_bytes())["baseline_definition"] == selected
    )
    (slot,) = command("metrics", *bound)["attempts"]
    assert slot["status"] == "COMPLETED" and slot["run_id"] == run.name
