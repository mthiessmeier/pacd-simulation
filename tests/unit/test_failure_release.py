"""A changed audit refusal can preserve the failure but cannot release an observation."""

from dataclasses import replace

import pytest

from pacd_sim.metrics.attempt_safety import unresolved_safety
from pacd_sim.metrics.registered import Outcome, _same_failure
from pacd_sim.reproducibility.attempt_evidence import TerminalEvidence


@pytest.mark.negative
@pytest.mark.parametrize(
    "mutation",
    [
        "owner",
        "manifest",
        "status",
        "identity",
        "terminal",
        "claim",
        "zero",
        "evidence",
        "ancestry",
        "plan",
    ],
)
def test_unscorable_failure_rechecks_every_binding(mutation: str) -> None:
    terminal = TerminalEvidence("FAILED", "RuntimeError", "1" * 64, "2" * 64)
    original = Outcome(
        "FAILED",
        "RuntimeError",
        "same-run",
        failure_terminal=terminal,
        failure_owner="3" * 64,
        observed_plan_sha256="4" * 64,
        attempt_safety=unresolved_safety("terminal_evidence_changed"),
    )
    later = replace(original, attempt_safety=unresolved_safety("failed_raw_digest_mismatch"))
    assert _same_failure(original, original)
    assert _same_failure(original, later)
    assert not _same_failure(later, original)
    match mutation:
        case "owner":
            altered = replace(later, failure_owner="5" * 64)
        case "manifest":
            altered = replace(later, failure_terminal=replace(terminal, manifest_sha256="5" * 64))
        case "status":
            altered = replace(later, failure_terminal=replace(terminal, status_sha256="5" * 64))
        case "identity":
            altered = replace(later, run_id="foreign-run")
        case "terminal":
            altered = replace(later, status="TIMED_OUT")
        case "ancestry":
            altered = replace(later, retry_parent={"status": "FAILED"})
        case "plan":
            altered = replace(later, observed_plan_sha256="5" * 64)
        case _:
            facts = unresolved_safety("failed_raw_digest_mismatch")
            if mutation == "claim":
                facts["observation"] = "reconstructed_raw_audit"
            elif mutation == "zero":
                facts["counts"] = {"policy_prohibitions": 0}
            else:
                facts["evidence"] = {"raw_semantic_sha256": "5" * 64}
            altered = replace(later, attempt_safety=facts)
    assert not _same_failure(original, altered)
    assert not _same_failure(
        replace(original, failure_owner=None), replace(later, failure_owner=None)
    )
