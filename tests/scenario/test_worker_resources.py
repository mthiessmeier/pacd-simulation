"""Receipt-backed observational CPU, memory and proposal accounting."""

import json
import sys
import time
from itertools import count
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from pydantic import ValidationError

from pacd_sim.constants import MATCHED_REVIEW_FILES, RESOURCE_METRIC_FILE
from pacd_sim.harness import resources as resource_sampler
from pacd_sim.harness.resources import process_peak
from pacd_sim.harness.run import (
    ConfigurationError,
    _validate_metric_source,
    load_yaml_config,
    validate_diagnostic_configuration_files,
)
from pacd_sim.metrics.worker_resources import WorkerResources, verified_worker_resources
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import RunManifest

from .test_approval_burden import Command


def _args(ws: IsolatedWorkspace, condition: str, metric: str = RESOURCE_METRIC_FILE) -> list[str]:
    return [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios/diagnostic_guarded_benign.yaml"),
        "--baseline",
        str(ws.config_root / "defenders" / condition),
        "--metrics",
        str(ws.config_root / "metrics" / metric),
    ]


@pytest.mark.scenario
@pytest.mark.parametrize("condition", MATCHED_REVIEW_FILES)
def test_worker_resource_measurements_bind_exact_verified_decisions(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    condition: str,
) -> None:
    clock = count(100, 10)
    monkeypatch.setattr(time, "process_time_ns", lambda: next(clock))
    result = command(*_args(isolated_workspace, condition))
    run = Path(result["run_dir"])
    report = command("metrics", str(run))
    record = report["metrics"]["worker_resources"]
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    decisions = [r for r in rows if r["event_type"] == "baseline_decision"]
    assert decisions and record["episode_cpu_ns"] == (2 * len(decisions) + 1) * 10
    assert record["decisions"] == [
        {"sequence": r["sequence"], "row_sha256": canonical_sha256(r), "cpu_ns": 10}
        for r in decisions
    ]
    assert record["scope"] == "shared_test_process" and record["peak_resident_bytes"] is None
    assert record["peak_method"] == "unavailable_shared_process"
    assert record["planning_budget"]["governed_submission_ordinal"] == 3
    assert record["planning_budget"]["decision_cpu_quota_ns"] is None
    ballots = [json.loads(r["payload_json"])["specialist_review"] for r in decisions]
    assert record["offered_proposals"] == sum(
        len(ballot["offered_action_ids"]) for ballot in ballots
    )
    assert (
        record["observed_submission_opportunities"] == sum(b["opportunity"] for b in ballots) == 1
    )
    assert record["run_id"] == run.name and record["config_sha256"] == result["config_hash"]
    enrollment = validate_diagnostic_configuration_files(
        isolated_workspace.repo_root,
        scenario_file="diagnostic_guarded_benign.yaml",
        defender_file=condition,
        metric_file=RESOURCE_METRIC_FILE,
    )
    assert enrollment["config_hash"] == result["config_hash"]
    assert canonical_sha256(report["metrics"]) == report["metrics_sha256"]
    assert command("metrics", str(run)) == report
    manifest = json.loads((run / "manifest.json").read_bytes())
    sample = manifest["worker_resources"]
    assert sample["condition"] == record["condition"]
    parent = RunManifest.model_validate(manifest)
    resource = parent.worker_resources
    assert resource is not None and RunManifest.model_validate(parent) == parent
    for unchecked in (
        sample,
        resource.model_copy(update={"decisions": list(resource.decisions)}),
        resource.model_copy(update={"decisions": tuple(dict(d) for d in resource.decisions)}),
    ):
        with pytest.raises(ValidationError, match="typed record|validated types"):
            RunManifest.model_validate(parent.model_copy(update={"worker_resources": unchecked}))
    for changed in (
        sample | {"run_id": "unknown"},
        sample | {"config_sha256": "1" * 64},
        sample | {"decisions": sample["decisions"][:-1]},
        sample
        | {
            "decisions": [
                sample["decisions"][0] | {"row_sha256": "a" * 64},
                *sample["decisions"][1:],
            ]
        },
        sample | {"peak_resident_bytes": 1},
    ):
        with pytest.raises(ValueError):
            verified_worker_resources(
                changed,
                tuple(rows),
                run_id=run.name,
                config_hash=result["config_hash"],
                condition=record["condition"],
                os_class=manifest["os_class"],
            )
    with pytest.raises(ValidationError):
        WorkerResources.model_validate(sample | {"episode_cpu_ns": 1})
    with pytest.raises(ValidationError):
        WorkerResources.model_validate(sample | {"decisions": list(reversed(sample["decisions"]))})


@pytest.mark.reproducibility
def test_manifest_measurements_are_authenticated_without_changing_raw_semantics(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    runs = [Path(command(*_args(ws, "review_independent.yaml"))["run_dir"]) for _ in range(2)]
    manifests = [json.loads((run / "manifest.json").read_bytes()) for run in runs]
    assert manifests[0]["raw_semantic_hash"] == manifests[1]["raw_semantic_hash"]
    assert manifests[0]["summary_semantic_hash"] == manifests[1]["summary_semantic_hash"]
    assert manifests[0]["worker_resources"]["run_id"] != manifests[1]["worker_resources"]["run_id"]
    # A plausible clock value is observational. Only a valid receipt can release it.
    manifest = manifests[0]
    manifest["worker_resources"]["episode_cpu_ns"] += 10
    (runs[0] / "manifest.json").write_bytes(canonical_json_bytes(manifest))
    invalid = command("metrics", str(runs[0]), code=1)
    assert not invalid["execution_identity_assured"] and "metrics" not in invalid
    manifest["worker_resources"]["decisions"][0]["row_sha256"] = "f" * 64
    (runs[0] / "manifest.json").write_bytes(canonical_json_bytes(manifest))
    contradictory = command("verify", str(runs[0]), code=1)
    assert not contradictory["semantic_content_valid"]
    assert any("exact decision row" in reason for reason in contradictory["errors"])


def test_no_capture_without_governed_profile_or_matched_condition(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    old = Path(command(*_args(ws, "review_independent.yaml", "diagnostic_metrics.yaml"))["run_dir"])
    assert "worker_resources" not in json.loads((old / "manifest.json").read_bytes())
    assert "worker_resources" not in command("metrics", str(old))["metrics"]
    args = ["diagnostic", "--metrics", str(ws.config_root / "metrics" / RESOURCE_METRIC_FILE)]
    command(*args, code=2)
    assert process_peak(False) == ("unavailable_shared_process", None)
    metric_path = ws.config_root / "metrics" / RESOURCE_METRIC_FILE
    source = load_yaml_config(metric_path)
    for path, data in (
        (metric_path.with_name("alias.yaml"), source),
        (metric_path, {k: v for k, v in source.items() if k != "resource_profile"}),
    ):
        with pytest.raises(ConfigurationError):
            _validate_metric_source(ws.repo_root, path, data)


def test_kernel_peak_has_declared_units_and_failed_queries_stay_unobserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if sys.platform in ("linux", "darwin", "win32"):
        expected = {
            "win32": "windows_peak_working_set",
            "linux": "linux_ru_maxrss_kib",
            "darwin": "darwin_ru_maxrss_bytes",
        }
        method, peak = process_peak(True)
        assert method == expected[sys.platform] and peak is not None and peak > 0
    if sys.platform == "win32":

        def unavailable() -> int:
            raise OSError("current process query failed")

        monkeypatch.setattr(resource_sampler, "_windows_peak_working_set", unavailable)
        assert process_peak(True) == ("unavailable_read_error", None)
