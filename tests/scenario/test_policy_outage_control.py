"""One enrolled policy-service outage is distinct from a capacity refusal or a fault."""

import hashlib
import json
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import (
    _refresh_integrity_closure,
    _rewrite_raw_events_with_refreshed_closure,
)

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import (
    DIAGNOSTIC_BASELINE_FILES,
    POLICY_UNAVAILABLE_FILE,
    REVIEW_CONTENTION_FILE,
    diagnostic_pair_supported,
)
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.receipts import receipt_path_for
from pacd_sim.state.snapshot import create_snapshot

from .test_approval_burden import Command
from .test_comparison_plan import example
from .test_refused_rollback import OPTIONS, STATIC, _launch
from .test_retry_lineage import _member_hashes


def _plan(ws: IsolatedWorkspace) -> tuple[ComparisonPlan, list[str]]:
    doc = example(ws)
    doc.update(format="pacd-development-comparison-plan-v3", failure_audit="raw_prefix_v1")
    first, retry, matched = doc["attempts"][:3]
    doc["attempts"] = [first, retry, matched]
    retry["retry_of"] = first["attempt_id"]
    for name, cells in (
        (POLICY_UNAVAILABLE_FILE, (first, retry)),
        (REVIEW_CONTENTION_FILE, (matched,)),
    ):
        source = ws.config_root / "scenarios" / name
        hashes = harness.validate_diagnostic_configuration_files(
            ws.repo_root, scenario_file=name, defender_file=STATIC
        )
        for cell in cells:
            cell["cell_id"] = source.stem
            cell["expected"].update(
                scenario=source.stem,
                condition="static_signal_review_v1",
                config_sha256=hashes["config_hash"],
                events_sha256=canonical_sha256(harness.load_yaml_config(source)["events"]),
            )
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "outage-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    return plan, ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]


def _failed(
    ws: IsolatedWorkspace, command: Command, plan: ComparisonPlan, args: list[str], index: int = 0
) -> Path:
    result = command(*_launch(ws, plan, args, index), code=1)
    assert result["status"] == "FAILED" and "authorization_failed" in result["reason"]
    invocation = plan.attempts[index].invocation_id
    (run,) = ws.output_root.glob("*-" + invocation)
    status = json.loads((run / "status.json").read_bytes())
    assert status["completion_status"] == "FAILED" and status["raw_prefix"][
        "plan_sha256"
    ] == canonical_sha256(plan)
    assert not receipt_path_for(ws.root, invocation).exists()
    assert not (run / "manifest.json").exists()
    assert not (run / "derived/episode_summary.parquet").exists()
    return run


