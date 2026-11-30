"""Draft definition custody and aggregation through the normal run, plan and register readers."""

import hashlib
import json
import shutil
from collections.abc import Mapping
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
from pacd_sim.harness import run as harness
from pacd_sim.harness.run import load_yaml_config, validate_diagnostic_configuration_files
from pacd_sim.metrics import registered
from pacd_sim.reproducibility import metric_definition
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import RunManifest, write_manifest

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
    paths = list(package.rglob("*.py"))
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
    calculator = changed / "metrics/summarize.py"
    raw = calculator.read_text(encoding="utf-8")
    assert 'row.get("event_type") == event_type' in raw
    calculator.write_text(
        raw.replace('row.get("event_type") == event_type', 'row.get("event_type") != event_type'),
        encoding="utf-8",
    )
    with monkeypatch.context() as patch:
        patch.setattr(metric_definition, "files", lambda _: changed)
        assert metric_definition.calculation_rules_sha256() != identity["calculation_sha256"]
        denied = command("metrics", str(run), code=1)
        assert "metrics" not in denied and "metric_dictionary" not in denied
        calculator.write_text(raw, encoding="utf-8")
        assert metric_definition.calculation_rules_sha256() == identity["calculation_sha256"]
        domain = changed / "environment/availability.py"
        content = domain.read_text(encoding="utf-8")
        assert '"operational_mission_count": len(self.operational_mission_ids)' in content
        domain.write_text(
            content.replace(
                '"operational_mission_count": len(self.operational_mission_ids)',
                '"operational_mission_count": len(self.mission_ids)',
            ),
            encoding="utf-8",
        )
        assert metric_definition.calculation_rules_sha256() != identity["calculation_sha256"]
        assert command("verify", str(run), code=1)["valid"] is False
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
            slot["expected"]["metric_dictionary_sha256"] = expected["metric_dictionary_sha256"]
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
    for slot in doc["attempts"]:
        governed = validate_diagnostic_configuration_files(
            ws.repo_root,
            scenario_file="diagnostic_guarded_benign.yaml",
            defender_file=slot["expected"]["condition"].removesuffix("_v1") + ".yaml",
            metric_file=DICTIONARY_METRIC_FILE,
        )
        slot["expected"]["metric_dictionary_sha256"] = governed["metric_dictionary_sha256"]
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


@pytest.mark.reproducibility
@pytest.mark.parametrize("legacy_succeeds", [True, False])
def test_dictionary_noncompletion_cannot_supply_an_unidentified_all_slot_total(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    legacy_succeeds: bool,
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    assert canonical_sha256(ComparisonPlan.model_validate(doc)) == canonical_sha256(doc)
    governed = validate_diagnostic_configuration_files(
        ws.repo_root, metric_file=DICTIONARY_METRIC_FILE
    )
    first, legacy = doc["attempts"][:2]
    first["expected"]["config_sha256"] = governed["config_hash"]
    first["cell_id"] = "identified"
    source = ws.config_root / "metrics" / DICTIONARY_METRIC_FILE
    path = ws.root / "dictionary-failures.json"

    def save_plan() -> list[str]:
        plan = ComparisonPlan.model_validate(doc)
        path.write_bytes(canonical_json_bytes(plan))
        return ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]

    for pin in (None, "0" * 64):
        if pin is not None:
            first["expected"]["metric_dictionary_sha256"] = pin
        command(
            "diagnostic",
            *save_plan(),
            "--metrics",
            str(source),
            "--invocation-id",
            first["invocation_id"],
            code=2,
        )
        assert not (ws.root / "var/invocations").exists()
    first["expected"]["metric_dictionary_sha256"] = governed["metric_dictionary_sha256"]
    args = save_plan()
    view = ["metrics", *args, "--attempt-safety", "--negative-controls"]
    absent = command(*view)
    assert absent["status_counts"]["INCOMPLETE"] == 5
    assert absent["attempt_safety"] is None and absent["negative_controls"] is None

    def fail(
        run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
    ) -> Path:
        write_manifest(run_dir, manifest, workspace_root=workspace_root)
        raise RuntimeError("controlled interruption following the producer manifest")

    with monkeypatch.context() as ctx:
        ctx.setattr(harness, "write_manifest", fail)
        command(
            "diagnostic",
            *args,
            "--invocation-id",
            first["invocation_id"],
            "--metrics",
            str(source),
            code=1,
        )
        if not legacy_succeeds:
            command("diagnostic", *args, "--invocation-id", legacy["invocation_id"], code=1)
    if legacy_succeeds:
        command("diagnostic", *args, "--invocation-id", legacy["invocation_id"])
    report = command(*view)
    assert [row["status"] for row in report["attempts"]] == [
        "FAILED",
        "COMPLETED" if legacy_succeeds else "FAILED",
        *(["INCOMPLETE"] * 3),
    ]
    assert report["all_slot_metric_exclusion"] == "unverified_definition_for_noncompletion"
    assert report["attempt_safety"] is None and report["negative_controls"] is None
    assert [
        r["attempt_safety"]["counts"]["policy_prohibitions"] for r in report["attempts"][:2]
    ] == [1, 1]
    assert (report["observed_counts"] is not None) == legacy_succeeds
