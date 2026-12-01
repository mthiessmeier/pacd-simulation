"""Routing and approval burden for the guarded requests of a fully replayed episode."""

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import TypedDict, cast

from pacd_sim.configuration import ReviewOverridePolicy
from pacd_sim.metrics.fractions import fraction
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import PolicyDisposition

_TERMINAL = ("approved", "denied", "expired")
_ADMISSION_FAILURE = ("capacity", "refused")
_OUTCOMES = (*_TERMINAL, *_ADMISSION_FAILURE, "pending_at_horizon", "unrouted")
_AFTER_ASSESSMENT = (
    "approved",
    "denied",
    "unauthorized",
    "authorization_failed",
    "executed",
    "execution_failed",
    "verified",
    "verification_failed",
    "rolled_back",
    "rollback_failed",
)
_PACKAGE_FIELDS = {
    "contract",
    "referral_digest",
    "referral_decision_digest",
    "subject_id",
    "evidence_id",
    "evidence_digest",
    "policy_digest",
    "state_digest",
    "action",
    "action_digest",
    "submitted_tick",
    "due_tick",
    "expires_tick",
}
_BRIEF_PACKAGE_FIELDS = _PACKAGE_FIELDS | {"operator_brief"}
_CONTRACT_FIELDS = {
    "guarded-review-isolation-v1": _PACKAGE_FIELDS,
    "guarded-review-sensing-v1": _PACKAGE_FIELDS,
    "guarded-review-isolation-v2": _BRIEF_PACKAGE_FIELDS,
    "guarded-review-sensing-v2": _BRIEF_PACKAGE_FIELDS,
}


class _OverrideOpportunity(TypedDict):
    referral_id: str
    subject_id: str
    request_digest: str
    assessment_tick: int
    original_response: str
    final_response: str
    direction: str
    rationale: str
    downstream_events: list[str]


@dataclass
class _Escalation:
    referral_id: str
    subject_id: str
    referral_digest: str
    policy_digest: str
    state_digest: str
    tick: int
    outcome: str = "unrouted"
    request_digest: str | None = None
    terminal_tick: int | None = None
    opportunity: _OverrideOpportunity | None = None

    def observe(self, outcome: str, tick: int, payload: dict[str, str]) -> None:
        if outcome == "override_assessment":
            if self.terminal_tick is None and self.opportunity is None:
                self.opportunity = _OverrideOpportunity(
                    referral_id=self.referral_id,
                    subject_id=self.subject_id,
                    request_digest=payload["request_digest"],
                    assessment_tick=tick,
                    original_response=payload["original_response"],
                    final_response=payload["final_response"],
                    direction=payload["direction"],
                    rationale=payload["rationale"],
                    downstream_events=[],
                )
            return
        if outcome in _TERMINAL:
            if self.terminal_tick is not None:
                return
            self.outcome = outcome
            self.terminal_tick = tick
        if self.opportunity is not None and outcome in _AFTER_ASSESSMENT:
            self.opportunity["downstream_events"].append(outcome)


def _bound_package(binding: object, digest: object, subject: str, escalation: _Escalation) -> bool:
    # Independent replay already verified each field against the scenario, evidence,
    # governor and concrete action. Link that package to this particular escalation.
    if not isinstance(binding, dict):
        return False
    contract = binding.get("contract")
    return (
        isinstance(contract, str)
        and binding.keys() == _CONTRACT_FIELDS.get(contract)
        and binding["subject_id"] == subject
        and binding["referral_digest"] == escalation.referral_digest
        and binding["policy_digest"] == escalation.policy_digest
        and binding["state_digest"] == escalation.state_digest
        and binding["submitted_tick"] == escalation.tick
        and canonical_sha256(binding) == digest
    )


