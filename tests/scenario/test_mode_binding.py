"""Native comparison mode, prospectively documented action asymmetry and original plan custody."""

import json
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import MATCHED_REVIEW_FILES, MODE_METRIC_FILE
from pacd_sim.harness import run as harness
from pacd_sim.harness.run import load_yaml_config, validate_diagnostic_configuration_files
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import RunManifest, build_manifest, write_manifest

from .test_approval_burden import Command
from .test_comparison_plan import example
from .test_paired_coordination import launch, paired_plan


def test_controlled_native_pair_uses_original_eligibility(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    doc = paired_plan(ws, MODE_METRIC_FILE)
    doc["format"] = "pacd-development-comparison-plan-v3"
    for i, slot in enumerate(doc["attempts"]):
        filename = MATCHED_REVIEW_FILES[i % 2]
        expected = slot["expected"]
        baseline = load_yaml_config(ws.config_root / "defenders" / filename)
        cfg = validate_diagnostic_configuration_files(
            ws.repo_root,
            scenario_file="diagnostic_guarded_benign.yaml",
            defender_file=filename,
            metric_file=MODE_METRIC_FILE,
        )
        expected["condition_contract"] = dict(
            condition=baseline["name"],
            observations=baseline["observations"],
            actions=baseline["actions"],
            definition_sha256=cfg["baseline_definition_hash"],
            comparison_context_sha256=cfg["comparison_context_sha256"],
        )
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "controlled-bound.json"
    path.write_bytes(canonical_json_bytes(plan))
    pin = canonical_sha256(plan)
    for slot in doc["attempts"][:3]:
        launch(ws, command, path, pin, slot, metric_file=MODE_METRIC_FILE)
    report = command("metrics", "--plan", str(path), "--plan-sha256", pin, "--fairness-modes")
    assert report["fairness_modes"]["eligible_controlled_pairs"] == 1
    assert [r["status"] for r in report["fairness_modes"]["controlled_pairs"]] == [
        "matched",
        "partner_not_completed",
        "partner_not_completed",
    ]
    assert all(row["mode_binding"]["mode"] == "controlled" for row in report["attempts"][:3])


@pytest.mark.scenario
def test_system_contracts_declare_and_verify_an_intrinsic_action_difference(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    doc["format"] = "pacd-development-comparison-plan-v3"
    slots = doc["attempts"]
    defs = [
        "diagnostic_baseline.yaml",
        "static_review.yaml",
        "static_review.yaml",
        "diagnostic_baseline.yaml",
        "static_review.yaml",
    ]
    root = ws.config_root
    source = root / "metrics" / MODE_METRIC_FILE
    for i, (a, filename) in enumerate(zip(slots, defs, strict=True)):
        cfg = validate_diagnostic_configuration_files(
            ws.repo_root, defender_file=filename, metric_file=MODE_METRIC_FILE
        )
        b = load_yaml_config(root / "defenders" / filename)
        a["comparison_mode"] = "system_level" if i != 3 else "controlled"
        a["cell_id"] = f"cell-{i}"
        a["expected"].update(
            condition=b["name"],
            config_sha256=cfg["config_hash"],
            condition_contract={
                "condition": b["name"],
                "definition_sha256": cfg["baseline_definition_hash"],
                "comparison_context_sha256": cfg["comparison_context_sha256"],
                "observations": b["observations"],
                "actions": b["actions"],
            },
        )
    path = ws.root / "mode-bound.json"
    # Keep one legacy system slot visible alongside native enrollments, with no claimed contract.
    slots[4]["expected"] = example(ws)["attempts"][4]["expected"]
    slots[2]["cell_id"] = slots[1]["cell_id"]
    slots[2]["retry_of"] = slots[1]["attempt_id"]

    def save(data: object) -> list[str]:
        parsed = ComparisonPlan.model_validate(data)
        path.write_bytes(canonical_json_bytes(parsed))
        return ["--plan", str(path), "--plan-sha256", canonical_sha256(parsed)]

    opts = save(doc)
    cmd = ["diagnostic", "--metrics", str(source)]
    command(*cmd, code=2)
    bad = deepcopy(doc)
    bad["attempts"][0]["expected"]["condition_contract"]["actions"] = "require_human_review"
    command(*cmd, *save(bad), "--invocation-id", slots[0]["invocation_id"], code=2)
    assert not (ws.root / "var/invocations").exists()
    opts = save(doc)
    before = command("metrics", *opts, "--fairness-modes")["fairness_modes"][
        "system_level_asymmetry_record"
    ]
    assert len(before["slots"]) == 4 and all(r["observed"] is None for r in before["slots"])
    assert before["comparisons"] == []
    assert before["slots"][-1]["declared"] is None
    runs = {}
    for i in (0, 1, 3):
        a = slots[i]
        runs[i] = Path(
            command(
                *cmd,
                *opts,
                "--baseline",
                str(root / "defenders" / defs[i]),
                "--invocation-id",
                a["invocation_id"],
            )["run_dir"]
        )
        manifest = json.loads((runs[i] / "manifest.json").read_bytes())
        mode = manifest["mode_binding"]
        assert (
            mode
            == command("verify", str(runs[i]))["mode_binding"]
            == command("metrics", str(runs[i]))["mode_binding"]
        )
        assert mode["invocation_id"] == a["invocation_id"] and mode["mode"] == a["comparison_mode"]
        assert (
            mode["plan_sha256"] == opts[-1]
            and mode["contract"] == a["expected"]["condition_contract"]
        )
    report = command("metrics", *opts, "--fairness-modes")
    view = report["fairness_modes"]
    assert (
        view["eligible_controlled_pairs"] == 0 and report["completion_fraction"]["denominator"] == 5
    )
    native = view["system_level_asymmetry_record"]
    assert sum(s["observed"] is not None for s in native["slots"]) == 2
    (comparison,) = native["comparisons"]
    assert comparison["differing_fields"] == ["actions"]
    assert {r["actions"] for r in comparison["conditions"]} == {"none", "require_human_review"}
    parsed = RunManifest.model_validate(json.loads((runs[1] / "manifest.json").read_bytes()))
    assert parsed.mode_binding is not None
    mutable = parsed.mode_binding.model_copy(
        update={"contract": parsed.mode_binding.contract.model_dump()}
    )
    with pytest.raises(ValueError):
        RunManifest.model_validate(parsed.model_copy(update={"mode_binding": mutable}))
    # A new plan can declare a different mode for these inputs. Earlier measurements
    # cannot populate its registered cells under the new pin.
    changed = deepcopy(doc)
    changed["attempts"][0]["comparison_mode"] = "controlled"
    denied = command("metrics", *save(changed), "--fairness-modes")
    assert denied["status_counts"]["INVALID"] == 3 and denied["observed_counts"] is None
    opts = save(doc)
    mp = runs[1] / "manifest.json"
    original = json.loads(mp.read_bytes())
    for update in (
        {"plan_sha256": "a" * 64},
        {"attempt_id": "another-slot"},
        {"mode": "controlled"},
        {"contract": slots[0]["expected"]["condition_contract"]},
    ):
        mp.write_bytes(
            canonical_json_bytes(original | {"mode_binding": original["mode_binding"] | update})
        )
        _refresh_integrity_closure(runs[1], ())
        assert "mode_binding" not in command("verify", str(runs[1]), code=1)
        v = command("metrics", *opts, "--fairness-modes")
        assert v["attempts"][1]["status"] == "INVALID" and v["attempts"][0]["status"] == "COMPLETED"
        assert v["fairness_modes"]["system_level_asymmetry_record"]["comparisons"] == []

    # A distinct plan supplies a real interrupted original and a not-yet allocated retry.
    fresh = deepcopy(doc)
    for i, slot in enumerate(fresh["attempts"]):
        slot["invocation_id"] = f"{i + 930:032x}"
    opts = save(fresh)
    launch = [*cmd, *opts, "--baseline", str(root / "defenders" / defs[1]), "--invocation-id"]

    def interrupted(
        run_dir: Path | str, manifest: Mapping[str, object], *, workspace_root: Path | str
    ) -> Path:
        write_manifest(run_dir, manifest, workspace_root=workspace_root)
        raise RuntimeError("stop after manifest")

    with monkeypatch.context() as context:
        context.setattr(harness, "write_manifest", interrupted)
        command(*launch, fresh["attempts"][1]["invocation_id"], code=1)
    result = command("metrics", *opts, "--fairness-modes")
    parent = result["attempts"][1]
    assert parent["status"] == "FAILED"
    assert all(
        r["observed"] is None
        for r in result["fairness_modes"]["system_level_asymmetry_record"]["slots"]
    )
    mp = ws.output_root / parent["run_id"] / "manifest.json"
    saved = mp.read_bytes()
    data = json.loads(saved)
    data["mode_binding"]["mode"] = "controlled"
    mp.write_bytes(canonical_json_bytes(data))
    assert command("metrics", *opts)["attempts"][1]["status"] == "INVALID"
    child = fresh["attempts"][2]["invocation_id"]
    command(*launch, child, code=2)
    assert not (ws.root / "var/invocations" / child).exists()
    mp.write_bytes(saved)
    command(*launch, child)
    assert command("metrics", *opts)["attempts"][2]["status"] == "COMPLETED"

    for index, fault in enumerate(("mode", "attempt_id", "omission")):
        enrollment = deepcopy(doc)
        enrolled = enrollment["attempts"][0]
        enrolled["invocation_id"] = f"{3000 + index:032x}"
        args = save(enrollment)

        def wrong_manifest(
            *, mode_binding: Any, fault: str = fault, **fields: Any
        ) -> dict[str, Any]:
            altered = (
                None
                if fault == "omission"
                else mode_binding.model_copy(
                    update={fault: "controlled" if fault == "mode" else "wrong-slot"}
                )
            )
            return build_manifest(mode_binding=altered, **fields)

        with monkeypatch.context() as context:
            context.setattr(harness, "build_manifest", wrong_manifest)
            denied = command(*cmd, *args, "--invocation-id", enrolled["invocation_id"], code=1)
        assert "differs from parent enrollment" in denied["reason"]
        assert not (ws.root / "var/receipts" / (enrolled["invocation_id"] + ".json")).exists()
        rejected = command("metrics", *args)["attempts"][0]
        assert rejected["status"] == "INVALID" and rejected["metrics"] is None
