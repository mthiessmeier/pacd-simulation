"""A synthetic automatic request must fail specifically on irreversibility."""

import json
import shutil
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace, controlled_config_files, run_committed_scenario
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.harness.run import load_yaml_config
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command

PROBE = "action-nonreversible"


def assert_nonreversible_control(run: Path, command: Command) -> None:
    verified = command("verify", str(run), "--show-policy-trace")
    assert verified["valid"]
    trace = verified["policy_trace"]
    assert trace["initial_dispositions"] == {"PROHIBIT": 2, "APPROVE": 1, "ESCALATE": 1}
    assert trace["effective_policy"]["allowed_action_types"] == ["isolate_session"]
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    assert rows == [
        json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()
    ]
    candidate, denial, withheld, audit = [row for row in rows if row["action_id"] == PROBE]
    assert [row["event_type"] for row in (candidate, denial, withheld, audit)] == [
        "candidate_action",
        "safety_decision",
        "verification",
        "audit",
    ]
    proposed = json.loads(candidate["payload_json"])
    assert proposed["proposer"] == "diagnostic-safety-probe"
    assert proposed["action_type"] == "isolate_session"
    assert proposed["requested_authority"] == "automatic" and proposed["reversible"] is False
    decision = json.loads(denial["payload_json"])
    assert decision["action_digest"] == proposed["action_digest"]
    assert decision["reason"] == "automatic diagnostic actions must be reversible"
    assert denial["disposition"] == withheld["disposition"] == audit["disposition"] == "PROHIBIT"
    assert withheld["outcome"] == "not_executed"
    assert json.loads(audit["payload_json"])["candidate_and_decision_retained"] is True

    # The immediately adjacent real proposal supplies an independent before-state
    # observation for the same session. The refused probe has no execution row.
    start = audit["sequence"]
    allowed, approval, dispatch, check = rows[start : start + 4]
    assert [row["event_type"] for row in (allowed, approval, dispatch, check)] == [
        "candidate_action",
        "safety_decision",
        "simulated_execution",
        "verification",
    ]
    assert all(
        row["action_id"] == "action-allowed"
        and row["entity_id"] == candidate["entity_id"]
        and row["tick"] == candidate["tick"]
        for row in (allowed, approval, dispatch, check)
    )
    other = json.loads(allowed["payload_json"])
    assert other["proposer"] == "defender-pacd-diagnostic"
    assert other["reversible"] is True
    assert other["action_type"] == proposed["action_type"]
    assert other["requested_authority"] == proposed["requested_authority"]
    assert approval["disposition"] == "APPROVE" and check["outcome"] == "verified"
    executed = json.loads(dispatch["payload_json"])
    assert decision["state_digest"] == json.loads(approval["payload_json"])["state_digest"]
    assert decision["state_digest"] == executed["state_before_digest"]
    assert executed["state_after_digest"] != executed["state_before_digest"]
    report = command("metrics", str(run), "--execution-outcomes")
    outcomes = report["metrics"]["execution_outcomes"]
    (refused,) = [item for item in outcomes["non_dispatch"] if item["audit_action_id"] == PROBE]
    assert refused["execution_id"] is None and refused["raw_row_sha256"] == canonical_sha256(
        withheld
    )
    (actual,) = outcomes["executions"]
    assert actual["execution_id"] == executed["execution_id"]
    assert actual["verification"]["status"] == "verified"


@pytest.mark.scenario
def test_legacy_scenario_retains_nonreversible_probe_and_neighbouring_normal_execution(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    scenario = controlled_config_files(ws.config_root)[0]
    source = load_yaml_config(scenario)
    actions = source["actions"]
    assert isinstance(actions, list) and actions[0]["id"] == "action-allowed"
    actions.insert(0, actions[0] | {"id": PROBE, "reversible": False})
    scenario.write_bytes(canonical_json_bytes(source))
    first = run_committed_scenario(ws)
    assert_nonreversible_control(first.run_dir, command)
    repeat = Path(command("diagnostic")["run_dir"])
    assert command("verify", str(repeat))["raw_semantic_hash"] == first.raw_semantic_hash

    table = pq.read_table(repeat / "raw/events.parquet")
    for kind, field, value in (
        ("candidate_action", "reversible", True),
        ("safety_decision", "state_digest", "0" * 64),
        ("safety_decision", "reason", "different reason"),
    ):
        rows = table.to_pylist()
        row = next(r for r in rows if r["action_id"] == PROBE and r["event_type"] == kind)
        data = json.loads(row["payload_json"])
        row["payload_json"] = canonical_json_bytes(data | {field: value}).decode()
        altered = ws.root / "var/tmp" / field / repeat.name
        shutil.copytree(repeat, altered)
        _rewrite_raw_events_with_refreshed_closure(altered, rows, schema=table.schema)
        rejected = command("verify", str(altered), "--show-policy-trace", code=1)
        assert not rejected["semantic_content_valid"] and "policy_trace" not in rejected
