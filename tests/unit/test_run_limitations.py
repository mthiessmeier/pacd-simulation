"""Explicit opt-in and run-bound manifest wire contracts for MD-109."""

import json

import pytest
from conftest import CONFIG_ROOT, DiagnosticRuns
from pydantic import ValidationError

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import RunLimitations, RunManifest


def test_legacy_configuration_and_manifest_keep_exact_wire(diagnostic_runs: DiagnosticRuns) -> None:
    scenario = load_yaml_config(CONFIG_ROOT / "scenarios/diagnostic_identity_smoke.yaml")
    typed = ScenarioConfig.model_validate(scenario)
    assert canonical_json_bytes(typed) == canonical_json_bytes(scenario)
    invalid_profiles: tuple[object, ...] = (None, "future_profile", {}, [])
    for invalid in invalid_profiles:
        with pytest.raises(ValidationError):
            ScenarioConfig.model_validate(scenario | {"limitations_profile": invalid})
    raw = diagnostic_runs.same_seed_a.manifest_path.read_bytes()
    manifest = RunManifest.model_validate_json(raw)
    assert manifest.limitations is None
    assert canonical_json_bytes(manifest) == raw
    assert canonical_json_bytes(RunManifest.model_validate(manifest)) == raw


def test_limitations_bind_the_parent_run_and_config(diagnostic_runs: DiagnosticRuns) -> None:
    wire = json.loads(diagnostic_runs.same_seed_a.manifest_path.read_bytes())
    limits = RunLimitations.for_run(wire["run_id"], wire["config_hash_start"], guarded=False)
    record = limits.model_dump()
    assert RunManifest.model_validate(wire | {"limitations": record}).limitations == limits
    for invalid in (
        None,
        record | {"run_id": "another-run"},
        record | {"config_hash": "0" * 64},
        record | {"model": "empirical"},
        record | {"extra": True},
        {key: value for key, value in record.items() if key != "missingness"},
    ):
        with pytest.raises(ValidationError):
            RunManifest.model_validate(wire | {"limitations": invalid})


@pytest.mark.parametrize("guarded", [False, True])
@pytest.mark.parametrize("field", ["fixture", "model", "missingness"])
def test_limitation_categories_cannot_be_mixed(
    diagnostic_runs: DiagnosticRuns, guarded: bool, field: str
) -> None:
    wire = json.loads(diagnostic_runs.same_seed_a.manifest_path.read_bytes())
    args = wire["run_id"], wire["config_hash_start"]
    target = RunLimitations.for_run(*args, guarded=guarded)
    other = RunLimitations.for_run(*args, guarded=not guarded).model_dump()
    change = {field: other[field]}
    for mixed in (target.model_dump() | change, target.model_copy(update=change)):
        with pytest.raises(ValidationError, match="limitation categories"):
            RunManifest.model_validate(wire | {"limitations": mixed})
    parent = RunManifest.model_validate(wire | {"limitations": target})
    assert RunManifest.model_validate(parent).limitations == target
    copied_parent = parent.model_copy(update={"limitations": target.model_copy(update=change)})
    with pytest.raises(ValidationError, match="limitation categories"):
        RunManifest.model_validate(copied_parent)
    with pytest.raises(ValidationError, match="typed record"):
        RunManifest.model_validate(parent.model_copy(update={"limitations": change}))
