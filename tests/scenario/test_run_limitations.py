"""Recover run limitations only from verified opt-in diagnostics."""

import json
from pathlib import Path

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import LIMITATIONS_IDENTITY_FILE, LIMITATIONS_MISSION_FILE
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import sha256_file

from .test_approval_burden import Command


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("scenario", "defender", "fixture", "model", "missingness"),
    [
        (
            LIMITATIONS_IDENTITY_FILE,
            "diagnostic_baseline.yaml",
            "scripted_identity",
            "synthetic_identity_state_only",
            "mission_availability_unobserved",
        ),
        (
            LIMITATIONS_MISSION_FILE,
            "static_review.yaml",
            "guarded_dependency",
            "binary_dependency_availability_only",
            "outside_guarded_horizon_unobserved",
        ),
    ],
)
def test_public_limitations_and_tampering(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    defender: str,
    fixture: str,
    model: str,
    missingness: str,
) -> None:
    config = isolated_workspace.config_root
    run = command(
        "diagnostic",
        "--scenario",
        str(config / "scenarios" / scenario),
        "--baseline",
        str(config / "defenders" / defender),
    )
    directory = Path(run["run_dir"])
    expected = dict(
        profile="diagnostic_v1",
        run_id=run["run_id"],
        config_hash=run["config_hash"],
        fixture=fixture,
        verification="local_cooperative_binding_only",
        model=model,
        missingness=missingness,
    )
    assert command("verify", str(directory))["limitations"] == expected
    manifest_path = directory / "manifest.json"
    honest = json.loads(manifest_path.read_bytes())
    assert honest["limitations"] == expected
    only_legacy = {key: value for key, value in honest.items() if key != "limitations"}
    for change in (
        only_legacy,
        honest | {"limitations": expected | {"model": "future"}},
        honest | {"limitations": expected | {"missingness": None}},
        honest | {"limitations": expected | {"fixture": "different"}},
        honest | {"limitations": expected | {"run_id": "another-run"}},
        honest | {"limitations": expected | {"config_hash": "0" * 64}},
    ):
        manifest_path.write_bytes(canonical_json_bytes(change))
        checksums = directory / "SHA256SUMS.txt"
        lines = checksums.read_text(encoding="utf-8").splitlines()
        checksums.write_text(
            "\n".join(
                f"{sha256_file(manifest_path)}  manifest.json"
                if line.endswith("  manifest.json")
                else line
                for line in lines
            )
            + "\n",
            encoding="utf-8",
        )
        invalid = command("verify", str(directory), code=1)
        assert not invalid["semantic_content_valid"]
        assert "limitations" not in invalid
        assert any("limitations" in error for error in invalid["errors"])


@pytest.mark.negative
@pytest.mark.parametrize(
    "change",
    [
        {"limitations_profile": None},
        {"availability_model": "required_dependencies_v1"},
        {"name": "diagnostic_identity_smoke"},
    ],
)
def test_incompatible_limitation_fixture_fails_preflight(
    isolated_workspace: IsolatedWorkspace, change: dict[str, object]
) -> None:
    path = isolated_workspace.config_root / "scenarios" / LIMITATIONS_IDENTITY_FILE
    path.write_bytes(canonical_json_bytes(harness.load_yaml_config(path) | change))
    with pytest.raises(harness.ConfigurationError, match="limitations"):
        harness.validate_diagnostic_configuration_files(
            isolated_workspace.repo_root, scenario_file=path.name
        )
