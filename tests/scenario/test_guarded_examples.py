"""Four guarded examples on one retained attempt register, including an unlaunched slot."""

from pathlib import Path

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.reproducibility.canonical import canonical_sha256

from .test_approval_burden import Command
from .test_registered_metrics import entry, register


@pytest.mark.scenario
def test_four_guarded_examples_share_a_register_without_losing_an_attempt(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    choices = [
        ("brief_isolation", "static_review"),
        ("brief_sensing", "sensing_contextual"),
        ("contention", "static_review"),
        ("burden", "static_review"),
    ]
    attempts = [entry(key, i) for i, (key, _) in enumerate(choices, 1)]
    attempts.append(entry("unlaunched", 5))
    path = ws.root / "examples.json"
    pin = register(path, attempts)
    original = path.read_bytes()
    flags = ["--approval-burden", "--review-routing", "--mission-impact", "--sensing-freshness"]
    read = ["metrics", "--register", str(path), "--register-sha256", pin, *flags]
    assert command(*read)["status_counts"]["INCOMPLETE"] == 5
    singles = []
    for (case, baseline), slot in zip(choices, attempts[:-1], strict=True):
        run = command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / f"diagnostic_review_{case}.yaml"),
            "--baseline",
            str(ws.config_root / "defenders" / f"{baseline}.yaml"),
            "--seed",
            "424242",
            "--invocation-id",
            str(slot["invocation_id"]),
        )
        occurrence = run["run_dir"]
        assert Path(occurrence).is_dir()
        check = command("verify", occurrence, "--show-policy-trace")
        assert check["valid"] and check["execution_identity_assured"] and not check["reportable"]
        singles.append(command("metrics", occurrence, *flags))
    report = command(*read)
    assert report == command(*read)
    assert path.read_bytes() == original and not report["reportable"]
    assert report["register_sha256"] == pin
    assert report["report_sha256"] == canonical_sha256(
        {k: v for k, v in report.items() if k != "report_sha256"}
    )
    assert report["completion_fraction"]["numerator"] == 4
    assert report["completion_fraction"]["denominator"] == 5
    assert len(report["attempts"]) == 5
    *finished, absent = report["attempts"]
    assert absent["status"] == "INCOMPLETE" and absent["attempt_id"] == "unlaunched"
    assert absent["run_id"] is absent["metrics"] is absent["metrics_sha256"] is None
    for slot, row, single in zip(attempts[:-1], finished, singles, strict=True):
        assert row["invocation_id"] == slot["invocation_id"]
        assert row["status"] == "COMPLETED" and single["metrics"]
        assert row["metrics"] == single["metrics"]
        assert row["metrics_sha256"] == single["metrics_sha256"]

    isolation, sensing, capacity, burden = [r["metrics"]["guarded_review"] for r in finished]
    assert isolation["mission_impact"]["weighted_loss"] == 3.2
    assert sensing["mission_impact"]["weighted_loss"] == 0
    assert "sensing_freshness" in sensing
    route = capacity["review_routing"]
    assert route["outcome_counts"]["capacity"] == 1
    assert route["routing_completeness"]["value"] == 0.5
    wait = burden["approval_burden"]
    assert wait["observed_request_ticks"] == 7
    assert burden["resolved_wait_sum_ticks"] == 4 and burden["pending_at_horizon_count"] == 1
    assert wait["override_status"] == "unsupported" and wait["override_count"] is None
    denied = command(*read[:4], "0" * 64, *flags, code=2)
    assert denied["status"] == "INVALID" and "attempts" not in denied
    assert command(*read) == report and path.read_bytes() == original
