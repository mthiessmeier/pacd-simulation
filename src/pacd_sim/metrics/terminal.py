"""Report independent observations of raw completion and invocation terminal authority."""

from collections.abc import Mapping, Sequence

from pacd_sim.reproducibility.canonical import canonical_sha256


def raw_chain_boundary(rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    last = rows[-1]
    return {
        "terminal_marker_observed": last["event_type"] == "manifest"
        and last["outcome"] == "artifact_generation_started",
        "examined_rows": len(rows),
        "last_sequence": last["sequence"],
        "last_row_sha256": canonical_sha256(last),
    }


def terminal_evidence(
    status: str, reason: str, run_id: str | None, source: Mapping[str, object] | None
) -> dict[str, object]:
    attributable = source if status in {"COMPLETED", "FAILED", "TIMED_OUT"} else None
    authority = "unestablished"
    if attributable is not None:
        if status == "COMPLETED":
            authority = "verified_local_parent_receipt"
        elif attributable.get("failure_bound_to_invocation") is True:
            authority = "bound_failure_status"
        else:
            authority = "owned_path_status_only"
    report = {
        "format": "pacd-episode-terminal-evidence-v1",
        "run_id": run_id,
        "invocation_status": status,
        "reason": reason,
        "completion_authority": authority,
        "completed_measurements_eligible": status == "COMPLETED" and attributable is not None,
        "raw_chain": attributable.get("raw_chain") if attributable else None,
        "raw_semantic_sha256": attributable.get("raw_semantic_sha256") if attributable else None,
        "failure_status_sha256": attributable.get("failure_status_sha256")
        if attributable
        else None,
        "failure_manifest_sha256": attributable.get("failure_manifest_sha256")
        if attributable
        else None,
    }
    return {**report, "evidence_sha256": canonical_sha256(report)}
