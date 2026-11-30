"""Original draft identity, compatibility and fail-closed charter-specific provenance."""

import json
from pathlib import Path

import pytest
from conftest import IsolatedWorkspace
from pydantic import ValidationError
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.configuration import MetricConfig
from pacd_sim.constants import ATTRIBUTED_METRIC_FILE, CHARTER_METRIC_FILE
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import RunManifest

from .test_approval_burden import Command


@pytest.mark.reproducibility
def test_original_draft_is_bound_only_for_enrolled_metric(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    args = ["diagnostic", "--metrics"]
    prior = command(*args, str(ws.config_root / "metrics" / ATTRIBUTED_METRIC_FILE))
    run = Path(prior["run_dir"])
    ordinary = json.loads((run / "manifest.json").read_bytes())
    assert "experimental_charter" not in ordinary
    path = ws.config_root / "metrics" / CHARTER_METRIC_FILE
    config = harness.load_yaml_config(path)
    result = command(*args, str(path))
    directory = Path(result["run_dir"])
    manifest = json.loads((directory / "manifest.json").read_bytes())
    charter = manifest["experimental_charter"]
    assert (
        charter
        == {
            "document_id": "PACD-TR001-CHARTER-001",
            "version": "0.1",
            "status": "draft_for_phase_2_implementation",
            "source_sha256": "cadf451d12594359d5aee816cb788a83f21c4a59dbcb15f408dfe5ed0a8b08dc",
        }
        == config["experimental_charter"]
    )
    assert result["config_hash"] != prior["config_hash"]
    assert (
        manifest["reportable"] is False
        and manifest["evidence_label"] == "NON_REPORTABLE_DIAGNOSTIC"
    )
    assert manifest["protocol_version"] == ordinary["protocol_version"]
    assert command("verify", str(directory))["semantic_content_valid"]
    assert command("metrics", str(directory))["status"] == "VERIFIED"
    model = RunManifest.model_validate(manifest)
    assert model.experimental_charter is not None
    # Unchecked parent copies can carry the correct values in a mutable dictionary.
    # Revalidating that mapping temporarily would leave the original parent mutable.
    with pytest.raises(ValidationError):
        RunManifest.model_validate(model.model_copy(update={"experimental_charter": dict(charter)}))
    metric = MetricConfig.model_validate(config)
    with pytest.raises(ValidationError):
        MetricConfig.model_validate(
            metric.model_copy(update={"experimental_charter": dict(charter)})
        )
    for field, wrong in (
        ("status", "frozen"),
        ("version", "1.0"),
        ("source_sha256", "9" * 64),
        ("document_id", "other"),
    ):
        bad = charter | {field: wrong}
        with pytest.raises(ValidationError):
            MetricConfig.model_validate(config | {"experimental_charter": bad})
        with pytest.raises(ValidationError):
            RunManifest.model_validate(
                model.model_copy(
                    update={
                        "experimental_charter": model.experimental_charter.model_copy(
                            update={field: wrong}
                        )
                    }
                )
            )
        (directory / "manifest.json").write_bytes(
            canonical_json_bytes(manifest | {"experimental_charter": bad})
        )
        _refresh_integrity_closure(directory, ())
        denied = command("verify", str(directory), code=1)
        assert not denied["semantic_content_valid"]
    invalid_references: tuple[object, ...] = (None, {})
    for value in invalid_references:
        with pytest.raises(ValidationError):
            RunManifest.model_validate(manifest | {"experimental_charter": value})
    (directory / "manifest.json").write_bytes(
        canonical_json_bytes({k: v for k, v in manifest.items() if k != "experimental_charter"})
    )
    _refresh_integrity_closure(directory, ())
    assert not command("verify", str(directory), code=1)["semantic_content_valid"]
    (run / "manifest.json").write_bytes(
        canonical_json_bytes(ordinary | {"experimental_charter": charter})
    )
    _refresh_integrity_closure(run, ())
    assert not command("verify", str(run), code=1)["semantic_content_valid"]


@pytest.mark.negative
def test_undeclared_fixture_and_missing_charter_fail_preflight(
    isolated_workspace: IsolatedWorkspace,
) -> None:
    ws = isolated_workspace
    metrics = ws.config_root / "metrics"
    fixture = metrics / CHARTER_METRIC_FILE
    content = harness.load_yaml_config(fixture)
    with pytest.raises(ValidationError):
        MetricConfig.model_validate(content | {"experimental_charter": None})
    (metrics / ATTRIBUTED_METRIC_FILE).write_bytes(canonical_json_bytes(content))
    with pytest.raises(harness.ConfigurationError, match="charter"):
        harness.validate_diagnostic_configuration_files(
            ws.repo_root, metric_file=ATTRIBUTED_METRIC_FILE
        )
    fixture.write_bytes(
        canonical_json_bytes({k: v for k, v in content.items() if k != "experimental_charter"})
    )
    with pytest.raises(harness.ConfigurationError, match="charter"):
        harness.validate_diagnostic_configuration_files(
            ws.repo_root, metric_file=CHARTER_METRIC_FILE
        )
