"""Paired resource observations from verified matched arms of a pinned diagnostic plan."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, TypedDict, cast

if TYPE_CHECKING:
    from pacd_sim.metrics.registered import Outcome


class ResourceRuntime(NamedTuple):
    os_class: str
    python_version: str
    lockfile_sha256: str


class ResourceDifference(TypedDict):
    status: str
    independent_minus_coordinated: int | None


RESOURCE_ENDPOINTS = (
    "episode_cpu_ns",
    "decision_cpu_total_ns",
    "peak_resident_bytes",
    "offered_proposals",
    "observed_submission_opportunities",
)


def _member(outcome: Outcome) -> dict[str, object] | None:
    if outcome.status != "COMPLETED" or not outcome.metrics or not outcome.coordination_evidence:
        return None
    source = outcome.metrics.get("worker_resources")
    runtime = outcome.coordination_evidence.resource_runtime
    if source is None or runtime is None:
        return None
    samples = cast(list[dict[str, object]], source["decisions"])
    return {
        "run_id": outcome.run_id,
        "condition": source["condition"],
        "scope": source["scope"],
        "recorded_runtime": dict(runtime._asdict()),
        "planning_budget": source["planning_budget"],
        "decision_count": len(samples),
        "decision_cpu_total_ns": sum(cast(int, item["cpu_ns"]) for item in samples),
        **{
            key: source[key]
            for key in (
                "episode_cpu_ns",
                "peak_method",
                "peak_resident_bytes",
                "offered_proposals",
                "observed_submission_opportunities",
            )
        },
    }


def pair_resource_observations(
    status: str, coordinated: Outcome, independent: Outcome
) -> tuple[dict[str, object], dict[str, ResourceDifference]]:
    """Keep each available arm visible and qualify each unit's difference independently."""
    left, right = _member(coordinated), _member(independent)
    common = None
    if status != "matched":
        common = status
    elif left is None or right is None:
        common = "missing_resource_observation"
    elif left["planning_budget"] != right["planning_budget"]:
        common = "declared_planning_budget_mismatch"
    clock = common
    if common is None and left is not None and right is not None:
        runtime = cast(dict[str, str], left["recorded_runtime"])
        if left["scope"] != "dedicated_worker" or right["scope"] != "dedicated_worker":
            clock = "dedicated_workers_required"
        elif runtime != right["recorded_runtime"] or runtime["lockfile_sha256"] == "UNAVAILABLE":
            clock = "recorded_runtime_mismatch_or_unavailable"
    differences: dict[str, ResourceDifference] = {}
    for key in RESOURCE_ENDPOINTS:
        reason = (
            common if key in ("offered_proposals", "observed_submission_opportunities") else clock
        )
        difference = None
        if reason is None and left is not None and right is not None:
            c, i = left[key], right[key]
            if type(c) is not int or type(i) is not int:
                reason = "endpoint_unobserved"
            elif key == "peak_resident_bytes" and left["peak_method"] != right["peak_method"]:
                reason = "peak_measurement_methods_differ"
            else:
                difference = i - c
        differences[key] = {
            "status": reason or "observed",
            "independent_minus_coordinated": difference,
        }
    return {"coordinated": left, "independent": right, "endpoints": differences}, differences


def resource_denominators(
    results: list[dict[str, ResourceDifference]],
) -> dict[str, object]:
    totals = {}
    for key in RESOURCE_ENDPOINTS:
        observations = [
            value
            for result in results
            if (value := result[key]["independent_minus_coordinated"]) is not None
        ]
        totals[key] = {
            "observed_pairs": len(observations),
            "unresolved_pairs": len(results) - len(observations),
            "sum_independent_minus_coordinated": sum(observations) if observations else None,
        }
    return {
        "format": "pacd-matched-resource-accounting-v1",
        "enrolled_pairs": len(results),
        "measurement_scope": "observed_on_recorded_runtime",
        "endpoints": totals,
    }