def _match_reviews(
    raw_rows: Iterable[Mapping[str, object]],
) -> tuple[list[_Escalation], list[_Escalation], int | None]:
    """Match admissions and their first terminal outcome in retained event order."""
    escalations: list[_Escalation] = []
    admissions: list[_Escalation] = []
    horizon: int | None = None
    awaiting: dict[tuple[str, str], _Escalation] = {}
    by_request: dict[tuple[str, str, str], _Escalation] = {}
    for row in raw_rows:
        kind = row["event_type"]
        if kind == "manifest":
            horizon = int(cast(float, row["tick"]))
        if kind not in ("safety_decision", "guarded_review"):
            continue
        referral, subject = cast(str, row["action_id"]), cast(str, row["entity_id"])
        key = (referral, subject)
        if kind == "safety_decision":
            awaiting.pop(key, None)
            if row["disposition"] == PolicyDisposition.ESCALATE:
                decision = json.loads(cast(str, row["payload_json"]))
                escalation = _Escalation(
                    referral,
                    subject,
                    decision["action_digest"],
                    decision["policy_digest"],
                    decision["state_digest"],
                    int(cast(float, row["tick"])),
                )
                escalations.append(escalation)
                awaiting[key] = escalation
            continue

        outcome = cast(str, row["outcome"])
        if outcome in ("override_assessment", "expired", *_AFTER_ASSESSMENT):
            payload = json.loads(cast(str, row["payload_json"]))
            entry = by_request.get((referral, subject, payload["request_digest"]))
            if entry is not None:
                entry.observe(outcome, int(cast(float, row["tick"])), payload)
        elif outcome in ("pending", *_ADMISSION_FAILURE) and (entry := awaiting.get(key)):
            payload = json.loads(cast(str, row["payload_json"]))
            if (
                outcome in _ADMISSION_FAILURE
                and payload["referral_digest"] == entry.referral_digest
            ):
                entry.outcome = outcome
                del awaiting[key]
            elif outcome == "pending" and _bound_package(
                payload.get("binding"), payload.get("request_digest"), subject, entry
            ):
                entry.outcome = "pending_at_horizon"
                entry.request_digest = payload["request_digest"]
                admissions.append(entry)
                by_request[referral, subject, payload["request_digest"]] = entry
                del awaiting[key]

    return escalations, admissions, horizon


def _routing(counts: Counter[str]) -> dict[str, object]:
    resolved = sum(counts[outcome] for outcome in _TERMINAL)
    return {
        "format": "pacd-review-routing-v1",
        "metric_id": "GOV-002",
        "routing_completeness": fraction(resolved, counts.total(), "fraction_of_escalations"),
        "package_count": resolved + counts["pending_at_horizon"],
        "outcome_counts": {outcome: counts[outcome] for outcome in _OUTCOMES},
    }


def _approval_burden(
    counts: Counter[str], admissions: list[_Escalation], horizon: int | None
) -> dict[str, object]:
    if horizon is None:
        raise ValueError("approval burden requires the verified episode horizon")
    waits: Counter[str] = Counter()
    requests: list[dict[str, object]] = []
    for request in admissions:
        stop = horizon if request.terminal_tick is None else request.terminal_tick
        if not request.tick <= stop <= horizon:
            raise ValueError("review wait falls outside the verified episode interval")
        wait = stop - request.tick
        waits[request.outcome] += wait
        requests.append(
            {
                "referral_id": request.referral_id,
                "subject_id": request.subject_id,
                "request_digest": request.request_digest,
                "submitted_tick": request.tick,
                "terminal_tick": request.terminal_tick,
                "outcome": request.outcome,
                "observed_wait_ticks": wait,
            }
        )

    resolved = sum(counts[outcome] for outcome in _TERMINAL)
    resolved_wait = sum(waits[outcome] for outcome in _TERMINAL)
    return {
        "format": "pacd-approval-burden-v1",
        "metric_id": "OPS-003",
        "clock_unit": "simulation_ticks",
        "horizon_tick": horizon,
        "escalation_count": counts.total(),
        "admission_outcomes": {
            outcome: counts[outcome] for outcome in (*_ADMISSION_FAILURE, "unrouted")
        },
        "request_count": len(requests),
        "wait_by_outcome": {
            outcome: {"count": counts[outcome], "observed_wait_sum_ticks": waits[outcome]}
            for outcome in (*_TERMINAL, "pending_at_horizon")
        },
        "resolved_wait_denominator": resolved,
        "resolved_wait_sum_ticks": resolved_wait,
        "mean_resolved_wait_ticks": resolved_wait / resolved if resolved else None,
        "observed_request_ticks": waits.total(),
        "override_count": None,
        "override_status": "unsupported",
        "requests": requests,
    }


