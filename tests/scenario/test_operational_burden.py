"""Recompute proposal counts, simulated waits and measured process samples from separate sources."""

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import RESOURCE_METRIC_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_paired_coordination import launch, paired_plan


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("scenario", "condition"),
    [
        ("diagnostic_identity_smoke", "diagnostic_baseline"),
        ("diagnostic_review_override_veto", "static_review"),
        ("diagnostic_review_override_retain", "static_review"),
    ],
)
def test_verified_operational_burden(
    isolated_workspace: IsolatedWorkspace, command: Command, scenario: str, condition: str
) -> None:
    cfg = isolated_workspace.config_root
    root = Path(
        command(
            "diagnostic",
            "--scenario",
            str(cfg / "scenarios" / (scenario + ".yaml")),
            "--baseline",
            str(cfg / "defenders" / (condition + ".yaml")),
        )["run_dir"]
    )
    before = command("metrics", str(root))
    output = command("metrics", str(root), "--operational-burden")
    assert output["metrics_sha256"] == canonical_sha256(output["metrics"])
    burden = output["metrics"].pop("operational_burden")
    assert output["metrics"] == before["metrics"]
    manifest = json.loads((root / "manifest.json").read_bytes())
    assert (burden["run_id"], burden["config_sha256"], burden["raw_semantic_sha256"]) == (
        root.name,
        manifest["config_hash_start"],
        manifest["raw_semantic_hash"],
    )
    rows = pq.read_table(root / "raw/events.parquet").to_pylist()
    candidates = [r for r in rows if r["event_type"] == "candidate_action"]
    observed = [
        r
        for r in candidates
        if json.loads(r["payload_json"])["proposer"] != "diagnostic-safety-probe"
    ]
    proposals = burden["proposals"]
    assert proposals["submitted_candidate_count"] == len(observed)
    assert proposals["diagnostic_probe_count"] == len(candidates) - len(observed)
    assert [r["raw_row_sha256"] for r in proposals["submissions"]] == [
        canonical_sha256(r) for r in observed
    ]
    assert proposals["specialist_offer_count"] is None
    process = burden["process"]
    assert (
        process["episode_cpu_ns"]
        is process["peak_resident_bytes"]
        is process["decision_samples"]
        is None
    )
    assert process["scope"] == "not_recorded"
    review = burden["simulated_review"]
    if condition == "diagnostic_baseline":
        assert review["scope"] == "queue_not_modeled" and review["request_count"] is None
        return
    queue = [r for r in rows if r["event_type"] == "guarded_review"]
    admissions = {
        json.loads(r["payload_json"])["request_digest"]: r
        for r in queue
        if r["outcome"] == "pending"
    }
    terminals = {
        json.loads(r["payload_json"])["request_digest"]: r
        for r in queue
        if r["outcome"] in {"approved", "denied", "expired"}
    }
    assert review["request_count"] == len(admissions)
    assert review["resolved_wait_denominator"] == len(terminals)
    assert review["observed_request_ticks"] == sum(
        (terminals[key]["tick"] if key in terminals else rows[-1]["tick"]) - first["tick"]
        for key, first in admissions.items()
    )
    assert review["override_count"] == sum(
        json.loads(r["payload_json"])["direction"] == "approve_to_deny"
        for r in queue
        if r["outcome"] == "override_assessment"
    )
    combined = command("metrics", str(root), "--approval-burden", "--operational-burden")
    assert combined["metrics"]["operational_burden"] == burden
    assert (
        combined["metrics"]["guarded_review"]["approval_burden"]["requests"] == review["requests"]
    )


@pytest.mark.reproducibility
def test_retained_worker_samples_have_identical_pinned_and_single_projections(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    source = paired_plan(ws, RESOURCE_METRIC_FILE)
    plan = ComparisonPlan.model_validate(source)
    path = ws.root / "worker-burden-plan.json"
    path.write_bytes(canonical_json_bytes(plan))
    pin = canonical_sha256(plan)
    run = Path(
        launch(ws, command, path, pin, source["attempts"][0], metric_file=RESOURCE_METRIC_FILE)[
            "run_dir"
        ]
    )
    args = ["metrics", "--plan", str(path), "--plan-sha256", pin]
    view = command(*args, "--operational-burden")
    one = command("metrics", str(run), "--operational-burden")["metrics"]["operational_burden"]
    row = view["attempts"][0]
    assert row["metrics"]["operational_burden"] == one and row[
        "metrics_sha256"
    ] == canonical_sha256(row["metrics"])
    assert all(r["metrics"] is None for r in view["attempts"][1:])
    register = {
        "format": "pacd-attempt-register-v1",
        "attempts": [
            {"attempt_id": a.attempt_id, "invocation_id": a.invocation_id, "seed": a.seed}
            for a in plan.attempts
        ],
    }
    reg = ws.root / "worker-burden-register.json"
    reg.write_bytes(canonical_json_bytes(register))
    assert (
        command(
            "metrics",
            "--register",
            str(reg),
            "--register-sha256",
            canonical_sha256(register),
            "--operational-burden",
        )["attempts"][0]["metrics"]["operational_burden"]
        == one
    )
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    raw = pq.read_table(run / "raw/events.parquet").to_pylist()
    proc = one["process"]
    record = manifest["worker_resources"]
    assert proc["resource_record_sha256"] == canonical_sha256(record)
    assert (
        proc["episode_cpu_ns"] == record["episode_cpu_ns"]
        and proc["cpu_unit"] == "process_nanoseconds"
    )
    assert (
        proc["peak_method"] == "unavailable_shared_process" and proc["peak_resident_bytes"] is None
    )
    assert proc["decision_samples"] == record["decisions"]
    assert all(
        d["row_sha256"] == canonical_sha256(raw[d["sequence"] - 1])
        for d in proc["decision_samples"]
    )
    ballots = [
        json.loads(r["payload_json"])["specialist_review"]
        for r in raw
        if r["event_type"] == "baseline_decision"
    ]
    assert one["proposals"]["specialist_offer_count"] == sum(
        len(b["offered_action_ids"]) for b in ballots
    )
    manifest["worker_resources"]["episode_cpu_ns"] += 1
    manifest_path.write_bytes(canonical_json_bytes(manifest))
    assert "metrics" not in command("metrics", str(run), "--operational-burden", code=1)
    assert command(*args, "--operational-burden")["attempts"][0]["metrics"] is None