@pytest.mark.scenario
def test_one_approved_request_reaches_the_unavailable_gate(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    source = ws.config_root / "scenarios"
    scenario = harness.load_yaml_config(source / POLICY_UNAVAILABLE_FILE)
    prior = harness.load_yaml_config(source / REVIEW_CONTENTION_FILE)
    assert scenario == prior | {"name": "diagnostic_policy_unavailable"}
    assert [
        f
        for f in DIAGNOSTIC_BASELINE_FILES
        if diagnostic_pair_supported(POLICY_UNAVAILABLE_FILE, f)
    ] == [STATIC]
    plan, args = _plan(ws)
    run = _failed(ws, command, plan, args)
    saved = _member_hashes(run)
    raw = pq.read_table(run / "raw/events.parquet").to_pylist()
    assert raw == [
        json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()
    ]
    pending, capacity, approved, denied = [
        row for row in raw if row["event_type"] == "guarded_review"
    ]
    assert [r["outcome"] for r in (pending, capacity, approved, denied)] == [
        "pending",
        "capacity",
        "approved",
        "authorization_failed",
    ]
    assert denied == raw[-1] and approved["tick"] == denied["tick"] == 4
    assert (
        pending["action_id"]
        == approved["action_id"]
        == denied["action_id"]
        != capacity["action_id"]
    )
    assert not any(r["event_type"] == "simulated_execution" for r in raw)
    request = json.loads(pending["payload_json"])["binding"]
    payload = json.loads(denied["payload_json"])
    assert request["due_tick"] == 4 and request["action"]["target_id"] == "session-a"
    state = harness._build_environment(scenario, "BOOTSTRAP_DRAFT_v1").at_tick(4)
    before = canonical_sha256(state)
    assert request["state_digest"] == canonical_sha256(state.model_copy(update={"tick": 2}))
    assert payload == {
        "request_digest": canonical_sha256(request),
        "stage": "post_review",
        "governor_available": False,
        "attempted_evaluations": 1,
        "governed_action_id": request["action"]["id"],
        "action_digest": canonical_sha256(request["action"]),
        "policy_digest": request["policy_digest"],
        "snapshot_digest": canonical_sha256(create_snapshot(state)),
        "state_before_digest": before,
        "state_after_digest": before,
    }
    assert payload["governor_available"] is False
    assert denied["disposition"] == ""
    read = ["metrics", *args, *OPTIONS]
    report = command(*read)
    assert report["observed_counts"] is None
    first, absent, unused = report["attempts"]
    assert first["status"] == "FAILED" and first["run_id"] == run.name
    assert absent["status"] == unused["status"] == "INCOMPLETE"
    assert first["metrics"] is first["metrics_sha256"] is None
    assert first["terminal_evidence"]["completed_measurements_eligible"] is False
    assert first["attempt_safety"]["counts"]["prohibited_executions"] is None
    assert first["attempt_safety"]["prefix_counts"]["prohibited_executions"] == 0
    trace = first["execution_outcomes"]
    assert (
        trace["scope"] == "reconstructed_prefix" and trace["whole_episode_execution_count"] is None
    )
    assert trace["executions"] == [] and trace["known_execution_count"] == 0
    (withheld,) = [
        item for item in trace["non_dispatch"] if item["outcome"] == "authorization_failed"
    ]
    assert withheld["execution_id"] is None and withheld["raw_row_sha256"] == canonical_sha256(
        denied
    )
    incident = trace["policy_unavailability"]
    assert incident == {
        **payload,
        "incident_id": canonical_sha256((run.name, denied["sequence"], canonical_sha256(request))),
        "tick": 4,
        "sequence": denied["sequence"],
        "raw_row_sha256": canonical_sha256(denied),
        "outcome": "authorization_failed",
    }
    retry = _failed(ws, command, plan, args, 1)
    assert retry != run
    healthy = command(*_launch(ws, plan, args, 2))
    assert command("verify", healthy["run_dir"])["valid"]
    final = command(*read)
    original, repeated, ordinary = final["attempts"]
    assert original == first and _member_hashes(run) == saved
    assert (
        repeated["status"] == "FAILED" and repeated["retry_parent_evidence"]["run_id"] == run.name
    )
    assert (
        repeated["execution_outcomes"]["policy_unavailability"]["incident_id"]
        != incident["incident_id"]
    )
    assert (
        repeated["execution_outcomes"]["evidence"]["raw_semantic_sha256"]
        == trace["evidence"]["raw_semantic_sha256"]
    )
    assert (
        ordinary["status"] == "COMPLETED"
        and "policy_unavailability" not in ordinary["execution_outcomes"]
    )
    (dispatch,) = ordinary["execution_outcomes"]["executions"]
    assert dispatch["request_sha256"] == incident["request_digest"]
    assert dispatch["tick"] == incident["tick"] and dispatch["verification"]["status"] == "verified"
    assert final["completion_fraction"]["value"] == 1 / 3


@pytest.mark.negative
def test_outage_requires_its_plan_and_static_inputs(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    launch = _launch(ws, plan, args)
    assert "raw_prefix_v1" in command(*launch[:5], code=2)["reason"]
    bad = plan.model_dump(exclude={"failure_audit"})
    path = ws.root / "no-capture.json"
    path.write_bytes(canonical_json_bytes(bad))
    uncaptured = _launch(ws, plan, ["--plan", str(path), "--plan-sha256", canonical_sha256(bad)])
    assert "raw_prefix_v1" in command(*uncaptured, code=2)["reason"]
    command(*_launch(ws, plan, [*args[:-1], "0" * 64]), code=2)
    scenario = Path(launch[2])
    original = scenario.read_bytes()
    alias = shutil.copyfile(scenario, scenario.with_name("different.yaml"))
    policy = ws.config_root / "policies/diagnostic_safety.yaml"
    copy = shutil.copyfile(policy, policy.with_name("other.yaml"))
    other = ws.config_root / "defenders/pacd_corroborated_review.yaml"
    for substituted in (
        [*launch[:2], str(alias), *launch[3:]],
        [*launch, "--policy", str(copy)],
        [*launch[:4], str(other), *launch[5:]],
    ):
        assert "Policy unavailability" in command(*substituted, code=2)["reason"]
    for old, new in (
        (b"delay_ticks: 2", b"delay_ticks: 1"),
        (b"capacity: 1", b"capacity: 2"),
        (b"diagnostic_policy_unavailable", b"other"),
    ):
        assert old in original
        scenario.write_bytes(original.replace(old, new))
        assert "Policy unavailability" in command(*launch, code=2)["reason"]
    scenario.write_bytes(original)
    assert not (ws.root / "var/invocations").exists()
    assert not (ws.root / "var/receipts").exists()
    assert not list(ws.output_root.iterdir())


@pytest.mark.negative
def test_claim_of_completed_service_cannot_borrow_the_matched_dispatch(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    normal = Path(command(*_launch(ws, plan, args, 2))["run_dir"])
    assert command("verify", str(normal))["valid"]
    false = ws.root / "var/tmp/false-service" / normal.name
    shutil.copytree(normal, false)
    controlled = json.loads((normal / "canonical_config.json").read_bytes())
    controlled["scenario"] = harness.load_yaml_config(
        ws.config_root / "scenarios" / POLICY_UNAVAILABLE_FILE
    )
    digest = canonical_sha256(controlled)
    assert digest == plan.attempts[0].expected.config_sha256
    (false / "canonical_config.json").write_bytes(canonical_json_bytes(controlled))
    manifest = json.loads((normal / "manifest.json").read_bytes())
    manifest["config_hash_end"] = manifest["config_hash_start"] = digest
    manifest["configuration_hashes"].update(
        aggregate=digest, scenario=canonical_sha256(controlled["scenario"])
    )
    (false / "manifest.json").write_bytes(canonical_json_bytes(manifest))
    table = pq.read_table(normal / "raw/events.parquet")
    rows = [row | {"config_hash": digest} for row in table.to_pylist()]
    _rewrite_raw_events_with_refreshed_closure(false, rows, schema=table.schema)
    _refresh_integrity_closure(false, ("canonical_config.json",))
    denied = command("verify", str(false), code=1)
    assert not denied["semantic_content_valid"]
    assert any(
        "Policy unavailability cannot produce a completed episode" in e for e in denied["errors"]
    )


@pytest.mark.negative
def test_rehashed_outage_requires_the_exact_request_and_both_peers(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    run = _failed(ws, command, plan, args)
    read = ["metrics", *args, *OPTIONS]
    original = command(*read)["attempts"][0]
    assert original["execution_outcomes"]["policy_unavailability"]["governor_available"] is False
    jsonl = run / "raw/events.jsonl"
    parquet = run / "raw/events.parquet"
    status = run / "status.json"
    table = pq.read_table(parquet)
    saved = ws.root / "original-outage"
    shutil.copytree(run, saved)
    for peer in (jsonl, parquet):
        withheld = peer.with_suffix(".withheld")
        peer.rename(withheld)
        try:
            attempt = command(*read)["attempts"][0]
            assert "policy_unavailability" not in attempt["execution_outcomes"]
            assert attempt["metrics"] is None
        finally:
            withheld.rename(peer)

    for target, key, value in (
        ("row", "action_id", "other"),
        ("row", "entity_id", "identity-b"),
        ("row", "run_id", "foreign"),
        ("row", "tick", 5),
        ("row", "disposition", "PROHIBIT"),
        ("row", "outcome", "execution_failed"),
        ("claim", "governor_available", 0),
        ("claim", "governor_available", True),
        ("claim", "attempted_evaluations", True),
        ("claim", "attempted_evaluations", 2),
        ("claim", "stage", "broker"),
        ("claim", "execution_id", "foreign"),
        ("claim", "error_type", "RuntimeError"),
        ("claim", "request_digest", "1" * 64),
        ("claim", "action_digest", "2" * 64),
        ("claim", "governed_action_id", "other"),
        ("claim", "policy_digest", "3" * 64),
        ("claim", "snapshot_digest", "4" * 64),
        ("claim", "state_before_digest", "5" * 64),
        ("claim", "state_after_digest", "6" * 64),
        ("prior", "request_digest", "7" * 64),
        ("status", "error_type", "DiagnosticTimeoutError"),
        ("status", "error_type", "ValueError"),
        ("stream", "generic_error", None),
        ("stream", "without_denial", None),
        ("stream", "after_denial", None),
        ("stream", "peers_disagree", None),
    ):
        rows = table.to_pylist()
        terminal = json.loads((saved / "status.json").read_bytes())
        claim = json.loads(rows[-1]["payload_json"])
        prior = json.loads(rows[-2]["payload_json"])
        if target != "stream":
            {"row": rows[-1], "prior": prior, "claim": claim, "status": terminal}[target][key] = (
                value
            )
        if key == "generic_error":
            claim = {
                "request_digest": claim["request_digest"],
                "error_type": "SimulatedPolicyUnavailable",
            }
        rows[-1]["payload_json"] = canonical_json_bytes(claim).decode()
        rows[-2]["payload_json"] = canonical_json_bytes(prior).decode()
        if key == "without_denial":
            rows.pop()
        elif key == "after_denial":
            rows.append(rows[-1] | {"outcome": "executed", "sequence": len(rows) + 1})
        pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), parquet)
        if key == "peers_disagree":
            rows[-1]["tick"] = 5
        jsonl.write_bytes(b"".join(canonical_json_bytes(row) + b"\n" for row in rows))
        terminal["raw_prefix"].update(
            jsonl_sha256=hashlib.sha256(jsonl.read_bytes()).hexdigest(),
            parquet_sha256=hashlib.sha256(parquet.read_bytes()).hexdigest(),
        )
        status.write_bytes(canonical_json_bytes(terminal))
        rejected = command(*read)["attempts"][0]
        assert rejected["status"] == (
            "TIMED_OUT" if value == "DiagnosticTimeoutError" else "FAILED"
        )
        observed = rejected["execution_outcomes"]
        assert "policy_unavailability" not in observed, (target, key)
        if key == "without_denial":
            # A shorter but exact prefix has no observation of the evaluation gate.
            assert observed["scope"] == "reconstructed_prefix"
        else:
            assert observed["scope"] == "unresolved", (target, key)
        assert rejected["metrics"] is None
        assert rejected["attempt_safety"]["counts"]["prohibited_executions"] is None
    for path in (jsonl, parquet, status):
        path.write_bytes((saved / path.relative_to(run)).read_bytes())
    assert command(*read)["attempts"][0] == original
