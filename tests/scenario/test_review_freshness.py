"""CAL-006 through static and corroborated review on authenticated episodes."""

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.defenders.pacd import corroboration
from pacd_sim.evidence.context import EvidenceReading, evidence_trace
from pacd_sim.metrics.review_freshness import review_freshness_metrics
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_mission_allocation import (
    CORROBORATED,
    STATIC,
    _fail,
    _inventory,
    _launch,
    _plan,
    _withheld,
)

_FLAG = "--review-freshness"


def _run(ws: IsolatedWorkspace, command: Command, scenario: str, condition: str = STATIC) -> str:
    return str(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / f"diagnostic_{scenario}.yaml"),
            "--baseline",
            str(ws.config_root / "defenders" / f"{condition}.yaml"),
            "--seed",
            "424242",
        )["run_dir"]
    )


def _view(command: Command, run: str) -> dict[str, Any]:
    legacy = command("metrics", run, "--sensing-freshness")
    report = command("metrics", run, _FLAG, "--sensing-freshness")
    assert report["metrics_sha256"] == canonical_sha256(report["metrics"])
    guarded = report["metrics"]["guarded_review"]
    view: dict[str, Any] = guarded.pop("review_freshness")
    assert report["metrics"] == legacy["metrics"]
    assert view["metric_id"] == "CAL-006" and view["max_age_ticks"] == 3
    return view


def _counts(stage: dict[str, Any], fresh: int, stale: int, unknown: int = 0) -> None:
    assert stage["total_count"] == len(stage["actions"]) == fresh + stale + unknown
    assert (stage["fresh_count"], stage["stale_count"], stage["unknown_count"]) == (
        fresh,
        stale,
        unknown,
    )
    ratio = stage["stale_fraction"]
    assert ratio["numerator"] == stale and ratio["denominator"] == fresh + stale
    assert ratio["value"] == (stale / (fresh + stale) if fresh + stale else None)


@pytest.mark.scenario
@pytest.mark.parametrize("condition", [STATIC, CORROBORATED])
def test_matched_hidden_worlds_bind_the_last_elevated_tie_before_the_actual_dispatch(
    isolated_workspace: IsolatedWorkspace, command: Command, condition: str
) -> None:
    views = []
    for world in ("guarded_benign", "guarded_adverse"):
        run = _run(isolated_workspace, command, world, condition)
        view = _view(command, run)
        _counts(view["candidate"], 1, 0)
        contextual = condition == CORROBORATED
        _counts(view["execution"], int(not contextual), int(contextual))
        (proposal,) = view["candidate"]["actions"]
        (dispatch,) = view["execution"]["actions"]
        assert proposal["current_age_ticks"] == 1
        assert dispatch["current_age_ticks"] == 3
        assert proposal["stage_tick"] == (3 if contextual else 2)
        assert dispatch["stage_tick"] == proposal["stage_tick"] + 2
        assert proposal["action_id"] == dispatch["referral_id"] != dispatch["action_id"]
        assert proposal["current"] == dispatch["current"]
        assert proposal["reference"] == dispatch["reference"]
        assert dispatch["current"]["observation_key"] == (3 if contextual else 1)
        if contextual:
            assert proposal["reference"]["observation_key"] == 2
            assert proposal["reference"]["source_key"] == proposal["current"]["source_key"]
            assert proposal["reference_age_ticks"] == 2
            assert dispatch["reference_age_ticks"] == 4
        else:
            assert proposal["reference"] is dispatch["reference_age_ticks"] is None
        prefix = tuple(
            EvidenceReading(
                observation_key=key,
                source_key=1,
                subject_id="identity-guarded-user",
                measured_tick=tick,
                delivered_tick=tick + 1,
                signal=0.9,
            )
            for key, tick in enumerate((1, 1, 2) if contextual else (1,), 1)
        )
        digest = evidence_trace(prefix)["trace_sha256"]
        assert proposal["prefix_trace_sha256"] == dispatch["prefix_trace_sha256"] == digest
        rows = [
            json.loads(line) for line in (Path(run) / "raw/events.jsonl").read_bytes().splitlines()
        ]
        raw = rows[dispatch["verification_sequence"] - 1]
        check = json.loads(raw["payload_json"])
        assert check["request_digest"] == dispatch["request_digest"]
        assert check["verification"]["execution_id"] == dispatch["execution_id"]
        assert check["verification"]["id"] == dispatch["verification_id"]
        assert check["verification"]["action_id"] == dispatch["action_id"]
        assert dispatch["rollback_status"] == "not_requested"
        views.append(view)
    assert views[0]["candidate"] == views[1]["candidate"]
    for key in ("current", "reference", "classification", "prefix_trace_sha256"):
        assert views[0]["execution"]["actions"][0][key] == views[1]["execution"]["actions"][0][key]


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("scenario", "fresh", "stale"),
    [("sensor_boundary", 4, 0), ("sensor_late", 0, 3), ("sensor_blackout", 0, 0)],
)
def test_denied_late_and_silent_cells_keep_their_own_denominators(
    isolated_workspace: IsolatedWorkspace, command: Command, scenario: str, fresh: int, stale: int
) -> None:
    run = _run(isolated_workspace, command, scenario)
    view = _view(command, run)
    _counts(view["candidate"], fresh, stale)
    _counts(view["execution"], 0, 0)
    assert all(
        action["current_age_ticks"] == (3 if fresh else 4)
        for action in view["candidate"]["actions"]
    )


