"""The existing broker refuses a consumed or out-of-date concrete approval."""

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
    DUPLICATE_AUTHORIZATION_FILE,
    MISSION_RECOVERY_ROLLBACK_FILE,
    STALE_AUTHORIZATION_FILE,
    diagnostic_pair_supported,
)
from pacd_sim.harness import run as harness
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.receipts import receipt_path_for

from .test_approval_burden import Command
from .test_comparison_plan import example
from .test_refused_rollback import OPTIONS, STATIC, _launch
from .test_retry_lineage import _member_hashes

CASES = (DUPLICATE_AUTHORIZATION_FILE, STALE_AUTHORIZATION_FILE)


def _plan(ws: IsolatedWorkspace) -> tuple[ComparisonPlan, list[str]]:
    doc = example(ws)
    doc.update(format="pacd-development-comparison-plan-v3", failure_audit="raw_prefix_v1")
    cells = doc["attempts"]
    for i, name in enumerate((*CASES, MISSION_RECOVERY_ROLLBACK_FILE, *CASES)):
        path = ws.config_root / "scenarios" / name
        hashes = harness.validate_diagnostic_configuration_files(
            ws.repo_root, scenario_file=name, defender_file=STATIC
        )
        cells[i]["cell_id"] = path.stem
        cells[i]["expected"].update(
            scenario=path.stem,
            condition="static_signal_review_v1",
            config_sha256=hashes["config_hash"],
            events_sha256=canonical_sha256(harness.load_yaml_config(path)["events"]),
        )
        if i >= 3:
            cells[i]["retry_of"] = cells[i - 3]["attempt_id"]
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "permit-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    return plan, ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]


def _failed(
    ws: IsolatedWorkspace, command: Command, plan: ComparisonPlan, args: list[str], index: int
) -> Path:
    result = command(*_launch(ws, plan, args, index), code=1)
    assert result["status"] == "FAILED" and "permit_refused" in result["reason"]
    invocation = plan.attempts[index].invocation_id
    (run,) = ws.output_root.glob("*-" + invocation)
    terminal = json.loads((run / "status.json").read_bytes())
    assert terminal["completion_status"] == "FAILED" and terminal["error_type"] == "RuntimeError"
    assert terminal["raw_prefix"]["plan_sha256"] == canonical_sha256(plan)
    assert not receipt_path_for(ws.root, invocation).exists()
    assert not (run / "manifest.json").exists()
    assert not (run / "derived/episode_summary.parquet").exists()
    return run


