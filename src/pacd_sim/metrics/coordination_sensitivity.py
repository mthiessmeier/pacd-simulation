"""Descriptive leave-one-development-seed-out analysis of verified POL-007 pairs."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal, TypedDict

from pacd_sim.reproducibility.canonical import canonical_sha256

if TYPE_CHECKING:
    from pacd_sim.comparison import ComparisonInputs, PlannedAttempt
    from pacd_sim.metrics.coordination import PairRow

type Endpoint = Literal["forwarded_referrals", "unavailable_mission_ticks"]
ENDPOINTS: tuple[Endpoint, ...] = ("forwarded_referrals", "unavailable_mission_ticks")


class SeedEndpoint(TypedDict):
    status: Literal["measured", "unmeasured", "conflicting_repeats"]
    measured_pair_count: int
    difference: int | None


def _seed_endpoint(rows: list[PairRow], endpoint: Endpoint) -> SeedEndpoint:
    # The eligible rows already passed the ordinary within-pair trace and configuration checks.
    traces = {row["coordinated"]["decision_inputs_sha256"] for row in rows}
    coordinated = {row["coordinated"][endpoint] for row in rows} - {None}
    independent = {row["independent"][endpoint] for row in rows} - {None}
    deltas = [
        difference
        for row in rows
        if (difference := row["independent_minus_coordinated"][endpoint]) is not None
    ]
    if len(traces) > 1 or len(coordinated) > 1 or len(independent) > 1:
        return SeedEndpoint(
            status="conflicting_repeats", measured_pair_count=len(deltas), difference=None
        )
    return SeedEndpoint(
        status="measured" if deltas else "unmeasured",
        measured_pair_count=len(deltas),
        difference=deltas[0] if deltas else None,
    )


def _estimate(
    counts: Counter[str], total: int, omit: SeedEndpoint | None = None
) -> dict[str, object]:
    remaining = counts.copy()
    if omit is not None:
        remaining[omit["status"]] -= 1
        if omit["difference"] is not None:
            total -= omit["difference"]
    measured = remaining["measured"]
    conflicts = remaining["conflicting_repeats"]
    available = measured > 0 and conflicts == 0
    return {
        "measured_seed_count": measured,
        "unmeasured_seed_count": remaining["unmeasured"],
        "conflicting_seed_count": conflicts,
        "sum_difference": total if available else None,
        "mean_difference": total / measured if available else None,
    }


def _group_report(rows_by_seed: Mapping[int, list[PairRow]]) -> dict[str, object]:
    seeds = sorted(rows_by_seed)
    endpoints: dict[Endpoint, dict[int, SeedEndpoint]] = {key: {} for key in ENDPOINTS}
    seed_rows = []
    for seed in seeds:
        rows = rows_by_seed[seed]
        matched = [row for row in rows if row["status"] == "matched"]
        for key in ENDPOINTS:
            endpoints[key][seed] = _seed_endpoint(matched, key)
        seed_rows.append(
            {
                "seed": seed,
                "pair_ids": sorted(row["pair_id"] for row in rows),
                "matched_pair_count": len(matched),
                "endpoints": {key: endpoints[key][seed] for key in ENDPOINTS},
            }
        )

    summaries = {}
    for key, values in endpoints.items():
        counts: Counter[str] = Counter(item["status"] for item in values.values())
        total = sum(
            item["difference"] for item in values.values() if item["difference"] is not None
        )
        summaries[key] = {
            "unit": f"{key}_per_measured_development_seed",
            "all_seeds": _estimate(counts, total),
            "leave_one_seed_out": [
                {"omitted_seed": seed, **_estimate(counts, total, values[seed])} for seed in seeds
            ],
        }
    return {"seeds": seed_rows, "endpoints": summaries}


def coordination_seed_sensitivity(
    rows: list[PairRow], pairs: Mapping[str, tuple[PlannedAttempt, PlannedAttempt]]
) -> dict[str, object]:
    groups: dict[tuple[ComparisonInputs, ComparisonInputs], dict[int, list[PairRow]]] = {}
    for row in rows:
        coordinated, independent = pairs[row["pair_id"]]
        by_seed = groups.setdefault((coordinated.expected, independent.expected), defaultdict(list))
        by_seed[row["seed"]].append(row)

    reports = []
    for (coordinated_inputs, independent_inputs), by_seed in groups.items():
        inputs = {
            "coordinated": coordinated_inputs.model_dump(),
            "independent": independent_inputs.model_dump(),
        }
        reports.append(
            {
                "inputs_sha256": canonical_sha256(inputs),
                "inputs": inputs,
                **_group_report(by_seed),
            }
        )
    return {
        "format": "pacd-coordination-seed-sensitivity-v1",
        "groups": sorted(reports, key=lambda group: str(group["inputs_sha256"])),
    }
