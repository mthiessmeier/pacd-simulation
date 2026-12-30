"""Guarded attempts must stop at the first unbound recovery stage."""

import json
from unittest.mock import patch

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.constants import MISSION_RECOVERY_ROLLBACK_FILE
from pacd_sim.execution.broker import ExecutionResult
from pacd_sim.execution.verification import RollbackResult, rollback_execution, verify_execution
from pacd_sim.governance.governor import SafetyGovernor
from pacd_sim.oversight import guarded
from pacd_sim.reproducibility.receipts import receipt_path_for
from pacd_sim.schema import VerificationRecord

from .test_approval_burden import Command
from .test_native_execution_summary import _launch


@pytest.mark.negative
@pytest.mark.parametrize("stage", ["verification", "rollback"])
def test_unbound_stage_ends_the_attempt_without_a_receipt(
    isolated_workspace: IsolatedWorkspace, command: Command, stage: str
) -> None:
    ws = isolated_workspace
    invocation = "a7" * 16

    def other_execution(
        action: DefensiveAction, result: ExecutionResult, governor: SafetyGovernor
    ) -> VerificationRecord:
        return verify_execution(action, result, governor).model_copy(
            update={"execution_id": "foreign"}
        )

    def other_rollback(
        action: DefensiveAction, result: ExecutionResult, governor: SafetyGovernor
    ) -> RollbackResult:
        actual = rollback_execution(action, result, governor)
        return actual.model_copy(
            update={"record": actual.record.model_copy(update={"id": "foreign"})}
        )

    injected = (
        patch.object(guarded, "verify_execution", other_execution)
        if stage == "verification"
        else patch.object(guarded, "rollback_execution", other_rollback)
    )
    with injected:
        command(
            *_launch(ws, MISSION_RECOVERY_ROLLBACK_FILE, "static_review.yaml"),
            "--invocation-id",
            invocation,
            code=1,
        )
    (run,) = ws.output_root.glob("*-" + invocation)
    assert json.loads((run / "status.json").read_bytes())["completion_status"] == "FAILED"
    assert not receipt_path_for(ws.root, invocation).exists()
    assert not (run / "derived/episode_summary.parquet").exists()
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    assert rows == [
        json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()
    ]
    first = next(i for i, row in enumerate(rows) if row["outcome"] == "executed")
    outcomes = [row["outcome"] for row in rows[first:]]
    if stage == "verification":
        assert outcomes == ["executed", "verification_failed", "rolled_back"]
        failed = json.loads(rows[-2]["payload_json"])
        assert failed["verification"]["execution_id"] == "foreign"
        assert json.loads(rows[-1]["payload_json"])["exact_prestate_restored"] is True
    else:
        assert outcomes == ["executed", "verified", "mission_effect", "rollback_failed"]
        failed = json.loads(rows[-1]["payload_json"])
        assert failed["rollback"]["id"] == "foreign"
        assert failed["exact_prestate_restored"] is False
    assert "metrics" not in command("metrics", str(run), "--execution-outcomes", code=1)
