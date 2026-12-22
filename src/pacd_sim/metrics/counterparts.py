"""Trace a system comparison to same-condition controls in one pinned development plan."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from itertools import combinations
from typing import Any

from pacd_sim.comparison import ComparisonPlan, PlannedAttempt
from pacd_sim.constants import GUARDED_SCENARIO_FILES

type _Row = Mapping[str, Any]

# The two ordinary review rules share a detector and an episode gate in these fixtures.
# Coordinated and independent specialist teams are different conditions.
_EMITTERS = {
    "static_signal_review_v1": "defenders.baselines.static",
    "pacd_corroborated_review_v1": "defenders.pacd.corroboration",
}


@dataclass(frozen=True)
class Deliveries:
    """Digest of the ordered tick, subject and signal from both verified raw peers."""

    count: int
    sha256: str


def _context(attempt: PlannedAttempt) -> dict[str, object]:
    expected = attempt.expected
    contract = expected.condition_contract
    return {
        "scenario": expected.scenario,
        "events_sha256": expected.events_sha256,
        "code_commit": expected.code_commit,
        "seed_registry_sha256": expected.seed_registry_sha256,
        "seed": attempt.seed,
        "metric_dictionary_sha256": expected.metric_dictionary_sha256,
        "comparison_context_sha256": contract.comparison_context_sha256 if contract else None,
    }


def _exclusion(
    attempt: PlannedAttempt,
    row: _Row,
    observed: _Row | None,
    deliveries: Deliveries | None,
    digest: str,
) -> str | None:
    binding = attempt.native_mode(digest)
    if binding is None:
        return "no_native_contract"
    contract = binding.contract
    if row["status"] != "COMPLETED":
        return "attempt_not_completed"
    if (
        observed is None
        or row.get("mode_binding") != binding.model_dump()
        or observed["access"] != contract.model_dump()
        or observed["config_sha256"] != attempt.expected.config_sha256
    ):
        return "missing_or_inconsistent_condition_evidence"
    if f"{attempt.expected.scenario}.yaml" not in GUARDED_SCENARIO_FILES:
        return "outside_guarded_scenarios"
    source = _EMITTERS.get(contract.condition)
    if source is None or contract.actions != "require_human_review":
        return "outside_two_review_rules"
    decisions = observed["proposals"]
    if (
        deliveries is None
        or not deliveries.count
        or decisions["decision_count"] != deliveries.count
        or decisions["decision_rows_by_source"] != {source: deliveries.count}
    ):
        return "unverified_decision_coverage"
    return None


def _control_exclusion(
    system: PlannedAttempt,
    control: PlannedAttempt,
    exclusions: Mapping[str, str | None],
    deliveries: Mapping[str, Deliveries],
) -> str | None:
    if system.expected.condition != control.expected.condition:
        return "different_condition"
    if control.expected.condition_contract is None:
        return "no_native_contract"
    candidate = _context(control)
    for field, value in _context(system).items():
        if value != candidate[field]:
            return f"different_{field}"
    if system.expected != control.expected:
        return "different_condition_inputs"
    if reason := exclusions[system.attempt_id] or exclusions[control.attempt_id]:
        return reason
    if deliveries[system.attempt_id] != deliveries[control.attempt_id]:
        return "different_deliveries"
    return None


def _budget_review(
    links: Mapping[str, list[str]], rows: Mapping[str, _Row], observed: Mapping[str, _Row]
) -> dict[str, object]:
    """Compare recorded limits separately from observed spend, without inferring capacity."""
    records = []
    for system_id, controls in links.items():
        for key in (system_id, *controls):
            record = observed[key]
            records.append(
                {
                    **record["runtime"],
                    **record["planning_budget"],
                    "hardware_allocation": record["hardware_allocation"],
                    "allocated_worker_policy_sha256": rows[key].get(
                        "allocated_worker_policy_sha256"
                    ),
                }
            )
    missing, differing = [], []
    for field in records[0]:
        known = [r[field] for r in records if r[field] not in (None, "UNAVAILABLE")]
        if len(known) != len(records):
            missing.append(field)
        if known and any(value != known[0] for value in known):
            differing.append(field)
    return {"unknown_fields": missing, "differing_fields": differing, "capacity_parity": None}


def controlled_counterparts(
    plan: ComparisonPlan,
    digest: str,
    rows: Sequence[_Row],
    observations: Mapping[str, _Row],
    deliveries: Mapping[str, Deliveries],
    *,
    mixed: bool,
) -> dict[str, object]:
    """Keep every enrolled occurrence. A match only describes inputs and action access."""
    systems = [a for a in plan.attempts if a.comparison_mode == "system_level"]
    controls = [a for a in plan.attempts if a.comparison_mode == "controlled"]
    by_id = {r["attempt_id"]: r for r in rows}
    exclusions = {
        a.attempt_id: _exclusion(
            a,
            by_id[a.attempt_id],
            observations.get(a.attempt_id),
            deliveries.get(a.attempt_id),
            digest,
        )
        for a in plan.attempts
    }
    matches: dict[str, list[str]] = {}
    rejected: dict[str, dict[str, str]] = {}
    for system in systems:
        key = system.attempt_id
        matches[key], rejected[key] = [], {}
        for control in controls:
            reason = _control_exclusion(system, control, exclusions, deliveries)
            if reason is None and not mixed:
                matches[key].append(control.attempt_id)
            else:
                rejected[key][control.attempt_id] = reason or "incompatible_metric_definitions"

    # Membership is determined from declarations before checking completion or eligibility.
    pairs = []
    paired = set()
    matched = 0
    for a, b in combinations(systems, 2):
        left, right = a.expected.condition_contract, b.expected.condition_contract
        if (
            left is None
            or right is None
            or left.condition == right.condition
            or _context(a) != _context(b)
        ):
            continue
        ids = [a.attempt_id, b.attempt_id]
        paired.update(ids)
        differing = [
            k for k in ("observations", "actions") if getattr(left, k) != getattr(right, k)
        ]
        reason = None
        if mixed:
            reason = "incompatible_metric_definitions"
        elif any(by_id[i]["status"] != "COMPLETED" for i in ids):
            reason = "system_attempt_not_completed"
        elif differing:
            reason = "different_access"
        elif exclusions[a.attempt_id] or exclusions[b.attempt_id]:
            reason = "system_condition_ineligible"
        elif deliveries[a.attempt_id] != deliveries[b.attempt_id]:
            reason = "different_system_deliveries"
        elif not all(matches[i] for i in ids):
            reason = "missing_control_for_condition"
        links = {i: matches[i] for i in ids} if reason is None else None
        matched += int(links is not None)
        pairs.append(
            {
                "system_attempts": ids,
                "differing_access": differing,
                "reason": reason,
                "controlled_attempts": links,
                "budget_review": _budget_review(links, by_id, observations) if links else None,
            }
        )

    slots = []
    for attempt in plan.attempts:
        key = attempt.attempt_id
        unpaired = None
        if attempt.comparison_mode == "system_level" and key not in paired:
            unpaired = (
                "no_distinct_condition_in_context"
                if attempt.expected.condition_contract
                else "no_native_contract"
            )
        slots.append(
            {
                "attempt_id": key,
                "deliveries": asdict(deliveries[key]) if key in deliveries else None,
                "exclusion": exclusions[key],
                "unpaired_reason": unpaired,
                "corresponding_controls": matches.get(key),
                "excluded_controls": rejected.get(key),
            }
        )
    return {
        "format": "pacd-controlled-counterparts-v1",
        "scope": "guarded_review_inputs_and_action_access",
        "membership_basis": "all_distinct_condition_attempts_in_same_declared_context",
        "plan_sha256": digest,
        "attempts": slots,
        "system_pairs": pairs,
        "matched_system_pairs": matched,
        "declared_system_pairs": len(pairs),
    }
