"""Separate raw-derived initial rulings, simulated human dispositions and episode occurrence."""

import csv
import json
from copy import deepcopy
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.constants import (
    ACCOUNTING_METRIC_FILE,
    MODE_METRIC_FILE,
    REGISTRY_METRIC_FILE,
    SERVICE_INTERRUPTION_FILE,
)
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.metrics.summarize import (
    ACCOUNTING_SUMMARY_SCHEMA,
    summary_from_raw_table,
    write_episode_summary,
)
from pacd_sim.reproducibility.evidence_validation import _select_controlled_yaml
from pacd_sim.reproducibility.manifest import semantic_summary_hash
from pacd_sim.reproducibility.verify import verify_run_with_summary

from .test_approval_burden import Command
from .test_identified_summary import _digest


@pytest.mark.parametrize("filename", [REGISTRY_METRIC_FILE, MODE_METRIC_FILE])
def test_older_producer_can_resolve_native_metric_without_newer_fixture(
    isolated_workspace: IsolatedWorkspace, filename: str
) -> None:
    folder = isolated_workspace.config_root / "metrics"
    (folder / ACCOUNTING_METRIC_FILE).rename(folder / "later-reader-only.yaml")
    original = load_yaml_config(folder / filename)
    assert _select_controlled_yaml(
        folder, (ACCOUNTING_METRIC_FILE, filename), _digest(original), "metric_definition"
    ) == (filename, original)


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    ("scenario", "baseline", "initial", "review"),
    [
        ("diagnostic_identity_smoke.yaml", "diagnostic_baseline.yaml", (1, 1, 1), (0, 0, 0, 0)),
        ("diagnostic_review_override_veto.yaml", "static_review.yaml", (0, 2, 0), (0, 1, 0, 1)),
        (SERVICE_INTERRUPTION_FILE, "static_review.yaml", (0, 2, 0), (1, 0, 0, 1)),
    ],
)
def test_native_episode_accounting(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    baseline: str,
    initial: tuple[int, ...],
    review: tuple[int, ...],
) -> None:
    ws = isolated_workspace
    opts = [
        "diagnostic",
        "--metrics",
        str(ws.config_root / "metrics" / ACCOUNTING_METRIC_FILE),
        "--scenario",
        str(ws.config_root / "scenarios" / scenario),
        "--baseline",
        str(ws.config_root / "defenders" / baseline),
    ]
    root = Path(command(*opts)["run_dir"])
    checked = command("verify", str(root), "--show-policy-trace")
    trace = checked["policy_trace"]
    csv_path = root / "derived/episode_summary.csv"
    pq_path = root / "derived/episode_summary.parquet"
    table = pq.read_table(pq_path)
    assert table.schema.equals(ACCOUNTING_SUMMARY_SCHEMA, check_metadata=True)
    (row,) = table.to_pylist()
    assert row["run_id"] == trace["run_id"] == root.name
    assert row["episode_id"] == _digest(
        {"format": "pacd-run-episode-v1", "run_id": root.name, "episode_index": 0}
    )
    assert (
        tuple(
            row[k]
            for k in (
                "initial_approved_count",
                "initial_escalated_count",
                "initial_prohibited_count",
            )
        )
        == initial
    )
    assert (
        tuple(
            row[k]
            for k in (
                "review_approved_count",
                "review_denied_count",
                "review_expired_count",
                "pending_at_horizon_count",
            )
        )
        == review
    )
    assert row["policy_facts_sha256"] == _digest(trace["facts"])
    raw = pq.read_table(root / "raw/events.parquet")
    source = {r["sequence"]: r for r in raw.to_pylist()}
    for fact in trace["facts"]:
        candidate = source[fact["candidate_sequence"]]
        assert (
            candidate["event_type"] == "candidate_action"
            and candidate["action_id"] == fact["candidate_id"]
        )
        if fact["outcome"] == "denied":
            admission = next(
                f
                for f in trace["facts"]
                if f["outcome"] == "pending" and f["request_sha256"] == fact["request_sha256"]
            )
            assert (admission["candidate_sequence"], admission["governed_action_id"]) == (
                fact["candidate_sequence"],
                fact["governed_action_id"],
            )
    assert (
        semantic_summary_hash(csv_path)
        == semantic_summary_hash(pq_path)
        == _digest(
            [
                {
                    k: v
                    for k, v in row.items()
                    if k not in ("summary_semantic_hash", "run_id", "episode_id")
                }
            ]
        )
    )
    with csv_path.open(encoding="utf8", newline="") as stream:
        assert next(csv.DictReader(stream)) == {k: str(v) for k, v in row.items()}
    verified, material = verify_run_with_summary(root, ws.root, repo_root=ws.repo_root)
    assert verified.valid and material is not None
    replay = ws.root / "var/tmp/rebuilt-dispositions"
    write_episode_summary(
        material.episode,
        replay,
        workspace_root=ws.root,
        expected_hashes={
            "episode_summary.csv": material.csv_sha256,
            "episode_summary.parquet": material.parquet_sha256,
        },
    )
    assert (replay / pq_path.name).read_bytes() == pq_path.read_bytes()
    if scenario == "diagnostic_identity_smoke.yaml":
        for field, value in (
            ("authorized_state_digest", None),
            ("policy_decision_digest", "f" * 64),
            ("execution_id", "another-execution"),
            ("network_enabled", 0),
            ("action_type", "different-action-type"),
            ("action_configuration_version", "unrelated-version"),
            ("row_disposition", "PROHIBIT"),
        ):
            rows = raw.to_pylist()
            event = next(r for r in rows if r["event_type"] == "simulated_execution")
            changed = json.loads(event["payload_json"])
            if field == "row_disposition":
                event["disposition"] = value
            else:
                changed[field] = value
            event["payload_json"] = json.dumps(changed, sort_keys=True, separators=(",", ":"))
            with pytest.raises(ValueError, match="candidate authorization"):
                summary_from_raw_table(pa.Table.from_pylist(rows, schema=raw.schema))
    if scenario == SERVICE_INTERRUPTION_FILE:
        for change in (
            {"disposition": "PROHIBIT"},
            {"action_digest": "e" * 64},
            {"tick": 0},
            {"id": "different-ruling"},
            {"state_digest": "f" * 64},
            {"unobserved_prestate": None},
            {"adapter_disposition": "FAILED"},
        ):
            rows = raw.to_pylist()
            event = next(
                r
                for r in rows
                if r["event_type"] == "guarded_review" and r["outcome"] == "executed"
            )
            changed = json.loads(event["payload_json"])
            if "adapter_disposition" in change:
                changed["disposition"] = change["adapter_disposition"]
            elif "unobserved_prestate" in change:
                changed["policy_decision"]["state_digest"] = changed["state_before_digest"] = None
            else:
                changed["policy_decision"].update(change)
            event["payload_json"] = json.dumps(changed, sort_keys=True, separators=(",", ":"))
            with pytest.raises(ValueError):
                summary_from_raw_table(pa.Table.from_pylist(rows, schema=raw.schema))
    if scenario == "diagnostic_review_override_veto.yaml":
        other = Path(command(*opts)["run_dir"])
        (peer,) = pq.read_table(other / "derived" / pq_path.name).to_pylist()
        assert peer["run_id"] != row["run_id"] and peer["episode_id"] != row["episode_id"]
        assert peer["summary_semantic_hash"] == row["summary_semantic_hash"]
        for dest in (csv_path, pq_path):
            dest.write_bytes((other / "derived" / dest.name).read_bytes())
        _refresh_integrity_closure(
            root, ("derived/episode_summary.csv", "derived/episode_summary.parquet")
        )
        assert not command("verify", str(root), code=1)["valid"]
        rows = raw.to_pylist()
        denied = next(
            r for r in rows if r["event_type"] == "guarded_review" and r["outcome"] == "denied"
        )
        payload = json.loads(denied["payload_json"])
        payload["request_digest"] = "0" * 64
        denied["payload_json"] = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with pytest.raises(ValueError, match="originating candidate"):
            summary_from_raw_table(pa.Table.from_pylist(rows, schema=raw.schema))

        for fault in (
            "swapped",
            "action",
            "prohibited",
            "no_initial",
            "new_candidate",
            "early_end",
            "two_terminals",
        ):
            rows = raw.to_pylist()
            admissions = [
                r for r in rows if r["event_type"] == "guarded_review" and r["outcome"] == "pending"
            ]
            initial_row = next(r for r in rows if r["event_type"] == "safety_decision")
            if fault == "swapped":
                admissions[0]["payload_json"], admissions[1]["payload_json"] = (
                    admissions[1]["payload_json"],
                    admissions[0]["payload_json"],
                )
            elif fault == "action":
                package = json.loads(admissions[0]["payload_json"])
                package["binding"]["action"]["id"] = "wrong-admitted-action"
                admissions[0]["payload_json"] = json.dumps(
                    package, sort_keys=True, separators=(",", ":")
                )
            elif fault == "prohibited":
                initial_row["disposition"] = "PROHIBIT"
            elif fault == "no_initial":
                rows.remove(initial_row)
            elif fault == "new_candidate":
                candidate = deepcopy(next(r for r in rows if r["event_type"] == "candidate_action"))
                rows.insert(rows.index(admissions[0]), candidate)
            elif fault == "early_end":
                rows.insert(rows.index(admissions[-1]), rows.pop())
            else:
                rows.append(dict(rows[-1]))
            for seq, item in enumerate(rows, 1):
                item["sequence"] = seq
            with pytest.raises(ValueError):
                summary_from_raw_table(pa.Table.from_pylist(rows, schema=raw.schema))
