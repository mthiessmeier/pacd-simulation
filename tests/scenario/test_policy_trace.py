"""Trace original, reviewed and refused decisions through a receipt-backed public reader."""

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.constants import SERVICE_INTERRUPTION_FILE, STALE_SERVICE_REVIEW_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes

from .test_approval_burden import Command


def _run(ws: IsolatedWorkspace, cmd: Command, scenario: str, defender: str) -> Path:
    return Path(
        cmd(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / scenario),
            "--baseline",
            str(ws.config_root / "defenders" / (defender + ".yaml")),
        )["run_dir"]
    )


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("scenario", "defender", "initial", "routed", "dispatch"),
    [
        (
            "diagnostic_identity_smoke.yaml",
            "diagnostic_baseline",
            {"APPROVE": 1, "ESCALATE": 1, "PROHIBIT": 1},
            {},
            "direct_dispatch",
        ),
        (
            SERVICE_INTERRUPTION_FILE,
            "static_review",
            {"ESCALATE": 2},
            {"approved": 1, "pending_at_horizon": 1},
            "executed",
        ),
        (
            STALE_SERVICE_REVIEW_FILE,
            "static_review",
            {"ESCALATE": 2},
            {"approved": 1, "pending_at_horizon": 1},
            "unauthorized",
        ),
        (
            "diagnostic_review_override_veto.yaml",
            "static_review",
            {"ESCALATE": 2},
            {"denied": 1, "pending_at_horizon": 1},
            None,
        ),
        (SERVICE_INTERRUPTION_FILE, "pacd_corroborated_review", {}, {}, None),
    ],
)
def test_observed_policy_and_review_denominators(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    defender: str,
    initial: dict[str, int],
    routed: dict[str, int],
    dispatch: str | None,
) -> None:
    run = _run(isolated_workspace, command, scenario, defender)
    plain = command("verify", str(run))
    published = command("verify", str(run), "--show-policy-trace")
    trace = published.pop("policy_trace")
    assert plain == published and "policy_trace" not in plain
    cfg = json.loads((run / "canonical_config.json").read_bytes())

    def digest(value: object) -> str:
        return hashlib.sha256(
            json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        ).hexdigest()

    assert trace["configuration_sha256"] == digest(cfg)
    assert trace["policy_definition_sha256"] == digest(cfg["safety_policy"])
    assert trace["effective_policy_sha256"] == digest(trace["effective_policy"])
    assert trace["run_id"] == run.name and trace["initial_dispositions"] == initial
    assert trace["review_dispositions"] == routed
    assert trace["reviewed_referral_count"] == sum(routed.values())
    assert len(trace["pending_requests_at_horizon"]) == routed.get("pending_at_horizon", 0)
    rows = pq.read_table(run / "raw/events.parquet").to_pylist()
    facts = trace["facts"]
    assert [f["sequence"] for f in facts] == sorted({f["sequence"] for f in facts})
    for fact in facts:
        source = rows[fact["sequence"] - 1]
        candidate = rows[fact["candidate_sequence"] - 1]
        assert candidate["event_type"] == "candidate_action"
        assert (
            source["tick"] == fact["tick"]
            and source["action_id"] == candidate["action_id"] == fact["candidate_id"]
        )
        decision = fact["decision"]
        if decision is not None:
            assert decision["policy_sha256"] == trace["effective_policy_sha256"]
            assert decision["policy_version"] == trace["effective_policy"]["policy_version"]
        if fact["stage"] == "initial_governor":
            assert (
                decision["action_sha256"] == json.loads(candidate["payload_json"])["action_digest"]
            )
            assert (
                decision["decision_id"] == json.loads(source["payload_json"])["policy_decision_id"]
            )
        elif fact["stage"] == "simulated_review":
            assert decision is None
    actual = [f for f in facts if f["stage"].endswith("dispatch")]
    if dispatch is None:
        assert actual == []
    elif dispatch == "direct_dispatch":
        assert len(actual) == 1 and actual[0]["outcome"] == "executed"
        assert actual[0]["governed_action_id"] == actual[0]["candidate_id"]
    else:
        assert len(actual) == 1 and actual[0]["outcome"] == dispatch
        row = actual[0]
        assert row["governed_action_id"] != row["candidate_id"]
        reevaluation = json.loads(rows[row["sequence"] - 1]["payload_json"])["policy_decision"]
        assert row["governed_action_id"] == reevaluation["action_id"]
        assert row["decision"]["state_sha256"] == reevaluation["state_digest"]
        assert row["decision"]["action_sha256"] == reevaluation["action_digest"]
        assert row["decision"]["disposition"] == "APPROVE"
        if dispatch == "unauthorized":
            assert row["refusal_checks"] == {
                "timely": True,
                "prestate_matches": False,
                "dispatch_suspended": False,
            }
        else:
            assert row["refusal_checks"] is None
        reviewed = [f for f in facts if f["request_sha256"] == row["request_sha256"]]
        assert [f["outcome"] for f in reviewed] == ["pending", "approved", dispatch]


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    "change", ["policy_version", "policy_digest", "binding", "dispatch", "receipt"]
)
def test_policy_substitution_withholds_all_trace(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    change: str,
) -> None:
    root = isolated_workspace.config_root
    result = command(
        "diagnostic",
        "--scenario",
        str(root / "scenarios" / SERVICE_INTERRUPTION_FILE),
        "--baseline",
        str(root / "defenders/static_review.yaml"),
    )
    run = Path(result["run_dir"])
    if change == "receipt":
        receipt = Path(result["receipt_path"])
        data = json.loads(receipt.read_bytes())
        receipt.write_bytes(canonical_json_bytes(data | {"evidence_package_digest": "1" * 64}))
    else:
        table = pq.read_table(run / "raw/events.parquet")
        rows = table.to_pylist()
        if change in {"policy_version", "policy_digest"}:
            row = next(r for r in rows if r["event_type"] == "safety_decision")
            payload = json.loads(row["payload_json"])
            payload[change] = "other-policy-v1" if change == "policy_version" else "1" * 64
        else:
            outcome = "pending" if change == "binding" else "executed"
            row = next(
                r for r in rows if r["event_type"] == "guarded_review" and r["outcome"] == outcome
            )
            payload = json.loads(row["payload_json"])
            payload["binding" if change == "binding" else "policy_decision"]["policy_digest"] = (
                "1" * 64
            )
        row["payload_json"] = canonical_json_bytes(payload).decode()
        _rewrite_raw_events_with_refreshed_closure(run, rows, schema=table.schema)
    report = command("verify", str(run), "--show-policy-trace", "--show-episode-provenance", code=1)
    assert "policy_trace" not in report and "episode_provenance" not in report
    assert report["semantic_content_valid"] == (change == "receipt")
