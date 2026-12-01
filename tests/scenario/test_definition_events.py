"""Raw scenario, condition and policy identities survive positive and adverse execution."""

import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.audit.writer import DEFINITION_EVENT_SCHEMA
from pacd_sim.constants import DEFINITION_EVENT_FILE, STALE_SERVICE_REVIEW_FILE
from pacd_sim.metrics.summarize import summary_from_raw_table
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("scenario", "baseline"),
    [
        ("diagnostic_identity_smoke.yaml", "diagnostic_baseline.yaml"),
        (STALE_SERVICE_REVIEW_FILE, "static_review.yaml"),
        (STALE_SERVICE_REVIEW_FILE, "pacd_corroborated_review.yaml"),
    ],
)
def test_definition_identifiers_on_both_raw_peers(
    isolated_workspace: IsolatedWorkspace, command: Command, scenario: str, baseline: str
) -> None:
    ws = isolated_workspace
    args = [
        "diagnostic",
        "--scenario",
        str(ws.config_root / "scenarios" / scenario),
        "--baseline",
        str(ws.config_root / "defenders" / baseline),
        "--metrics",
        str(ws.config_root / "metrics" / DEFINITION_EVENT_FILE),
    ]
    result = command(*args)
    run = Path(result["run_dir"])
    report = command("verify", str(run), "--show-episode-provenance", "--show-policy-trace")
    assert report["valid"] and report["reportable"] is False
    config = json.loads((run / "canonical_config.json").read_bytes())
    table = pq.read_table(run / "raw/events.parquet")
    assert table.schema.equals(DEFINITION_EVENT_SCHEMA, check_metadata=True)
    rows = table.to_pylist()
    assert (run / "raw/events.jsonl").read_bytes().splitlines() == [
        canonical_json_bytes(row) for row in rows
    ]
    for field, src, role in (
        ("scenario_id", "scenario", "scenario"),
        ("condition_id", "baseline_definition", "condition"),
    ):
        digest = hashlib.sha256(
            json.dumps(
                config[src], sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()
        ).hexdigest()
        assert (
            {r[field] for r in rows} == {digest} == {report["episode_provenance"][role]["sha256"]}
        )
    version = report["policy_trace"]["effective_policy"]["policy_version"]
    assert {row["code_commit"] for row in rows} == {report["episode_provenance"]["code_commit"]}
    action_sequences = {f["sequence"] for f in report["policy_trace"]["facts"]}
    for row in rows:
        assert row["policy_version"] == (version if row["action_id"] else "")
        if row["sequence"] in action_sequences:
            assert row["policy_version"] == version
    if baseline == "static_review.yaml":
        assert any(r["outcome"] == "unauthorized" and r["policy_version"] == version for r in rows)
    if baseline == "diagnostic_baseline.yaml":
        assert any(r["disposition"] == "PROHIBIT" and r["policy_version"] == version for r in rows)
        for field, everywhere in (
            ("code_commit", False),
            ("policy_version", False),
            ("policy_version", True),
        ):
            changed = [dict(r) for r in rows]
            for r in changed:
                if r["action_id"]:
                    r[field] = "a" * 40 if field == "code_commit" else "mismatched_policy"
                    if not everywhere:
                        break
            with pytest.raises(ValueError, match="mix|policy version"):
                summary_from_raw_table(pa.Table.from_pylist(changed, schema=table.schema))
    repeat = command(*args)
    assert repeat["raw_semantic_hash"] == result["raw_semantic_hash"]
    assert repeat["summary_semantic_hash"] == result["summary_semantic_hash"]


@pytest.mark.reproducibility
@pytest.mark.parametrize("field", ["scenario_id", "condition_id", "policy_version", "code_commit"])
def test_rehashed_substitution_cannot_enter_the_planned_cell(
    isolated_workspace: IsolatedWorkspace, command: Command, field: str
) -> None:
    from pacd_sim.harness.run import validate_diagnostic_configuration_files

    from .test_comparison_plan import example

    ws = isolated_workspace
    root = ws.config_root
    doc = example(ws)
    cfg = validate_diagnostic_configuration_files(ws.repo_root, metric_file=DEFINITION_EVENT_FILE)
    for attempt in doc["attempts"]:
        attempt["expected"]["config_sha256"] = cfg["config_hash"]
    path = ws.root / "identified-plan.json"
    path.write_bytes(canonical_json_bytes(doc))
    options = ["--plan", str(path), "--plan-sha256", canonical_sha256(doc)]
    run = Path(
        command(
            "diagnostic",
            *options,
            "--invocation-id",
            doc["attempts"][0]["invocation_id"],
            "--metrics",
            str(root / "metrics" / DEFINITION_EVENT_FILE),
        )["run_dir"]
    )
    assert command("metrics", *options)["attempts"][0]["status"] == "COMPLETED"
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    # All raw peers and content indexes agree on a well-shaped alternative.
    for row in rows:
        if field != "policy_version" or row["action_id"]:
            row[field] = {"policy_version": "other_policy_v1", "code_commit": "b" * 40}.get(
                field, "a" * 64
            )
    _rewrite_raw_events_with_refreshed_closure(run, rows, schema=DEFINITION_EVENT_SCHEMA)
    checked = command("verify", str(run), "--show-policy-trace", code=1)
    assert not checked["semantic_content_valid"] and any(field in e for e in checked["errors"])
    assert "policy_trace" not in checked
    report = command("metrics", *options)
    assert report["attempts"][0]["status"] == "INVALID" and report["observed_counts"] is None
    assert len(report["attempts"]) == len(doc["attempts"])
