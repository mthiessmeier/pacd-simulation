"""Both raw-only peers preserve simulated waits and modeled or absent burden instruments."""

import csv
import json
import subprocess
from copy import deepcopy
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from conftest import IsolatedWorkspace

from pacd_sim.constants import BURDEN_METRIC_FILE
from pacd_sim.metrics.operational_burden import NativeBurden
from pacd_sim.metrics.summarize import (
    BURDEN_SUMMARY_SCHEMA,
    summarize_raw_events,
    summary_from_raw_table,
)
from pacd_sim.reproducibility.canonical import canonical_json
from pacd_sim.reproducibility.manifest import semantic_summary_hash

from .test_approval_burden import Command


def test_unanswered_requests_use_expiry_clock_and_preserve_censoring(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
) -> None:
    ws = isolated_workspace
    scenario = ws.config_root / "scenarios/diagnostic_review_burden.yaml"
    config = yaml.safe_load(scenario.read_bytes())
    config["guarded_review"].update(response="no_response", delay_ticks=2, validity_ticks=4)
    scenario.write_text(canonical_json(config), encoding="utf8")
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=PACD Test",
            "-c",
            "user.email=pacd-test@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "Pin unanswered diagnostic reviews",
            "--",
            str(scenario.relative_to(ws.repo_root)),
        ],
        cwd=ws.repo_root,
        check=True,
    )
    run = Path(
        command(
            "diagnostic",
            "--scenario",
            str(scenario),
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
            "--metrics",
            str(ws.config_root / "metrics" / BURDEN_METRIC_FILE),
        )["run_dir"]
    )
    assert command("verify", str(run))["valid"]
    row = summary_from_raw_table(pq.read_table(run / "raw/events.parquet"))
    burden = NativeBurden.model_validate_json(str(row["operational_burden_json"]))
    assert (burden.admitted_requests, burden.pending_at_horizon, burden.resolved_wait_count) == (
        2,
        1,
        1,
    )
    assert (burden.observed_request_ticks, burden.resolved_wait_ticks) == (8, 5)


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    ("scenario", "condition"),
    [
        ("diagnostic_identity_smoke", "diagnostic_baseline"),
        ("diagnostic_review_contention", "static_review"),
        ("diagnostic_review_burden", "static_review"),
        ("diagnostic_collateral_review_denied", "static_review"),
        ("diagnostic_review_override_veto", "static_review"),
        ("diagnostic_guarded_benign", "review_coordinated"),
    ],
)
def test_native_operational_burden_matches_original_observations(
    isolated_workspace: IsolatedWorkspace, command: Command, scenario: str, condition: str
) -> None:
    ws = isolated_workspace
    root = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / (scenario + ".yaml")),
            "--baseline",
            str(ws.config_root / "defenders" / (condition + ".yaml")),
            "--metrics",
            str(ws.config_root / "metrics" / BURDEN_METRIC_FILE),
        )["run_dir"]
    )
    assert command("verify", str(root))["valid"]
    projected = command("metrics", str(root), "--operational-burden")["metrics"][
        "operational_burden"
    ]
    summary = pq.read_table(root / "derived/episode_summary.parquet")
    assert summary.schema.equals(BURDEN_SUMMARY_SCHEMA, check_metadata=True)
    (row,) = summary.to_pylist()
    native = NativeBurden.model_validate_json(row["operational_burden_json"])
    raw = pq.read_table(root / "raw/events.parquet")
    lines = [json.loads(line) for line in (root / "raw/events.jsonl").read_bytes().splitlines()]
    assert (
        row
        == summary_from_raw_table(raw)
        == summary_from_raw_table(pa.Table.from_pylist(lines, schema=raw.schema))
    )
    assert (
        semantic_summary_hash(root / "derived/episode_summary.csv") == row["summary_semantic_hash"]
    )
    with (root / "derived/episode_summary.csv").open(encoding="utf8", newline="") as stream:
        (csv_row,) = csv.DictReader(stream)
    assert csv_row["operational_burden_json"] == canonical_json(native)
    rebuilt = ws.root / "var/tmp/rebuilt-burden"
    summarize_raw_events(root / "raw/events.parquet", rebuilt, workspace_root=ws.root)
    for name in ("episode_summary.csv", "episode_summary.parquet"):
        assert (root / "derived" / name).read_bytes() == (rebuilt / name).read_bytes()
    sources = [
        json.loads(r["payload_json"]) for r in lines if r["event_type"] == "candidate_action"
    ]
    assert native.submitted_candidates == sum(
        p["proposer"] != "diagnostic-safety-probe" for p in sources
    )
    assert native.diagnostic_probes == len(sources) - native.submitted_candidates
    ballots = [
        json.loads(r["payload_json"])["specialist_review"]
        for r in lines
        if r["event_type"] == "baseline_decision"
        and "specialist_review" in json.loads(r["payload_json"])
    ]
    assert native.specialist_offers == (
        sum(len(b["offered_action_ids"]) for b in ballots)
        if condition == "review_coordinated"
        else None
    )
    assert native.peak_resident_bytes is native.episode_cpu_ns is None
    if scenario == "diagnostic_identity_smoke":
        assert (
            native.admitted_requests
            is native.observed_request_ticks
            is native.observed_vetoes
            is None
        )
    else:
        queue = projected["simulated_review"]
        requests = queue["requests"]
        assert native.admitted_requests == len(requests)
        pending = {
            json.loads(r["payload_json"])["request_digest"]: r["tick"]
            for r in lines
            if r["event_type"] == "guarded_review" and r["outcome"] == "pending"
        }
        resolved = {
            json.loads(r["payload_json"])["request_digest"]: r["tick"]
            for r in lines
            if r["event_type"] == "guarded_review"
            and r["outcome"] in ("approved", "denied", "expired")
        }
        assert native.pending_at_horizon == len(pending.keys() - resolved.keys())
        assert native.resolved_wait_count == len(resolved)
        assert native.resolved_wait_ticks == sum(tick - pending[k] for k, tick in resolved.items())
        assert native.observed_request_ticks == sum(
            resolved.get(k, lines[-1]["tick"]) - start for k, start in pending.items()
        )
        assert native.observed_vetoes == queue["override_count"]
        if scenario == "diagnostic_review_override_veto":
            assert native.observed_vetoes == 1

    def rejects_changed_event(index: int, *changes: tuple[str, object]) -> None:
        copy = deepcopy(lines)
        payload = json.loads(copy[index]["payload_json"])
        payload.update(dict(changes))
        copy[index]["payload_json"] = canonical_json(payload)
        with pytest.raises(ValueError):
            summary_from_raw_table(pa.Table.from_pylist(copy, schema=raw.schema))

    if scenario == "diagnostic_identity_smoke":
        actual = next(
            i
            for i, r in enumerate(lines)
            if r["event_type"] == "candidate_action"
            and json.loads(r["payload_json"])["proposer"] == "defender-pacd-diagnostic"
        )
        probe = next(
            i
            for i, r in enumerate(lines)
            if r["event_type"] == "candidate_action"
            and json.loads(r["payload_json"])["proposer"] == "diagnostic-safety-probe"
        )
        rejects_changed_event(actual, ("proposer", "diagnostic-safety-probe"))
        rejects_changed_event(probe, ("proposer", "defender-pacd-diagnostic"))
    if scenario == "diagnostic_collateral_review_denied":
        late = deepcopy(lines)
        denial = next(r for r in late if r["outcome"] == "denied")
        denial["tick"] += 1
        with pytest.raises(ValueError):
            summary_from_raw_table(pa.Table.from_pylist(late, schema=raw.schema))
    if scenario == "diagnostic_review_burden":
        assert native.pending_at_horizon == 1 and native.observed_request_ticks == 7
        late = deepcopy(lines)
        late[-1]["tick"] += 20
        with pytest.raises(ValueError, match="horizon"):
            summary_from_raw_table(pa.Table.from_pylist(late, schema=raw.schema))
    if scenario == "diagnostic_review_override_veto":
        i = next(i for i, r in enumerate(lines) if r["outcome"] == "override_assessment")
        for key, value in (
            ("direction", "none"),
            ("request_digest", "a" * 64),
            ("final_response", "approve"),
        ):
            rejects_changed_event(i, (key, value))
    if condition == "review_coordinated":
        i = next(
            i
            for i, r in enumerate(lines)
            if r["event_type"] == "baseline_decision"
            and json.loads(r["payload_json"])["candidate_action_id"] is not None
        )
        original = json.loads(lines[i]["payload_json"])
        ballot = original["specialist_review"]
        rejects_changed_event(i, ("specialist_review", ballot | {"previous_elevated_tick": True}))
        rejects_changed_event(
            i, ("specialist_review", ballot | {"corroboration_outcome": "below_threshold"})
        )
        hypothesis = next(j for j, r in enumerate(lines) if r["event_type"] == "hypothesis")
        for invalid_probability in (True, False, -1.0, 1.1):
            rejects_changed_event(hypothesis, ("compromise_probability", invalid_probability))
        malformed_offers: tuple[object, ...] = ("not-a-list", ballot["offered_action_ids"] * 2, [])
        for offers in malformed_offers:
            rejects_changed_event(i, ("specialist_review", ballot | {"offered_action_ids": offers}))
        rejects_changed_event(i, ("specialist_review", None))
        rejects_changed_event(i, ("candidate_action_id", ballot["arbitration_suppressed_ids"][0]))
        rejects_changed_event(i, ("policy", "static_signal_review_v1"))
        rejects_changed_event(i + 1, ("proposer", "diagnostic-safety-probe"))
        effect = next(i for i, r in enumerate(lines) if r["outcome"] == "mission_effect")
        observed = json.loads(lines[effect]["payload_json"])
        before = observed["availability_before"]
        counts = observed["mission_continuity"]
        assert counts["interrupted_mission_count"] == 1
        rejects_changed_event(
            effect,
            (
                "availability_before",
                before | {"operational_mission_count": before["operational_mission_count"] - 1},
            ),
            (
                "mission_continuity",
                counts
                | {
                    "interrupted_mission_count": 0,
                    "unavailable_throughout_mission_count": counts[
                        "unavailable_throughout_mission_count"
                    ]
                    + 1,
                },
            ),
        )
        altered = deepcopy(lines)
        after = observed["availability_after"]
        changed = observed | {
            "availability_after": after
            | {
                "availability_digest": "ab" * 32,
                "operational_mission_count": after["operational_mission_count"] + 1,
            },
            "mission_continuity": counts
            | {
                "interrupted_mission_count": 0,
                "continued_mission_count": counts["continued_mission_count"] + 1,
            },
        }
        altered[effect]["payload_json"] = canonical_json(changed)
        with pytest.raises(ValueError):
            summary_from_raw_table(pa.Table.from_pylist(altered, schema=raw.schema))
    foreign = json.loads(lines[-1]["payload_json"])
    foreign["evaluator_condition"]["name"] = "unrelated"
    lines[-1]["payload_json"] = canonical_json(foreign)
    with pytest.raises(ValueError, match="original condition identity"):
        summary_from_raw_table(pa.Table.from_pylist(lines, schema=raw.schema))
    with pytest.raises(ValueError, match="reconcile|unmodeled"):
        NativeBurden.model_validate(native.model_dump() | {"resolved_wait_count": 1000})
