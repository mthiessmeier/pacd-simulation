"""The same public numeric seed can be allocated for different governed development uses."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace
from pydantic import ValidationError
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import RunManifest, write_manifest

from .test_approval_burden import Command
from .test_comparison_plan import example


@pytest.mark.reproducibility
def test_shared_numeric_seed_cannot_substitute_between_governed_allocations(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    slots = doc["attempts"][:3]
    doc["attempts"] = slots
    doc["format"] = "pacd-development-comparison-plan-v3"
    names = ["diagnostic_debug_seeds.json", "diagnostic_calibration_seeds.json"]
    for row, name in zip(slots[:2], names, strict=True):
        row["cell_id"] = name.split("_")[1]
        expected = harness.validate_diagnostic_configuration_files(ws.repo_root, seed_file=name)
        row["expected"]["seed_registry_sha256"] = expected["seed_registry_hash"]
    slots[2]["expected"] = slots[1]["expected"].copy()
    slots[2]["cell_id"] = slots[1]["cell_id"]
    slots[2]["retry_of"] = slots[1]["attempt_id"]
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "stream-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    folder = ws.config_root / "seeds"
    for name in (names[1], "diagnostic_seeds.json"):
        command(
            "diagnostic",
            *args,
            "--seeds",
            str(folder / name),
            "--invocation-id",
            slots[0]["invocation_id"],
            code=2,
        )
    assert not (ws.root / "var/invocations").exists()
    runs = []
    for row, name in zip(slots[:2], names, strict=True):
        runs.append(
            Path(
                command(
                    "diagnostic",
                    *args,
                    "--seeds",
                    str(folder / name),
                    "--invocation-id",
                    row["invocation_id"],
                )["run_dir"]
            )
        )
    measured = command("metrics", *args)
    assert [r["status"] for r in measured["attempts"]] == ["COMPLETED", "COMPLETED", "INCOMPLETE"]
    assert "seed_identity" not in measured["attempts"][2]
    assert {r["seed"] for r in measured["attempts"]} == {424242}
    identities = []
    for root, row, classname, name in zip(
        runs, measured["attempts"][:2], ("development", "calibration"), names, strict=True
    ):
        registry = json.loads((folder / name).read_bytes())
        original = json.loads((root / "manifest.json").read_bytes())
        ident = {
            **registry["stream"],
            "selected_seed": 424242,
            "registry_sha256": canonical_sha256(registry),
        }
        assert ident == original["seed_identity"] == row["seed_identity"]
        assert (
            ident
            == command("verify", str(root))["seed_identity"]
            == command("metrics", str(root))["seed_identity"]
        )
        assert ident["seed_class"] == classname and original["reportable"] is False
        assert ident["prior_exposure"] == "public_development_registry"
        assert ident["generator_binding"] == "shared_numeric_seed_v1"
        identities.append(ident)
        model = RunManifest.model_validate(original)
        with pytest.raises(ValidationError):
            RunManifest.model_validate(model.model_copy(update={"seed_identity": ident}))
    assert identities[0]["registry_sha256"] != identities[1]["registry_sha256"]
    first = runs[0]
    manifest_path = first / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest_path.write_bytes(canonical_json_bytes(manifest | {"seed_identity": identities[1]}))
    _refresh_integrity_closure(first, ())
    false_claim = command("verify", str(first), code=1)
    assert not false_claim["semantic_content_valid"] and "seed_identity" not in false_claim
    assert [r["status"] for r in command("metrics", *args)["attempts"]] == [
        "INVALID",
        "COMPLETED",
        "INCOMPLETE",
    ]


@pytest.mark.negative
def test_parent_checks_completed_worker_registry_before_issuing_receipt(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    folder = ws.config_root / "seeds"
    name = "diagnostic_calibration_seeds.json"
    original = json.loads((folder / name).read_bytes())
    other = json.loads((folder / "diagnostic_debug_seeds.json").read_bytes())
    doc = example(ws)
    slots = doc["attempts"][:1]
    doc.update(format="pacd-development-comparison-plan-v3", attempts=slots)
    slot = slots[0]
    slot["expected"]["seed_registry_sha256"] = canonical_sha256(original)
    path = ws.root / "calibration.json"
    path.write_bytes(canonical_json_bytes(doc))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(doc)]
    worker = harness._run_diagnostic_worker

    def inconsistent_worker(*args: Any, **kwargs: Any) -> harness.RunResult:
        result = worker(*args, **kwargs)
        run = result.run_dir
        (run / "seed_registry.json").write_bytes(canonical_json_bytes(other))
        mf = json.loads((run / "manifest.json").read_bytes())
        mf["seed_registry_hash"] = canonical_sha256(other)
        mf["seed_identity"].update(other["stream"], registry_sha256=canonical_sha256(other))
        (run / "manifest.json").write_bytes(canonical_json_bytes(mf))
        _refresh_integrity_closure(run, ("seed_registry.json",))
        return result

    monkeypatch.setattr(harness, "_run_diagnostic_worker", inconsistent_worker)
    command(
        "diagnostic",
        *args,
        "--seeds",
        str(folder / name),
        "--invocation-id",
        slot["invocation_id"],
        code=2,
    )
    assert not (ws.root / "var/receipts" / (slot["invocation_id"] + ".json")).exists()
    row = command("metrics", *args)["attempts"][0]
    assert row["status"] == "INVALID" and row["metrics"] is None


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "prefix_digest",
        "late_digest",
        "late_class",
        "late_omission",
        "late_config_file",
        "prefix_config_file",
        "prefix_config_pin",
    ],
)
def test_failure_registry_contradiction_denies_retry(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    late = fault.startswith("late")
    ws = isolated_workspace
    doc = example(ws)
    slots = doc["attempts"][:2]
    doc.update(
        format="pacd-development-comparison-plan-v3", failure_audit="raw_prefix_v1", attempts=slots
    )
    folder = ws.config_root / "seeds"
    registry = folder / "diagnostic_debug_seeds.json"
    other = json.loads((folder / "diagnostic_calibration_seeds.json").read_bytes())
    for row in slots:
        row["expected"]["seed_registry_sha256"] = canonical_sha256(
            json.loads(registry.read_bytes())
        )
    slots[1].update(retry_of=slots[0]["attempt_id"], cell_id=slots[0]["cell_id"])
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "registered.json"
    path.write_bytes(canonical_json_bytes(plan))
    args = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    launch = ["diagnostic", *args, "--seeds", str(registry), "--invocation-id"]

    def after_write(
        run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
    ) -> Path:
        write_manifest(run_dir, manifest, workspace_root=workspace_root)
        raise RuntimeError("fixture stopped after manifest")

    def stop(*args: object, **kwargs: object) -> None:
        raise RuntimeError("fixture stopped after raw peers")

    with monkeypatch.context() as context:
        if late:
            context.setattr(harness, "write_manifest", after_write)
        else:
            context.setattr(harness, "summarize_raw_events", stop)
        command(*launch, slots[0]["invocation_id"], code=1)
    parent = command("metrics", *args)["attempts"][0]
    assert parent["status"] == "FAILED"
    run = ws.output_root / parent["run_id"]
    target = run / ("manifest.json" if late else "status.json")
    if fault.endswith("config_file"):
        target = run / "canonical_config.json"
    original = target.read_bytes()
    data = json.loads(original)
    if fault.endswith("config_file"):
        data["baseline_definition"] = harness.load_yaml_config(
            ws.config_root / "defenders/static_review.yaml"
        )
    elif fault == "prefix_config_pin":
        data["raw_prefix"]["config_sha256"] = "e" * 64
    elif fault == "late_omission":
        del data["seed_identity"]
    elif fault == "late_class":
        data["seed_identity"].update(other["stream"])
    elif late:
        data["seed_registry_hash"] = canonical_sha256(other)
        data["seed_identity"].update(other["stream"], registry_sha256=canonical_sha256(other))
    else:
        data["raw_prefix"]["registry_sha256"] = canonical_sha256(other)
    target.write_bytes(canonical_json_bytes(data))
    assert command("metrics", *args)["attempts"][0]["status"] == "INVALID"
    command(*launch, slots[1]["invocation_id"], code=2)
    assert not (ws.root / "var/invocations" / slots[1]["invocation_id"]).exists()
    target.write_bytes(original)
    command(*launch, slots[1]["invocation_id"])
    assert command("metrics", *args)["attempts"][1]["status"] == "COMPLETED"


@pytest.mark.negative
def test_seed_registry_cannot_relabel_exposure_or_allocate_unregistered_values(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    folder = ws.config_root / "seeds"
    debug = folder / "diagnostic_debug_seeds.json"
    data = json.loads(debug.read_bytes())
    alternate = ws.config_root / "metrics" / debug.name
    alternate.write_bytes(debug.read_bytes())
    command("diagnostic", "--seeds", str(alternate), code=2)
    for forged in (
        data | {"seeds": [99]},
        data | {"stream": data["stream"] | {"seed_class": "holdout"}},
        data | {"stream": data["stream"] | {"prior_exposure": "never_seen"}},
        data | {"stream": None},
        {k: v for k, v in data.items() if k != "stream"},
    ):
        debug.write_bytes(canonical_json_bytes(forged))
        command("diagnostic", "--seeds", str(debug), code=2)
    assert not (ws.root / "var/invocations").exists()

    # A new clean producer can change every local registry together. That cannot create a
    # historical exposure claim for a seed absent from the original published register.
    debug.write_bytes(canonical_json_bytes(data))
    for source in sorted(folder.glob("*.json")):
        value = json.loads(source.read_bytes())
        value["seeds"].append(730151937511)
        source.write_bytes(canonical_json_bytes(value))
    for filename in ("diagnostic_debug_seeds.json", "diagnostic_calibration_seeds.json"):
        denied = command(
            "diagnostic", "--seeds", str(folder / filename), "--seed", "730151937511", code=2
        )
        assert "original published seed registry" in denied["reason"]
    assert not (ws.root / "var/invocations").exists()