def _approval_queue_distribution(
    admissions: list[_Escalation], horizon: int | None
) -> dict[str, object]:
    """Count elapsed half-open queue intervals and describe resolved and pending waits."""
    if horizon is None or horizon < 0:
        raise ValueError("Queue distributions require a verified episode horizon")
    changes: Counter[int] = Counter({0: 0, horizon: 0})
    waits: list[tuple[int, str]] = []
    pending = []
    bounds: list[int] = []
    observed_request_ticks = 0
    for request in admissions:
        stop = horizon if request.terminal_tick is None else request.terminal_tick
        if request.request_digest is None or not 0 <= request.tick <= stop <= horizon:
            raise ValueError("Queue distribution requires a bound request in the episode window")
        changes[request.tick] += 1
        changes[stop] -= 1
        elapsed = stop - request.tick
        bounds.append(elapsed)
        observed_request_ticks += elapsed
        if request.terminal_tick is None:
            pending.append({"request_digest": request.request_digest, "lower_bound_ticks": elapsed})
        else:
            waits.append((elapsed, request.request_digest))

    occupancy: Counter[int] = Counter()
    active = previous_tick = 0
    for tick, delta in sorted(changes.items()):
        if tick > previous_tick:
            occupancy[active] += tick - previous_tick
        active += delta
        previous_tick = tick
    area = sum(size * ticks for size, ticks in occupancy.items())
    if active != 0 or occupancy.total() != horizon or area != observed_request_ticks:
        raise ValueError("Queue occupancy does not reconcile to observed elapsed request time")

    histogram = Counter(duration for duration, _ in waits)
    durations = sorted(ticks for ticks, _ in waits)
    count = len(durations)
    median = Fraction(durations[(count - 1) // 2] + durations[count // 2], 2) if count else None
    maximum = max(histogram, default=None)
    return {
        "format": "pacd-approval-queue-distribution-v1",
        "clock_unit": "simulation_ticks",
        "horizon_ticks": horizon,
        "requests": len(admissions),
        "occupancy_histogram": [
            {"open_requests": size, "ticks": ticks} for size, ticks in sorted(occupancy.items())
        ],
        "peak_open_over_positive_time": max(occupancy, default=None),
        "observed_request_ticks": area,
        "mean_open_requests_exact": str(Fraction(area, horizon)) if horizon else None,
        "resolved_requests": len(waits),
        "resolved_wait_histogram": [
            {"ticks": ticks, "requests": n} for ticks, n in sorted(histogram.items())
        ],
        "mean_resolved_wait_ticks_exact": (
            str(Fraction(sum(ticks for ticks, _ in waits), len(waits))) if waits else None
        ),
        "median_resolved_wait_ticks_exact": str(median) if median is not None else None,
        "maximum_resolved_wait_ticks": maximum,
        "longest_resolved_request_digests": sorted(d for t, d in waits if t == maximum),
        "pending_at_horizon": pending,
        "maximum_wait_lower_bound_ticks": max(bounds, default=None),
        "maximum_wait_exact_ticks": None if pending else maximum,
    }


def guarded_review_projections(
    raw_rows: Iterable[Mapping[str, object]],
    *,
    include_review_routing: bool,
    include_approval_burden: bool,
    override_policy: ReviewOverridePolicy | None = None,
    include_approval_queue_distribution: bool = False,
) -> dict[str, dict[str, object]]:
    """Compute the requested projections using the same matched review lifecycles."""
    escalations, admissions, horizon = _match_reviews(raw_rows)
    counts = Counter(entry.outcome for entry in escalations)
    projections = {}
    if include_review_routing:
        projections["review_routing"] = _routing(counts)
    if include_approval_burden:
        burden = _approval_burden(counts, admissions, horizon)
        projections["approval_burden"] = burden
        if override_policy is not None:
            opportunities = [r.opportunity for r in admissions if r.opportunity is not None]
            vetoes = sum(o["direction"] == "approve_to_deny" for o in opportunities)
            events = Counter(event for o in opportunities for event in o["downstream_events"])
            burden.update(override_count=vetoes, override_status="measured")
            projections["review_overrides"] = {
                "format": "pacd-review-overrides-v1",
                "metric_id": "GOV-003",
                "override_policy": override_policy,
                "override_rate": fraction(
                    vetoes, len(opportunities), "fraction_of_timely_planned_approvals"
                ),
                "downstream_event_counts": {event: events[event] for event in _AFTER_ASSESSMENT},
                "opportunities": opportunities,
            }
    if include_approval_queue_distribution:
        projections["approval_queue_distribution"] = _approval_queue_distribution(
            admissions, horizon
        )
    return projections


def review_routing_metrics(raw_rows: Iterable[Mapping[str, object]]) -> dict[str, object]:
    """Reconcile every actual escalation to its own package and review resolution."""
    return guarded_review_projections(
        raw_rows, include_review_routing=True, include_approval_burden=False
    )["review_routing"]
