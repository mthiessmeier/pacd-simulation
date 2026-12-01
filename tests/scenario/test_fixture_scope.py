"""Run-specific limits are derived from the actual selected models and verified raw observations."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.constants import (
    PASSIVE_SOURCE_FILES,
    PROFILE_BELIEFS_FILE,
    SCOPE_METRIC_FILE,
    SERVICE_INTERRUPTION_FILE,
    policy_file_for_scenario,
)
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import RunManifest

from .test_approval_burden import Command
from .test_comparison_plan import example


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "wrong_count",
        "wrong_configuration",
        "float_count",
        "boolean_model",
        "missing_scope",
        "missing_raw",
        "missing_config",
    ],
)
def test_parent_denies_scope_before_receipt(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    ws = isolated_workspace
    worker = harness._run_diagnostic_worker
    invocation = "3" * 32

    def damaged(*args: Any, **kwargs: Any) -> harness.RunResult:
        result = worker(*args, **kwargs)
        root = result.run_dir
        if fault in ("missing_raw", "missing_config"):
            path = root / (
                "raw/events.parquet" if fault == "missing_raw" else "canonical_config.json"
            )
            path.rename(path.with_suffix(".interrupted"))
        else:
            path = root / "manifest.json"
            manifest = json.loads(path.read_bytes())
            if fault == "wrong_configuration":
                manifest["config_hash_start"] = "b" * 64
            elif fault == "missing_scope":
                del manifest["fixture_scope"]
            elif fault == "boolean_model":
                manifest["fixture_scope"]["sensing_profile_model"] = 0
            elif fault == "float_count":
                manifest["fixture_scope"]["observed_readings"] = float(
                    manifest["fixture_scope"]["observed_readings"]
                )
            else:
                manifest["fixture_scope"]["observed_readings"] += 1
            path.write_bytes(canonical_json_bytes(manifest))
            _refresh_integrity_closure(root, ())
        return result

    monkeypatch.setattr(harness, "_run_diagnostic_worker", damaged)
    result = command(
        "diagnostic",
        "--metrics",
        str(ws.config_root / "metrics" / SCOPE_METRIC_FILE),
        "--invocation-id",
        invocation,
        code=1,
    )
    assert not (ws.root / "var/receipts" / (invocation + ".json")).exists()
    (retained,) = ws.output_root.iterdir()
    if fault in {"wrong_configuration", "wrong_count", "missing_raw", "missing_config"}:
        error = (
            "ParentReplayConfigurationMismatch"
            if fault == "wrong_configuration"
            else "ParentSemanticVerificationFailed"
        )
        assert error in result["reason"]
        assert json.loads((retained / "status.json").read_bytes())["error_type"] == error
        assert json.loads((retained / "manifest.json").read_bytes())["failure_type"] == error
        if fault == "wrong_count":
            assert "fixture limitations" in result["reason"].lower()
    assert "fixture_scope" not in command("verify", str(retained), code=1)


def test_interrupted_and_unused_slots_cannot_supply_completed_fixture_limits(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    slots = doc["attempts"][:3]
    doc.update(
        format="pacd-development-comparison-plan-v3", attempts=slots, failure_audit="raw_prefix_v1"
    )
    cfg = harness.validate_diagnostic_configuration_files(
        ws.repo_root, metric_file=SCOPE_METRIC_FILE
    )
    for item in slots:
        item["expected"]["config_sha256"] = cfg["config_hash"]
    path = ws.root / "fixture-scope.json"
    path.write_bytes(canonical_json_bytes(doc))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(doc)]
    launch = [
        "diagnostic",
        *args,
        "--metrics",
        str(ws.config_root / "metrics" / SCOPE_METRIC_FILE),
        "--invocation-id",
    ]
    command(*launch, slots[0]["invocation_id"])
    with patch.object(
        harness, "summarize_raw_events", side_effect=RuntimeError("interrupt before manifest")
    ):
        command(*launch, slots[1]["invocation_id"], code=1)
    report = command("metrics", *args, "--attempt-safety")
    finished, failed, absent = report["attempts"]
    assert [r["status"] for r in report["attempts"]] == ["COMPLETED", "FAILED", "INCOMPLETE"]
    assert finished["fixture_scope"]["run_id"] == finished["run_id"]
    assert "fixture_scope" not in failed and "fixture_scope" not in absent
    assert failed["attempt_safety"]["observation"] == "reconstructed_raw_prefix"


@pytest.mark.parametrize(
    ("scenario", "baseline"),
    [
        ("diagnostic_identity_smoke.yaml", "diagnostic_baseline.yaml"),
        (SERVICE_INTERRUPTION_FILE, "static_review.yaml"),
        ("diagnostic_sensing_nominal.yaml", "sensing_fixed.yaml"),
        (PROFILE_BELIEFS_FILE, "sensing_contextual.yaml"),
        (PASSIVE_SOURCE_FILES[1], "static_review.yaml"),
    ],
)
def test_fixture_scope_reconstructs_observed_limits(
    scenario: str, baseline: str, isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    cfg = ws.config_root
    result = command(
        "diagnostic",
        "--metrics",
        str(cfg / "metrics" / SCOPE_METRIC_FILE),
        "--scenario",
        str(cfg / "scenarios" / scenario),
        "--baseline",
        str(cfg / "defenders" / baseline),
        "--policy",
        str(cfg / "policies" / policy_file_for_scenario(scenario)),
    )
    root = Path(result["run_dir"])
    source = json.loads((root / "canonical_config.json").read_bytes())
    raw = pq.read_table(root / "raw/events.parquet").to_pylist()
    file = root / "manifest.json"
    manifest = json.loads(file.read_bytes())
    view = command("verify", str(root))
    scope = manifest["fixture_scope"]
    assert (
        view["valid"]
        and view["fixture_scope"] == scope == command("metrics", str(root))["fixture_scope"]
    )
    assert (
        scope["scenario"] == source["scenario"]["name"]
        and scope["condition"] == source["baseline_definition"]["name"]
    )
    assert scope["scenario_sha256"] == canonical_sha256(source["scenario"])
    assert scope["condition_sha256"] == canonical_sha256(source["baseline_definition"])
    assert (
        scope["config_sha256"] == canonical_sha256(source)
        and scope["raw_semantic_sha256"] == view["raw_semantic_hash"]
    )
    assert scope["run_id"] == root.name and scope["terminal_tick"] == raw[-1]["tick"]
    assert scope["observed_readings"] == sum(r["event_type"] == "observation" for r in raw)
    assert scope["sensing_profile_model"] == ("sensing_operator" in source["scenario"])
    assert scope["passive_profile_belief_model"] == ("profile_beliefs" in source["scenario"])
    assert (scope["mission_model"] == "required_dependency_binary_availability") == (
        "availability_model" in source["scenario"]
    )
    assert (scope["review_model"] == "simulated_guarded_review") == (
        "guarded_review" in source["scenario"]
    )
    assert (scope["observation_basis"] == "bounded_synthetic_source_opportunities") == (
        "observation_sources" in source["scenario"]
    )
    assert (
        scope["empirical_calibration"] == "unavailable"
        and scope["beyond_episode_horizon"] == "unobserved"
    )
    parent = RunManifest.model_validate(manifest)
    with pytest.raises(ValueError):
        RunManifest.model_validate(parent.model_copy(update={"fixture_scope": scope}))
    if scenario == "diagnostic_identity_smoke.yaml":
        for altered in (
            {"terminal_tick": scope["terminal_tick"] + 1},
            {"observed_readings": scope["observed_readings"] + 1},
            {"mission_model": "required_dependency_binary_availability"},
            {"condition_sha256": "a" * 64},
            {"verification": "third_party_attested"},
            {"run_id": "another-run"},
        ):
            file.write_bytes(canonical_json_bytes(manifest | {"fixture_scope": scope | altered}))
            _refresh_integrity_closure(root, ())
            withheld = command("verify", str(root), code=1)
            assert not withheld["valid"] and "fixture_scope" not in withheld
        file.write_bytes(
            canonical_json_bytes({k: v for k, v in manifest.items() if k != "fixture_scope"})
        )
        _refresh_integrity_closure(root, ())
        assert "fixture_scope" not in command("metrics", str(root), code=1)
