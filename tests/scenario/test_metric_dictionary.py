"""Draft definition custody and aggregation through the normal run, plan and register readers."""

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT, IsolatedWorkspace
from pydantic import ValidationError
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.configuration import MetricConfig
from pacd_sim.constants import DICTIONARY_METRIC_FILE
from pacd_sim.harness.run import load_yaml_config, validate_diagnostic_configuration_files
from pacd_sim.metrics import registered
from pacd_sim.reproducibility import metric_definition
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import RunManifest

from .test_approval_burden import Command
from .test_comparison_plan import example
from .test_paired_coordination import launch, paired_plan


@pytest.mark.reproducibility
def test_verified_dictionary_binds_original_source_and_actual_rules(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    source = ws.config_root / "metrics" / DICTIONARY_METRIC_FILE
    config = load_yaml_config(source)
    result = command("diagnostic", "--metrics", str(source))
    run = Path(result["run_dir"])
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    identity = manifest["metric_dictionary"]
    assert manifest["reportable"] is False
    assert identity["document_id"] == "PACD-SIM-METRICS-001"
    assert identity["version"] == "0.1" and identity["status"] == "draft_not_frozen"
    assert (
        identity["source_sha256"]
        == "50d98c1e1606183e9fd855ccd3a8d3d7a050ab93ea03a6485e7b3ade62f92385"
    )
    assert (
        identity["metric_input_sha256"]
        == manifest["metric_definition_hash"]
        == canonical_sha256(config)
    )
    package = REPO_ROOT / "src/pacd_sim"
    paths = [*package.glob("metrics/*.py"), *package.glob("reproducibility/*.py")]
    paths.extend(
        package / n for n in ("comparison.py", "configuration.py", "constants.py", "schema.py")
    )
    sources = {
        p.relative_to(package).as_posix(): hashlib.sha256(
            p.read_text(encoding="utf-8").encode()
        ).hexdigest()
        for p in paths
    }
    assert identity["calculation_sha256"] == canonical_sha256(sources)
    for entry in ("metrics", "verify"):
        observed = command(entry, str(run))
        assert observed["metric_dictionary"] == identity
        assert observed["metric_dictionary_sha256"] == canonical_sha256(identity)
    model = RunManifest.model_validate(manifest)
    with pytest.raises(ValidationError):
        RunManifest.model_validate(model.model_copy(update={"metric_dictionary": identity}))
    ref = MetricConfig.model_validate(config).metric_dictionary
    assert ref is not None
    for bad in (None, ref.model_dump() | {"status": "frozen"}):
        with pytest.raises(ValidationError):
            MetricConfig.model_validate(config | {"metric_dictionary": bad})
    # A fresh implementation with a changed calculation must reject an old declaration,
    # even when a caller keeps the draft version, metric input and original receipt.
    changed = ws.root / "changed-calculations"
    shutil.copytree(package, changed, ignore=shutil.ignore_patterns("__pycache__"))
    for name in sources:
        raw = (package / name).read_text(encoding="utf-8")
        if name == "metrics/summarize.py":
            assert 'row.get("event_type") == event_type' in raw
            raw = raw.replace(
                'row.get("event_type") == event_type', 'row.get("event_type") != event_type'
            )
        (changed / name).write_text(raw, encoding="utf-8")
    with monkeypatch.context() as patch:
        patch.setattr(metric_definition, "files", lambda _: changed)
        assert metric_definition.calculation_rules_sha256() != identity["calculation_sha256"]
        denied = command("metrics", str(run), code=1)
        assert "metrics" not in denied and "metric_dictionary" not in denied
    for field in ("source_sha256", "calculation_sha256", "metric_input_sha256"):
        manifest_path.write_bytes(
            canonical_json_bytes(manifest | {"metric_dictionary": identity | {field: "1" * 64}})
        )
        _refresh_integrity_closure(run, ())
        denied = command("verify", str(run), code=1)
        assert denied["status"] == "INVALID" and "metric_dictionary" not in denied


@pytest.mark.scenario
@pytest.mark.parametrize("legacy_member", [False, True])
def test_dictionary_aggregation_preserves_slots_and_legacy_wire(
    isolated_workspace: IsolatedWorkspace, command: Command, legacy_member: bool
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    attempts = doc["attempts"][:2]
    doc["attempts"] = attempts
    source = ws.config_root / "metrics" / DICTIONARY_METRIC_FILE
    expected = validate_diagnostic_configuration_files(ws.repo_root, metric_file=source.name)
    for i, slot in enumerate(attempts):
        if i == 0 or not legacy_member:
            slot["expected"]["config_sha256"] = expected["config_hash"]
            slot["cell_id"] = "dictionary"
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "var/tmp/metric-dictionary-plan.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json_bytes(plan))
    pin = canonical_sha256(plan)
    for i, slot in enumerate(attempts):
        args = ["--metrics", str(source)] if i == 0 or not legacy_member else []
        command(
            "diagnostic",
            "--invocation-id",
            slot["invocation_id"],
            "--plan",
            str(path),
            "--plan-sha256",
            pin,
            *args,
        )
    loose = path.with_name("loose.json")
    loose.write_bytes(
        canonical_json_bytes(
            {
                "format": "pacd-attempt-register-v1",
                "attempts": [
                    {k: a[k] for k in ("attempt_id", "invocation_id", "seed")} for a in attempts
                ],
            }
        )
    )
    for opts in (
        ["--register", str(loose)],
        [
            "--plan",
            str(path),
            "--plan-sha256",
            pin,
            "--fairness-modes",
            "--negative-controls",
            "--attempt-safety",
        ],
    ):
        report = command("metrics", *opts)
        assert report["status_counts"]["COMPLETED"] == len(report["attempts"]) == 2
        assert all(row["metrics"] is not None for row in report["attempts"])
        assert report["report_sha256"] == canonical_sha256(
            {k: v for k, v in report.items() if k != "report_sha256"}
        )
        if legacy_member:
            assert (
                report["metric_definition_aggregation"]["status"]
                == "withheld_incompatible_definitions"
            )
            assert "metric_dictionary_sha256" not in report["attempts"][1]
            assert (
                report["observed_counts"] is None and report["observed_escalation_fraction"] is None
            )
            if opts[0] == "--plan":
                assert all(
                    report[k] is None
                    for k in ("fairness_modes", "negative_controls", "attempt_safety")
                )
        else:
            assert report["metric_definition_aggregation"]["status"] == "matched"
            assert (
                report["attempts"][0]["metric_dictionary_sha256"]
                == report["attempts"][1]["metric_dictionary_sha256"]
            )
            assert report["observed_counts"]["candidate_action_count"] == sum(
                row["metrics"]["counts"]["candidate_action_count"] for row in report["attempts"]
            )


def test_mixed_verified_identities_withhold_paired_and_all_slot_aggregates(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws, DICTIONARY_METRIC_FILE)
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "var/tmp/dictionary-pairs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json_bytes(plan))
    pin = canonical_sha256(plan)
    for attempt in doc["attempts"][:2]:
        launch(ws, command, path, pin, attempt, metric_file=DICTIONARY_METRIC_FILE)
    args = [
        "metrics",
        "--plan",
        str(path),
        "--plan-sha256",
        pin,
        "--fairness-modes",
        "--attempt-safety",
        "--negative-controls",
    ]
    matched = command(*args)
    assert matched["fairness_modes"]["eligible_controlled_pairs"] == 1
    assert matched["all_slot_metric_exclusion"] == "unverified_definition_for_noncompletion"
    assert matched["attempt_safety"] is None and matched["negative_controls"] is None
    # Present the aggregator with a second verified calculation identity at its receipt-reader
    # boundary. The earlier test independently challenges the actual source digest computation.
    original = registered._observe

    def alternative(attempt: Any, *args: Any, **kwargs: Any) -> registered.Outcome:
        result = original(attempt, *args, **kwargs)
        if attempt.attempt_id == "a2":
            assert result.status == "COMPLETED" and result.metric_dictionary_sha256
            return replace(result, metric_dictionary_sha256="a" * 64)
        return result

    monkeypatch.setattr(registered, "_observe", alternative)
    mixed = command(*args)
    assert mixed["status_counts"] == matched["status_counts"]
    assert [r["metrics"] for r in mixed["attempts"]] == [r["metrics"] for r in matched["attempts"]]
    assert mixed["metric_definition_aggregation"]["status"] == "withheld_incompatible_definitions"
    for key in (
        "observed_counts",
        "observed_escalation_fraction",
        "paired_coordination",
        "fairness_modes",
        "attempt_safety",
        "negative_controls",
    ):
        assert mixed[key] is None
