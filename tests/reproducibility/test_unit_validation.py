"""Validation links retain their actual unit scope, outcome and original producer."""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace, controlled_config_files

from pacd_sim.harness.run import _run_diagnostic_in_process as run_diagnostic
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.unit_validation import UnitCase, UnitValidationRecord
from pacd_sim.reproducibility.verify import verify_run


def test_recorder_observes_actual_pytest_phase_outcomes(tmp_path: Path) -> None:
    """A separate pytest process supplies real outcomes, including a teardown failure."""
    directory = tmp_path / "tests/unit"
    directory.mkdir(parents=True)
    (directory / "test_fixture.py").write_text(
        textwrap.dedent("""
            import pytest
            def test_ok(): pass
            @pytest.mark.skip(reason="fixture")
            def test_skip(): pass
            @pytest.mark.xfail(reason="fixture")
            def test_xfail(): assert False
            @pytest.mark.xfail(reason="fixture")
            def test_xpass(): pass
            @pytest.fixture
            def broken():
                yield
                assert False
            def test_teardown(broken): pass
        """),
        encoding="utf-8",
    )
    recorder = Path(__file__).resolve().parents[2] / "docs/work_orders/record_unit_validation.py"
    script = textwrap.dedent("""
        import json, runpy, sys, pytest
        obs = runpy.run_path(sys.argv[1])["Recorder"]()
        code = pytest.main(["-q","-p","no:cacheprovider","tests/unit"], plugins=[obs])
        print(json.dumps([int(code), obs.cases, obs.collection]))
    """)
    env = os.environ.copy()
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTEST_ADDOPTS="", PYTEST_PLUGINS="")
    output = subprocess.run(
        [sys.executable, "-I", "-c", script, str(recorder)],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    code, cases, exceptions = json.loads(output.stdout.splitlines()[-1])
    assert code == 1 and not exceptions
    assert {
        key.split("::")[-1]: UnitCase.model_validate(phases).outcome()
        for key, phases in cases.items()
    } == {
        "test_ok": "passed",
        "test_skip": "skipped",
        "test_xfail": "xfailed",
        "test_xpass": "xpassed",
        "test_teardown": "failed",
    }


def test_unit_validation_is_independent_of_in_episode_status(
    isolated_workspace: IsolatedWorkspace,
) -> None:
    workspace = isolated_workspace
    scenario, policy, seeds, baseline, metrics = controlled_config_files(workspace.config_root)
    run = run_diagnostic(
        scenario,
        policy,
        seeds,
        workspace.output_root,
        baseline_path=baseline,
        metric_path=metrics,
        workspace_root=workspace.root,
        repo_root=workspace.repo_root,
    ).run_dir
    manifest = json.loads((run / "manifest.json").read_bytes())
    record_id = "5" * 32
    root = workspace.root / "var/validation" / record_id
    root.mkdir(parents=True)
    phases = dict(setup="passed", call="passed", teardown="passed")
    doc: dict[str, Any] = dict(
        profile="pytest_tests_unit_v1",
        evidence_label="NON_REPORTABLE_DIAGNOSTIC",
        code_commit=manifest["code_commit"],
        lockfile_sha256=manifest["lockfile_hash"],
        record_id=record_id,
        exit_code=0,
        python_version=manifest["python_version"],
        pytest_version="9.0",
        collection_exceptions={},
        cases={
            "tests/unit/test_one.py::test_one": phases,
            "tests/unit/test_two.py::test_skipped": dict(
                setup="skipped", call=None, teardown="passed"
            ),
        },
    )
    file = root / "unit.json"

    def verify(*link: str) -> dict[str, Any]:
        return verify_run(
            run,
            workspace.root,
            repo_root=workspace.repo_root,
            unit_validation=(link[0], link[1]) if link else None,
        ).to_dict()

    ordinary = verify()
    assert (
        ordinary["valid"]
        and "unit_validation" not in ordinary
        and manifest["test_status"] == "NOT_RUN"
    )
    file.write_bytes(canonical_json_bytes(doc))
    original = canonical_sha256(doc)
    linked = verify(record_id, original)
    assert linked["valid"] and linked["reportable"] is False
    result = linked["unit_validation"]
    assert result["case_counts"] == {"passed": 1, "skipped": 1}
    assert result["status"] == "COMPLETED_WITH_SKIPS" and result["in_run_test_status"] == "NOT_RUN"
    assert result["record_sha256"] == original
    for change in (
        {"code_commit": "a" * 40},
        {"lockfile_sha256": "a" * 64},
        {"python_version": "3.13.99"},
        {"record_id": "6" * 32},
        {"evidence_label": "REPORTABLE"},
        {"test_status": "PASSED"},
        {"cases": {"tests/unit/../../test_x.py::test_x": phases}},
    ):
        changed = doc | change
        file.write_bytes(canonical_json_bytes(changed))
        for pin in (original, canonical_sha256(changed)):
            rejected = verify(record_id, pin)
            assert not rejected["valid"] and "unit_validation" not in rejected
    file.write_bytes(canonical_json_bytes(doc))
    invalid = verify("../validation", original)
    assert not invalid["valid"] and "unit_validation" not in invalid
    (run / "manifest.json").write_text("{}", encoding="utf8")
    invalid = verify(record_id, original)
    assert not invalid["valid"] and "unit_validation" not in invalid


@pytest.mark.parametrize(
    ("outcomes", "expected"),
    [
        (("passed", "passed", "passed"), "passed"),
        (("passed", "passed", "failed"), "failed"),
        (("skipped", None, "passed"), "skipped"),
        (("passed", "xfailed", "passed"), "xfailed"),
        (("passed", "xpassed", "passed"), "xpassed"),
        (("passed", None, "passed"), "incomplete"),
        ((None, None, None), "incomplete"),
    ],
)
def test_unit_case_records_all_three_actual_stages(
    outcomes: tuple[str | None, ...], expected: str
) -> None:
    value = dict(zip(("setup", "call", "teardown"), outcomes, strict=True))
    assert UnitCase.model_validate(value).outcome() == expected


@pytest.mark.parametrize(
    "node",
    [
        r"tests/unit/..\scenario/test_mode.py::test_mode",
        "tests/unit//test_x.py::test_x",
        "tests/unit/./test_x.py::test_x",
        "tests/unit/nul.py::test_x",
        "tests/unit/test_x.py:other::test_x",
        "tests/unit/../scenario/test_x.py::test_x",
        "tests/unit/test_x.py::",
        "tests/unit/subdir",
    ],
)
def test_case_scope_uses_canonical_pytest_paths(node: str) -> None:
    from pacd_sim.reproducibility.unit_validation import unit_node

    assert not unit_node(node, collection=False)
    assert unit_node("tests/unit/subdir/test_real.py::test_case[../parameter]", collection=False)
    assert unit_node("tests/unit/subdir", collection=True)
    assert not unit_node("tests/scenario/test_real.py", collection=True)


@pytest.mark.parametrize(
    ("code", "tests", "changes", "verdict"),
    [
        (0, 1, {}, "PASSED"),
        (1, 1, {}, "FAILED"),
        (0, 0, {}, "INCOMPLETE"),
        (5, 0, {}, "INCOMPLETE"),
        (0, 1, {"tests/unit/test_other.py": "skipped"}, "COMPLETED_WITH_SKIPS"),
        (0, 1, {"tests/unit/test_other.py::test_removed": "deselected"}, "INCOMPLETE"),
        (0, 1, {"tests/unit/test_other.py": "failed"}, "FAILED"),
    ],
)
def test_collection_and_process_failures_remain_visible(
    code: int, tests: int, changes: dict[str, str], verdict: str
) -> None:
    record = UnitValidationRecord.model_validate(
        {
            "profile": "pytest_tests_unit_v1",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "record_id": "0" * 32,
            "code_commit": "1" * 40,
            "lockfile_sha256": "2" * 64,
            "python_version": "3.13.15",
            "pytest_version": "1",
            "exit_code": code,
            "cases": {
                "tests/unit/example.py::test_one": {
                    "setup": "passed",
                    "call": "passed",
                    "teardown": "passed",
                }
            }
            if tests
            else {},
            "collection_exceptions": changes,
        }
    )
    assert record.assessment()["status"] == verdict
