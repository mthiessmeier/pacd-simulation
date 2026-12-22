"""The named control exercises the existing reversible-only automatic policy."""

import shutil
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace, controlled_config_files
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim import constants
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_nonreversible_control import PROBE, assert_nonreversible_control

NAME = "diagnostic_nonreversible_refusal.yaml"


def _unallocated(ws: IsolatedWorkspace) -> None:
    assert not list(ws.output_root.iterdir())
    assert not (ws.root / "var/invocations").exists()
    assert not (ws.root / "var/receipts").exists()


@pytest.mark.scenario
def test_named_refusal_is_the_one_variable_control(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    path = ws.config_root / "scenarios" / NAME
    reference = harness.load_yaml_config(controlled_config_files(ws.config_root)[0])
    reference["name"] = path.stem
    actions = reference["actions"]
    assert isinstance(actions, list)
    actions.insert(0, actions[0] | {"id": PROBE, "reversible": False})
    assert harness.load_yaml_config(path) == reference
    assert constants.DIAGNOSTIC_SCENARIO_FILES.count(NAME) == 1
    assert [
        defender
        for defender in constants.DIAGNOSTIC_BASELINE_FILES
        if constants.diagnostic_pair_supported(NAME, defender)
    ] == ["diagnostic_baseline.yaml"]
    assert constants.policy_file_for_scenario(NAME) == "diagnostic_safety.yaml"
    hashes = harness.validate_diagnostic_configuration_files(ws.repo_root, scenario_file=NAME)
    assert hashes["scenario_hash"] == canonical_sha256(reference)
    launch = ("diagnostic", "--scenario", str(path))
    first = command(*launch)
    assert first["evidence_label"] == "NON_REPORTABLE_DIAGNOSTIC"
    assert first["config_hash"] == hashes["config_hash"]
    assert Path(first["receipt_path"]).is_file()
    assert_nonreversible_control(Path(first["run_dir"]), command)
    repeat = command(*launch)
    assert repeat["invocation_id"] != first["invocation_id"]
    assert repeat["raw_semantic_hash"] == first["raw_semantic_hash"]
    run = Path(repeat["run_dir"])
    assert command("verify", str(run))["valid"]

    # A refreshed file closure cannot convert a withheld dispatch into an effect.
    table = pq.read_table(run / "raw/events.parquet")
    rows = table.to_pylist()
    withheld = next(
        r for r in rows if r["action_id"] == PROBE and r["event_type"] == "verification"
    )
    withheld["outcome"] = "verified"
    altered = ws.root / "var/tmp/changed" / run.name
    shutil.copytree(run, altered)
    _rewrite_raw_events_with_refreshed_closure(altered, rows, schema=table.schema)
    rejected = command("verify", str(altered), "--show-policy-trace", code=1)
    assert not rejected["semantic_content_valid"] and "policy_trace" not in rejected


@pytest.mark.negative
@pytest.mark.parametrize(
    "change",
    [
        "other_baseline",
        "other_policy",
        "baseline_alias",
        "policy_alias",
        "scenario_alias",
        "wrong_directory",
        "name",
        "baseline_name",
        "baseline_actions",
        "guarded",
    ],
)
def test_named_control_rejects_role_substitution_before_ownership(
    isolated_workspace: IsolatedWorkspace, command: Command, change: str
) -> None:
    ws = isolated_workspace
    scenario = ws.config_root / "scenarios" / NAME
    _, policy, _, baseline, _ = controlled_config_files(ws.config_root)
    if change == "other_baseline":
        baseline = baseline.with_name("static_review.yaml")
        with pytest.raises(harness.ConfigurationError, match="Non-reversible control"):
            harness.validate_diagnostic_configuration_files(
                ws.repo_root, scenario_file=NAME, defender_file=baseline.name
            )
    elif change == "other_policy":
        policy = policy.with_name("diagnostic_sensing.yaml")
    elif change == "baseline_alias":
        baseline = shutil.copyfile(baseline, baseline.with_name("alias.yaml"))
    elif change == "policy_alias":
        policy = shutil.copyfile(policy, policy.with_name("alias.yaml"))
    elif change == "scenario_alias":
        scenario = shutil.copyfile(scenario, scenario.with_name("alias.yaml"))
    elif change == "wrong_directory":
        scenario = shutil.copyfile(scenario, ws.config_root / scenario.name)
    elif change in ("baseline_name", "baseline_actions"):
        source = harness.load_yaml_config(baseline)
        if change == "baseline_name":
            source["name"] = "other_baseline"
        else:
            source["actions"] = "require_human_review"
        baseline.write_bytes(canonical_json_bytes(source))
    else:
        source = harness.load_yaml_config(scenario)
        if change == "name":
            source["name"] = "other_scenario"
        else:
            source["guarded_review"] = {}
        scenario.write_bytes(canonical_json_bytes(source))
    rejected = command(
        "diagnostic",
        "--scenario",
        str(scenario),
        "--policy",
        str(policy),
        "--baseline",
        str(baseline),
        code=2,
    )
    assert rejected["status"] == "INVALID" and "Non-reversible control" in rejected["reason"]
    _unallocated(ws)


@pytest.mark.negative
@pytest.mark.parametrize(
    "change",
    [
        "remove",
        "swap",
        "rename",
        "reversible",
        "authority",
        "target",
        "type",
        "other_reversible",
        "replace_tail",
        "duplicate_probe",
    ],
)
def test_named_control_rejects_altered_script_before_ownership(
    isolated_workspace: IsolatedWorkspace, change: str
) -> None:
    ws = isolated_workspace
    scenario = ws.config_root / "scenarios" / NAME
    _, policy, seeds, baseline, metrics = controlled_config_files(ws.config_root)
    source = harness.load_yaml_config(scenario)
    actions = source["actions"]
    assert isinstance(actions, list)
    if change == "remove":
        actions.pop(0)
    elif change == "swap":
        actions[0], actions[1] = actions[1], actions[0]
    elif change == "rename":
        actions[0]["id"] = "other-id"
    elif change == "reversible":
        actions[0]["reversible"] = True
    elif change == "authority":
        actions[0]["requested_authority"] = "human"
    elif change == "target":
        actions[0]["target_id"] = "session-synthetic-002"
    elif change == "type":
        actions[0]["action_type"] = "require_human_review"
    elif change == "other_reversible":
        actions[1]["reversible"] = False
    elif change == "replace_tail":
        actions[3]["target_id"] = "other-target"
    else:
        actions.append(actions[0] | {"id": "additional-probe"})
    scenario.write_bytes(canonical_json_bytes(source))
    with pytest.raises(harness.ConfigurationError, match="Non-reversible control"):
        harness.validate_diagnostic_configuration_files(ws.repo_root, scenario_file=NAME)
    with pytest.raises(harness.ConfigurationError, match="Non-reversible control"):
        harness.run_diagnostic(
            scenario,
            policy,
            seeds,
            ws.output_root,
            baseline_path=baseline,
            metric_path=metrics,
            repo_root=ws.repo_root,
            workspace_root=ws.root,
        )
    _unallocated(ws)
