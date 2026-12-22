"""Prospective evaluator record selection persists through actual receipt and public readers."""

import json
import platform
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import build_manifest, sha256_file

from .test_approval_burden import Command
from .test_comparison_plan import example


@pytest.mark.reproducibility
def test_plan_witness_survives_worker_manifest_and_original_receipt(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    doc["format"] = "pacd-development-comparison-plan-v3"
    slots = doc["attempts"][:3]
    doc["attempts"] = slots
    record_id = "6" * 32
    folder = ws.root / "var/validation" / record_id
    folder.mkdir(parents=True)
    path = folder / "unit.json"
    record = dict(
        record_id=record_id,
        profile="pytest_tests_unit_v1",
        evidence_label="NON_REPORTABLE_DIAGNOSTIC",
        python_version=platform.python_version(),
        pytest_version=pytest.__version__,
        code_commit=slots[0]["expected"]["code_commit"],
        lockfile_sha256=sha256_file(ws.repo_root / "uv.lock"),
        exit_code=0,
        cases={
            "tests/unit/test_fixture.py::test_skip": dict(
                setup="skipped", call=None, teardown="passed"
            )
        },
        collection_exceptions={},
    )
    pin = dict(
        record_id=record_id, profile="pytest_tests_unit_v1", record_sha256=canonical_sha256(record)
    )
    for s in slots[:2]:
        s["unit_validation"] = pin
    slots[2]["cell_id"] = "unlinked"
    fp = ws.root / "enrolled.json"

    def save(data: object) -> list[str]:
        plan = ComparisonPlan.model_validate(data)
        fp.write_bytes(canonical_json_bytes(plan))
        return ["--plan", str(fp), "--plan-sha256", canonical_sha256(plan)]

    args = save(doc)
    with pytest.raises(ValueError):
        ComparisonPlan.model_validate(doc | {"format": "pacd-development-comparison-plan-v2"})
    for damaged in (
        None,
        record | {"code_commit": "a" * 40},
        record | {"lockfile_sha256": "d" * 64},
    ):
        if damaged is not None:
            alt = deepcopy(doc)
            path.write_bytes(canonical_json_bytes(damaged))
            for s in alt["attempts"][:2]:
                s["unit_validation"]["record_sha256"] = canonical_sha256(damaged)
            args = save(alt)
        command("diagnostic", *args, "--invocation-id", slots[0]["invocation_id"], code=2)
        assert not (ws.root / "var/invocations").exists()
    args = save(doc)
    path.write_bytes(canonical_json_bytes(record))
    root = Path(
        command("diagnostic", *args, "--invocation-id", slots[0]["invocation_id"])["run_dir"]
    )
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    link = pin | {
        "attempt_id": slots[0]["attempt_id"],
        "invocation_id": slots[0]["invocation_id"],
        "plan_sha256": args[-1],
    }
    assert manifest["unit_validation_link"] == link and manifest["test_status"] == "NOT_RUN"
    reviewed = command("verify", str(root))
    assessment = reviewed["unit_validation"]
    assert assessment["enrollment"] == link and assessment["status"] == "COMPLETED_WITH_SKIPS"
    assert (
        assessment
        == command("verify", str(root), "--unit-validation", record_id, pin["record_sha256"])[
            "unit_validation"
        ]
    )
    assert (
        assessment
        == command("metrics", str(root))["unit_validation"]
        == command("metrics", *args)["attempts"][0]["unit_validation"]
    )
    command("verify", str(root), "--unit-validation", record_id, "b" * 64, code=1)

    # Losing an explicitly bound witness after a successful read invalidates release.
    from pacd_sim.reproducibility import verify
    from pacd_sim.reproducibility.unit_validation import read_unit_validation

    checked = read_unit_validation

    def lose_witness(*a: Any, **kw: Any) -> object:
        evidence = checked(*a, **kw)
        path.rename(path.with_suffix(".kept"))
        return evidence

    with monkeypatch.context() as ctx:
        ctx.setattr(verify, "read_unit_validation", lose_witness)
        refused = command("metrics", str(root), code=1)
        assert refused["status"] == "INVALID"
        assert not {"unit_validation", "metrics", "metrics_sha256"} & refused.keys()
    path.with_suffix(".kept").rename(path)

    def omit(*, unit_validation_link: Any, **fields: Any) -> dict[str, Any]:
        assert unit_validation_link is not None
        return build_manifest(**fields)

    with monkeypatch.context() as ctx:
        ctx.setattr(harness, "build_manifest", omit)
        command("diagnostic", *args, "--invocation-id", slots[1]["invocation_id"], code=1)
    assert not (ws.root / "var/receipts" / (slots[1]["invocation_id"] + ".json")).exists()
    unlinked = Path(
        command("diagnostic", *args, "--invocation-id", slots[2]["invocation_id"])["run_dir"]
    )
    assert "unit_validation" not in command("verify", str(unlinked))
    path.write_bytes(canonical_json_bytes(record | {"exit_code": 1}))
    report = command("metrics", *args)
    assert [r["status"] for r in report["attempts"]] == ["INVALID", "INVALID", "COMPLETED"]
    assert all("unit_validation" not in r for r in report["attempts"])
    assert report["attempts"][0]["declared_unit_validation"] == pin
    assert "declared_unit_validation" not in report["attempts"][2]
    path.write_bytes(canonical_json_bytes(record))
    assert command("verify", str(root))["valid"]
    manifest["unit_validation_link"] = None
    manifest_path.write_bytes(canonical_json_bytes(manifest))
    _refresh_integrity_closure(root, ())
    bad = command("verify", str(root), code=1)
    assert not bad["valid"] and "unit_validation" not in bad
