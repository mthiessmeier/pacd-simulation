"""Compare actual arbitration, shared admission and verified governance in both arms."""

import json
from pathlib import Path

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import MATCHED_REVIEW_FILES

from .test_approval_burden import Command


@pytest.mark.parametrize("case", ["benign", "adverse"])
def test_matched_proposals_and_governance(
    isolated_workspace: IsolatedWorkspace, command: Command, case: str
) -> None:
    ws = isolated_workspace
    arms = []
    for file in MATCHED_REVIEW_FILES:
        coordinated = file == "review_coordinated.yaml"
        run = command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / f"scenarios/diagnostic_guarded_{case}.yaml"),
            "--baseline",
            str(ws.config_root / "defenders" / file),
            "--seed",
            "424242",
        )["run_dir"]
        result = command("metrics", run)
        assert result["status"] == "VERIFIED"
        metrics = result["metrics"]["guarded_review"]
        counts = metrics.pop("proposal_arbitration")
        assert counts == dict(
            format="pacd-matched-review-counts-v1",
            opportunities=1,
            offered=2,
            forwarded=1 if coordinated else 2,
            arbitration_suppressed=int(coordinated),
            episode_suppressed=int(not coordinated),
            admitted=1,
        )
        path = Path(run) / "raw/events.jsonl"
        rows = [json.loads(line) for line in path.read_bytes().splitlines()]
        decisions = [
            json.loads(r["payload_json"]) for r in rows if r["event_type"] == "baseline_decision"
        ]
        ballots = [d["specialist_review"] for d in decisions]
        assert [b["opportunity"] for b in ballots] == [False, False, True, False]
        assert [b["corroboration_outcome"] for b in ballots] == [
            "awaiting_corroboration",
            "awaiting_corroboration",
            "proposed",
            "proposed",
        ]
        ids = ["action-pacd-review-3", "action-static-review-3"]
        assert ballots[2]["offered_action_ids"] == ids
        assert ballots[2]["forwarded_action_ids"] == (ids[:1] if coordinated else ids)
        assert ballots[2]["arbitration_suppressed_ids"] == (ids[1:] if coordinated else [])
        assert ballots[2]["episode_suppressed_ids"] == ([] if coordinated else ids[1:])
        assert [d["candidate_action_id"] for d in decisions] == [None, None, ids[0], None]
        assert [
            r["disposition"]
            for r in rows
            if r["event_type"] == "safety_decision" and r["action_id"] == ids[0]
        ] == ["ESCALATE"]
        assert metrics["outcome_event_counts"]["verified"] == 1
        arms.append(
            (
                metrics,
                [d["observation_sha256"] for d in decisions],
                [b["role_action_ids"] for b in ballots],
            )
        )
        # A retained ballot edit must invalidate the public metrics read.
        for row in rows:
            if row["event_type"] == "baseline_decision":
                payload = json.loads(row["payload_json"])
                payload["specialist_review"]["forwarded_action_ids"] = ["foreign"]
                row["payload_json"] = json.dumps(payload)
                break
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf8")
        invalid = command("metrics", run, code=1)
        assert invalid["status"] == "INVALID" and "metrics" not in invalid
    assert arms[0] == arms[1]