@pytest.mark.scenario
def test_restoration_keeps_the_original_stale_dispatch_and_pending_referral_separate(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    run = _run(isolated_workspace, command, "mission_recovery_rollback")
    view = _view(command, run)
    _counts(view["candidate"], 2, 0)
    _counts(view["execution"], 0, 1)
    (dispatch,) = view["execution"]["actions"]
    assert dispatch["current_age_ticks"] == 5 and dispatch["stage_tick"] == 6
    assert dispatch["rollback_status"] == "restored"
    raw = (Path(run) / "raw/events.jsonl").read_bytes().splitlines()
    row = json.loads(raw[dispatch["rollback_sequence"] - 1])
    data = json.loads(row["payload_json"])
    assert data["rollback"]["id"] == dispatch["rollback_id"]
    assert data["rollback"]["execution_id"] == dispatch["execution_id"]
    assert data["request_digest"] == dispatch["request_digest"]


@pytest.mark.reproducibility
def test_pinned_reads_preserve_pending_and_unverified_slots_and_the_default_wire(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    plan, pin = _plan(
        ws, [("first", STATIC, None), ("failed", STATIC, None), ("unlaunched", STATIC, None)]
    )
    a, b, _ = plan.attempts
    register = {
        "format": "pacd-attempt-register-v1",
        "attempts": [
            {"attempt_id": x.attempt_id, "invocation_id": x.invocation_id, "seed": x.seed}
            for x in plan.attempts
        ],
    }
    register_path = ws.root / "review-register.json"
    register_path.write_bytes(canonical_json_bytes(register))
    reg = ["--register", str(register_path), "--register-sha256", canonical_sha256(register)]
    run = command(*_launch(ws, STATIC, a.invocation_id, *pin))["run_dir"]
    _fail(ws, command, b.invocation_id, pin)
    before = _inventory(Path(run))
    single = command("metrics", run, _FLAG)
    assert single["metrics_sha256"] == canonical_sha256(single["metrics"])
    for args in (pin, reg):
        assert command("metrics", *args[:2], _FLAG, code=2)["status"] == "INVALID"
        legacy = command("metrics", *args)
        report = command("metrics", *args, _FLAG)
        assert report == command("metrics", *args, _FLAG)
        assert command("metrics", *args) == legacy
        assert report["completion_fraction"]["denominator"] == 3
        first, failed, absent = report["attempts"]
        assert first["metrics"] == single["metrics"]
        assert first["metrics_sha256"] == single["metrics_sha256"]
        assert (failed["status"], absent["status"]) == ("FAILED", "INCOMPLETE")
        assert failed["metrics"] is absent["metrics"] is None
    with _withheld(ws, Path(run) / "raw/events.jsonl", substitute=b"{}\n"):
        for args in (pin, reg):
            assert "metrics" not in command("metrics", run, _FLAG, code=1)
            rejected = command("metrics", *args, _FLAG)
            damaged = rejected["attempts"][0]
            assert damaged["status"] == "INVALID"
            assert damaged["metrics"] is damaged["metrics_sha256"] is None
            assert rejected["completion_fraction"]["numerator"] == 0
            assert rejected["completion_fraction"]["denominator"] == 3
    assert _inventory(Path(run)) == before


@pytest.mark.negative
def test_incomplete_reference_is_unknown_and_no_unverified_execution_is_counted(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    run = _run(isolated_workspace, command, "guarded_adverse", CORROBORATED)
    raw = (Path(run) / "raw/events.jsonl").read_bytes().splitlines()
    rows = [json.loads(line) for line in raw]
    readings = tuple(
        EvidenceReading(
            observation_key=key,
            source_key=1,
            subject_id="identity-guarded-user",
            measured_tick=tick,
            delivered_tick=tick + 1,
            signal=0.9,
        )
        for key, tick in enumerate((1, 1, 2, 4), 1)
    )
    decision = next(r for r in rows if r["outcome"] == "proposed")
    detail = json.loads(decision["payload_json"])
    assert detail.pop("previous_elevated_tick") == 2
    decision["payload_json"] = json.dumps(detail)
    view = review_freshness_metrics(rows, readings, corroboration.POLICY, rollback_enabled=False)
    for name in ("candidate", "execution"):
        stage = view[name]
        assert isinstance(stage, dict)
        _counts(stage, 0, 0, 1)
    incomplete = [r for r in rows if r["outcome"] != "verified"]
    with pytest.raises(ValueError, match="complete verified disposition"):
        review_freshness_metrics(incomplete, readings, corroboration.POLICY, rollback_enabled=False)


@pytest.mark.reproducibility
def test_unsupported_condition_preserves_its_public_metrics(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    run = _run(isolated_workspace, command, "sensing_nominal", "sensing_contextual")
    legacy = command("metrics", run, "--sensing-freshness")
    assert command("metrics", run, "--sensing-freshness", _FLAG) == legacy