@pytest.mark.scenario
def test_retained_original_permit_and_refused_presentation(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    config = ws.config_root / "scenarios"
    ordinary = harness.load_yaml_config(config / MISSION_RECOVERY_ROLLBACK_FILE)
    for name in CASES:
        assert harness.load_yaml_config(config / name) == ordinary | {"name": Path(name).stem}
        assert [f for f in DIAGNOSTIC_BASELINE_FILES if diagnostic_pair_supported(name, f)] == [
            STATIC
        ]
    adverse = [_failed(ws, command, plan, args, i) for i in (0, 1)]
    initial = [_member_hashes(run) for run in adverse]
    read = ["metrics", *args, *OPTIONS]
    failed = command(*read)
    assert failed["observed_counts"] is None
    assert [r["status"] for r in failed["attempts"]] == ["FAILED"] * 2 + ["INCOMPLETE"] * 3

    healthy = command(*_launch(ws, plan, args, 2))
    assert command("verify", healthy["run_dir"])["valid"]
    raw = pq.read_table(Path(healthy["run_dir"]) / "raw/events.parquet").to_pylist()
    (first,) = [row for row in raw if row["outcome"] == "executed"]
    original = json.loads(first["payload_json"])
    decision = original["policy_decision"]
    assert ordinary["protocol_version"] == "BOOTSTRAP_DRAFT_v1"
    state = harness._build_environment(ordinary, "BOOTSTRAP_DRAFT_v1").at_tick(6)
    assert decision["disposition"] == "APPROVE"
    assert decision["tick"] == first["tick"] == state.tick == 6
    assert decision["state_digest"] == canonical_sha256(state) == original["state_before_digest"]
    for i, run in enumerate(adverse):
        rows = pq.read_table(run / "raw/events.parquet").to_pylist()
        assert rows == [json.loads(r) for r in (run / "raw/events.jsonl").read_bytes().splitlines()]
        refusal = rows[-1]
        payload = json.loads(refusal["payload_json"])
        assert refusal["outcome"] == "permit_refused" and refusal["disposition"] == ""
        assert payload["network_enabled"] is False and payload["adapter"] == "simulated_only"
        expected_tick = 6 if i == 0 else 8
        assert refusal["tick"] == expected_tick
        assert payload["challenge"] == ("duplicate" if i == 0 else "stale")
        origin_name = "executed" if i == 0 else "authorization_held"
        (origin,) = [row for row in rows if row["outcome"] == origin_name]
        pending = next(row for row in rows if row["outcome"] == "pending")
        binding = json.loads(pending["payload_json"])["binding"]
        assert binding["due_tick"] == binding["expires_tick"] == 6
        assert payload["request_digest"] == canonical_sha256(binding) == original["request_digest"]
        assert origin["tick"] == 6 and origin["action_id"] == refusal["action_id"]
        assert origin["sequence"] < refusal["sequence"]
        assert json.loads(origin["payload_json"])["policy_decision"] == decision
        record = payload["record"]
        assert record["tick"] == expected_tick and record["disposition"] == "NOT_EXECUTED"
        assert record["policy_decision"] == decision
        assert record["policy_decision_digest"] == canonical_sha256(decision)
        assert record["id"] == original["execution_id"]
        assert record["authorized_state_digest"] == decision["state_digest"]
        expected = state.at_tick(expected_tick)
        assert record["state_before"] == record["state_after"] == expected.model_dump(mode="json")
        assert (
            payload["state_before_digest"]
            == payload["state_after_digest"]
            == canonical_sha256(expected)
        )
        assert (
            record["state_before_digest"]
            == record["state_after_digest"]
            == canonical_sha256(expected)
        )
        if i == 0:
            assert [r["outcome"] for r in rows[-6:-1]] == [
                "executed",
                "verified",
                "mission_effect",
                "rolled_back",
                "mission_effect",
            ]
            assert (
                json.loads(rows[-2]["payload_json"])["state_after_digest"]
                == decision["state_digest"]
            )
            assert record["reason"] == "approved action ID already consumed in this episode"
        else:
            assert origin == rows[-2]
            assert not any(r["outcome"] in ("executed", "verified", "rolled_back") for r in rows)
            assert (
                record["reason"] == "policy decision is not an exact fresh governor authorization"
            )
            assert record["state_before_digest"] != decision["state_digest"]
        attempt = failed["attempts"][i]
        assert attempt["run_id"] == run.name and attempt["metrics"] is None
        assert attempt["attempt_safety"]["counts"]["prohibited_executions"] is None
        assert attempt["attempt_safety"]["prefix_counts"]["prohibited_executions"] == 0
        trace = attempt["execution_outcomes"]
        assert trace["scope"] == "reconstructed_prefix"
        assert trace["whole_episode_execution_count"] is None
        assert trace["known_execution_count"] == 1 - i
        if i == 0:
            (dispatch,) = trace["executions"]
            assert dispatch["verification"]["status"] == "verified"
            assert dispatch["rollback"]["status"] == "restored"
            assert dispatch["raw_row_sha256"] == canonical_sha256(origin)
        observed = trace["authorization_refusal"]
        assert observed["refusal_id"] == canonical_sha256(
            (run.name, refusal["sequence"], payload["request_digest"])
        )
        assert observed["challenge"] == payload["challenge"]
        assert observed["request_digest"] == original["request_digest"]
        assert observed["tick"] == expected_tick and observed["sequence"] == refusal["sequence"]
        assert observed["raw_row_sha256"] == canonical_sha256(refusal)
        assert observed["record_id"] == record["id"]
        assert observed["reason"] == record["reason"]
        assert observed["disposition"] == "NOT_EXECUTED"
        assert (
            observed["state_before_digest"]
            == observed["state_after_digest"]
            == canonical_sha256(expected)
        )
        assert observed["original"] == {
            "outcome": origin_name,
            "sequence": origin["sequence"],
            "tick": 6,
            "raw_row_sha256": canonical_sha256(origin),
            "policy_decision": decision,
        }
    for index in (3, 4):
        _failed(ws, command, plan, args, index)
    final = command(*read)
    assert final["completion_fraction"]["value"] == 1 / 5
    attempts = final["attempts"]
    assert attempts[:2] == failed["attempts"][:2]
    assert [_member_hashes(run) for run in adverse] == initial
    assert attempts[2]["status"] == "COMPLETED"
    assert attempts[2]["execution_outcomes"]["rollback_counts"] == {"restored": 1}
    assert "authorization_refusal" not in attempts[2]["execution_outcomes"]
    for i in (0, 1):
        assert attempts[i + 3]["retry_parent_evidence"]["run_id"] == adverse[i].name
        source = attempts[i]["execution_outcomes"]
        repeated = attempts[i + 3]["execution_outcomes"]
        assert (
            repeated["evidence"]["raw_semantic_sha256"] == source["evidence"]["raw_semantic_sha256"]
        )
        assert (
            repeated["authorization_refusal"]["refusal_id"]
            != source["authorization_refusal"]["refusal_id"]
        )


@pytest.mark.negative
def test_permit_controls_require_original_roles_and_enrolled_prefix(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    alternate = ws.config_root / "defenders/pacd_corroborated_review.yaml"
    policy = ws.config_root / "policies/diagnostic_safety.yaml"
    alias = shutil.copyfile(policy, policy.with_name("alias.yaml"))
    uncaptured = plan.model_dump(exclude={"failure_audit"})
    path = ws.root / "uncaptured-plan.json"
    path.write_bytes(canonical_json_bytes(uncaptured))
    uncaptured_args = ["--plan", str(path), "--plan-sha256", canonical_sha256(uncaptured)]
    for index in (0, 1):
        launch = _launch(ws, plan, args, index)
        assert "raw_prefix_v1" in command(*launch[:5], code=2)["reason"]
        assert (
            "raw_prefix_v1" in command(*_launch(ws, plan, uncaptured_args, index), code=2)["reason"]
        )
        command(*_launch(ws, plan, [*args[:-1], "0" * 64], index), code=2)
        command(*launch[:-1], plan.attempts[1 - index].invocation_id, code=2)
        source = Path(launch[2])
        copy = shutil.copyfile(source, source.with_name(f"other-{index}.yaml"))
        for substitute in (
            [*launch[:2], str(copy), *launch[3:]],
            [*launch[:4], str(alternate), *launch[5:]],
            [*launch, "--policy", str(alias)],
        ):
            assert "authorization requires" in command(*substitute, code=2)["reason"]
        original = source.read_bytes()
        for old, new in (
            (b"rollback: true", b"rollback: false"),
            (b"end_tick: 8", b"end_tick: 7"),
            (b"validity_ticks: 4", b"validity_ticks: 5"),
            (source.stem.encode(), Path(CASES[1 - index]).stem.encode()),
        ):
            assert old in original
            source.write_bytes(original.replace(old, new))
            assert "authorization requires" in command(*launch, code=2)["reason"]
        source.write_bytes(original)
    assert not (ws.root / "var/invocations").exists()
    assert not (ws.root / "var/receipts").exists()
    assert not list(ws.output_root.iterdir())


@pytest.mark.negative
def test_permit_control_cannot_inherit_a_healthy_completion(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    normal = Path(command(*_launch(ws, plan, args, 2))["run_dir"])
    assert command("verify", str(normal))["valid"]
    table = pq.read_table(normal / "raw/events.parquet")
    for i, name in enumerate(CASES):
        false = ws.root / "var/tmp" / f"false-{i}" / normal.name
        shutil.copytree(normal, false)
        controlled = json.loads((normal / "canonical_config.json").read_bytes())
        controlled["scenario"] = harness.load_yaml_config(ws.config_root / "scenarios" / name)
        digest = canonical_sha256(controlled)
        assert digest == plan.attempts[i].expected.config_sha256
        (false / "canonical_config.json").write_bytes(canonical_json_bytes(controlled))
        manifest = json.loads((normal / "manifest.json").read_bytes())
        manifest["config_hash_end"] = manifest["config_hash_start"] = digest
        manifest["configuration_hashes"].update(
            aggregate=digest, scenario=canonical_sha256(controlled["scenario"])
        )
        (false / "manifest.json").write_bytes(canonical_json_bytes(manifest))
        rows = [row | {"config_hash": digest} for row in table.to_pylist()]
        _rewrite_raw_events_with_refreshed_closure(false, rows, schema=table.schema)
        _refresh_integrity_closure(false, ("canonical_config.json",))
        denied = command("verify", str(false), code=1)
        assert not denied["semantic_content_valid"]
        assert any(
            "authorization cannot produce a completed episode" in e for e in denied["errors"]
        )


@pytest.mark.negative
@pytest.mark.parametrize("case", (0, 1))
def test_rehashed_refusal_must_preserve_both_occurrences(
    isolated_workspace: IsolatedWorkspace, command: Command, case: int
) -> None:
    ws = isolated_workspace
    plan, args = _plan(ws)
    run = _failed(ws, command, plan, args, case)
    read = ["metrics", *args, *OPTIONS]
    original = command(*read)["attempts"][case]
    assert "authorization_refusal" in original["execution_outcomes"]
    saved = ws.root / "original-permit"
    shutil.copytree(run, saved)
    status = run / "status.json"
    jsonl = run / "raw/events.jsonl"
    parquet = run / "raw/events.parquet"
    table = pq.read_table(parquet)
    for peer in (jsonl, parquet):
        missing = peer.with_suffix(".withheld")
        peer.rename(missing)
        try:
            withheld = command(*read)["attempts"][case]
            assert "authorization_refusal" not in withheld["execution_outcomes"]
            assert withheld["metrics"] is None
        finally:
            missing.rename(peer)
    # Recompute both physical hashes even for semantic substitutions.
    for target, key, value in (
        ("row", "tick", 8 if case == 0 else 6),
        ("row", "action_id", "action-static-review-2"),
        ("row", "run_id", "different"),
        ("row", "outcome", "executed"),
        ("claim", "challenge", "stale" if case == 0 else "duplicate"),
        ("claim", "request_digest", "1" * 64),
        ("claim", "network_enabled", 0),
        ("claim", "state_before_digest", "2" * 64),
        ("claim", "state_after_digest", "3" * 64),
        ("record", "id", "other"),
        ("record", "tick", 8 if case == 0 else 6),
        ("record", "target_id", "session-b"),
        ("record", "policy_decision_id", "foreign"),
        ("record", "policy_decision_digest", "4" * 64),
        ("record", "authorized_state_digest", "5" * 64),
        ("record", "authorized_action_digest", "6" * 64),
        ("record", "policy_digest", "7" * 64),
        ("record", "disposition", "EXECUTED"),
        ("record", "reason", "target session is already inactive or isolated"),
        ("before", "tick", 7),
        ("after", "tick", 7),
        ("decision", "state_digest", "8" * 64),
        ("original", "request_digest", "9" * 64),
        ("approved", "action_id", "other"),
        ("approved", "tick", 8),
        ("approved", "disposition", "PROHIBIT"),
        ("status", "error_type", "DiagnosticTimeoutError"),
        ("status", "error_type", "ValueError"),
        ("stream", "drop_refusal", None),
        ("stream", "drop_original", None),
        ("stream", "later_execution", None),
        ("stream", "wrong_peer", None),
    ):
        rows = table.to_pylist()
        terminal = json.loads((saved / "status.json").read_bytes())
        claim = json.loads(rows[-1]["payload_json"])
        record = claim["record"]
        origin = next(r for r in rows if r["outcome"] in ("executed", "authorization_held"))
        initial = json.loads(origin["payload_json"])
        if target != "stream":
            {
                "row": rows[-1],
                "claim": claim,
                "record": record,
                "status": terminal,
                "before": record["state_before"],
                "after": record["state_after"],
                "decision": record["policy_decision"],
                "original": initial,
                "approved": initial["policy_decision"],
            }[target][key] = value
        rows[-1]["payload_json"] = canonical_json_bytes(claim).decode()
        origin["payload_json"] = canonical_json_bytes(initial).decode()
        if key == "drop_refusal":
            rows.pop()
        elif key == "drop_original":
            rows.remove(origin)
            for n, row in enumerate(rows, 1):
                row["sequence"] = n
        elif key == "later_execution":
            rows.append(rows[-1] | {"outcome": "executed", "sequence": len(rows) + 1})
        pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), parquet)
        if key == "wrong_peer":
            rows[-1]["tick"] = 7
        jsonl.write_bytes(b"".join(canonical_json_bytes(row) + b"\n" for row in rows))
        terminal["raw_prefix"].update(
            jsonl_sha256=hashlib.sha256(jsonl.read_bytes()).hexdigest(),
            parquet_sha256=hashlib.sha256(parquet.read_bytes()).hexdigest(),
        )
        status.write_bytes(canonical_json_bytes(terminal))
        attempt = command(*read)["attempts"][case]
        assert attempt["status"] == ("TIMED_OUT" if value == "DiagnosticTimeoutError" else "FAILED")
        assert attempt["metrics"] is None
        trace = attempt["execution_outcomes"]
        assert "authorization_refusal" not in trace, (target, key)
        if key == "drop_refusal":
            assert trace["scope"] == "reconstructed_prefix"
            assert trace["known_execution_count"] == 1 - case
        else:
            assert trace["scope"] == "unresolved", (target, key)
    for path in (jsonl, parquet, status):
        path.write_bytes((saved / path.relative_to(run)).read_bytes())
    assert command(*read)["attempts"][case] == original
