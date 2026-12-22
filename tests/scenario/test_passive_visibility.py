"""Probe the policy boundary itself, independently of the subsequent audit projections."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import SENSING_EVIDENCE_FILE
from pacd_sim.defenders.baselines.static import propose_review
from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal
from pacd_sim.harness import static_review

from .test_approval_burden import Command


@pytest.mark.negative
def test_real_static_inputs_ignore_evaluator_truth_and_future_deliveries(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    path = ws.config_root / "scenarios/diagnostic_sensor_delayed.yaml"
    original = path.read_text(encoding="utf-8")
    calls: list[tuple[dict[str, Any], ReviewProposal | None]] = []

    def capture(reading: BaselineObservation) -> ReviewProposal | None:
        assert type(reading) is BaselineObservation
        visible = reading.model_dump()
        assert set(visible) == {"tick", "signal", "subject_id"}
        proposed = propose_review(reading)
        calls.append((visible, proposed))
        return proposed

    def run(source: str) -> list[tuple[dict[str, Any], ReviewProposal | None]]:
        if source != original:
            path.write_text(source, encoding="utf-8")
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=PACD Test",
                    "-c",
                    "user.email=pacd-test@example.invalid",
                    "commit",
                    "-q",
                    "-m",
                    "isolated visibility control",
                    "--",
                    str(path.relative_to(ws.repo_root)),
                ],
                cwd=ws.repo_root,
                check=True,
            )
        calls.clear()
        with monkeypatch.context() as patch:
            patch.setattr(static_review, "propose_review", capture)
            run_dir = Path(
                command(
                    "diagnostic",
                    "--scenario",
                    str(path),
                    "--baseline",
                    str(ws.config_root / "defenders/static_review.yaml"),
                    "--metrics",
                    str(ws.config_root / "metrics" / SENSING_EVIDENCE_FILE),
                    "--seed",
                    "424242",
                )["run_dir"]
            )
        rows = [
            json.loads(line) for line in (run_dir / "raw/events.jsonl").read_bytes().splitlines()
        ]
        readings = [row for row in rows if row["event_type"] == "observation"]
        assert len(readings) == 7
        decisions = command("defender-trace", str(run_dir))["defender_trace"]["decisions"]
        expected = [record["observation"] for record in decisions]
        assert [row["tick"] for row in readings] == [item["tick"] for item in expected]
        # Finalization replays the same policy. Every pass must be identical.
        assert len(calls) >= len(expected)
        first = calls[: len(expected)]
        assert [reading for reading, _ in first] == expected
        for offset in range(len(expected), len(calls), len(expected)):
            assert calls[offset : offset + len(expected)] == first
        return first

    reference = run(original)
    assert original.count("kind: benign_administrative") == 3
    inverted = original.replace("kind: benign_administrative", "kind: simulated_adversary")
    assert run(inverted) == reference
    # The last acquisition contributes only from tick seven onward. Changing
    # its subject must have an observable effect, confined to that suffix.
    prefix, separator, suffix = inverted.partition("  - id: event-c\n")
    assert separator and "identity_id: identity-a" in suffix
    changed = run(
        prefix + separator + suffix.replace("identity_id: identity-a", "identity_id: identity-b")
    )
    assert changed != reference
    early = [pair for pair in reference if pair[0]["tick"] < 7]
    assert early and early == [pair for pair in changed if pair[0]["tick"] < 7]
    assert changed[-1][0]["tick"] == reference[-1][0]["tick"] == 8
    assert changed[-1][1] != reference[-1][1]
