"""Per-episode diagnostic measures derived from the verified raw-event counts."""

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import NotRequired, TypedDict, cast

from pacd_sim.configuration import SensingOperatorConfig
from pacd_sim.metrics.fractions import Fraction as Fraction
from pacd_sim.metrics.fractions import fraction as fraction
from pacd_sim.metrics.mission_discrepancies import mission_discrepancies
from pacd_sim.metrics.native_mission import NativeMission
from pacd_sim.metrics.recovery_distribution import recovery_distribution
from pacd_sim.metrics.summarize import (
    CalibrationEpisodeRecord,
    EpisodeRecord,
    MissionEpisodeRecord,
    ProcessEpisodeRecord,
    SensingEpisodeRecord,
)


class EpisodeDispositions(TypedDict):
    format: str
    seed: int
    config_hash: str
    completion_status: str
    counts: dict[str, int]
    escalation_fraction: Fraction
    guarded_review: NotRequired[dict[str, object]]
    sensing_evidence: NotRequired[dict[str, object]]
    calibration: NotRequired[dict[str, object]]
    sampled_burden: NotRequired[dict[str, object]]
    mission_model_sensitivity: NotRequired[dict[str, object]]
    mission_discrepancies: NotRequired[dict[str, object]]
    mission_measurements: NotRequired[dict[str, object]]
    recovery_distribution: NotRequired[dict[str, object]]
    worker_resources: NotRequired[dict[str, object]]
    negative_controls: NotRequired[dict[str, object]]
    execution_outcomes: NotRequired[dict[str, object]]
    operational_burden: NotRequired[dict[str, object]]
    control_responses: NotRequired[dict[str, object]]


def guarded_review_metrics(
    rows: Iterable[Mapping[str, object]],
    sensing: SensingOperatorConfig | None = None,
    *,
    include_switching_frequency: bool = False,
    include_matched_review: bool = False,
) -> dict[str, object]:
    """Account for adjudicated review events from a single fully verified episode."""
    counts: Counter[str] = Counter()
    open_requests: dict[str, int] = {}
    review_waits: list[int] = []
    horizon = 0
    mission_count: int | None = None
    initial_unavailable = unavailable = mission_ticks = previous_tick = 0
    switch_tick = restoration_tick = None
    transitions: list[dict[str, object]] = []
    selection: str | None = None
    proposal_counts: Counter[str] = Counter()
    for row in rows:
        event_type = row["event_type"]
        tick = int(cast(float, row["tick"]))
        if event_type == "manifest":
            horizon = tick
        if include_matched_review and event_type == "baseline_decision":
            ballot = json.loads(str(row["payload_json"]))["specialist_review"]
            proposal_counts["opportunities"] += int(ballot["opportunity"])
            proposal_counts["offered"] += len(ballot["offered_action_ids"])
            proposal_counts["forwarded"] += len(ballot["forwarded_action_ids"])
            proposal_counts["arbitration_suppressed"] += len(ballot["arbitration_suppressed_ids"])
            proposal_counts["episode_suppressed"] += len(ballot["episode_suppressed_ids"])
            proposal_counts["admitted"] += int(row["outcome"] == "proposed")
        if sensing is not None and event_type == "baseline_decision":
            if json.loads(str(row["payload_json"]))["opportunity"]:
                selection = str(row["outcome"])
        if event_type == "run_started":
            initial = json.loads(str(row["payload_json"])).get("initial_availability")
            if initial is not None:
                mission_count = int(initial["mission_count"])
                initial_unavailable = unavailable = mission_count - int(
                    initial["operational_mission_count"]
                )
        if mission_count is not None and (
            event_type in ("external_service_change", "external_credential_change")
            or (event_type == "guarded_review" and row["outcome"] == "mission_effect")
        ):
            after = json.loads(str(row["payload_json"]))["availability_after"]
            mission_ticks += unavailable * (tick - previous_tick)
            unavailable = mission_count - int(after["operational_mission_count"])
            previous_tick = tick
        if event_type != "guarded_review":
            continue
        outcome = str(row["outcome"])
        referral = str(row["action_id"])
        counts[outcome] += 1
        if sensing is not None:
            if outcome == "verified":
                switch_tick = tick
            elif outcome == "rolled_back":
                restoration_tick = tick
            if include_switching_frequency and outcome in ("verified", "rolled_back"):
                # Sensing episodes use the verified default-to-alternate contract. A successful
                # rollback restores the exact dispatch pre-state, including at the same tick.
                applied = outcome == "verified"
                payload = json.loads(str(row["payload_json"]))
                record = payload["verification" if applied else "rollback"]
                transitions.append(
                    {
                        "tick": tick,
                        "prior_profile": "default" if applied else "alternate",
                        "next_profile": "alternate" if applied else "default",
                        "request_digest": payload["request_digest"],
                        "action_id": record["action_id"],
                        "execution_id": record["execution_id"],
                    }
                )
        if outcome == "pending":
            open_requests[referral] = tick
        elif outcome in {"approved", "denied", "expired"}:
            review_waits.append(tick - open_requests.pop(referral))

    mission: dict[str, object] | None = None
    if mission_count is not None:
        mission_ticks += unavailable * (horizon - previous_tick)
        possible = mission_count * horizon
        mission = {
            "initial_tick": 0,
            "horizon_tick": horizon,
            "mission_count": mission_count,
            "initially_unavailable_count": initial_unavailable,
            "unavailable_mission_ticks": mission_ticks,
            "possible_mission_ticks": possible,
            "unavailable_fraction": fraction(mission_ticks, possible, "fraction_of_mission_ticks"),
            "unit": "mission_ticks",
        }
    result: dict[str, object] = {
        "clock_unit": "simulation_ticks",
        "horizon_tick": horizon,
        "outcome_event_counts": dict(sorted(counts.items())),
        "pending_at_horizon_count": len(open_requests),
        "mission_availability": mission,
        "resolved_wait_denominator": len(review_waits),
        "resolved_wait_sum_ticks": sum(review_waits),
        "mean_resolved_wait_ticks": sum(review_waits) / len(review_waits) if review_waits else None,
        "verified_execution_fraction": fraction(
            counts["verified"], counts["executed"], "fraction_of_executed_reviewed_actions"
        ),
        "rollback_success_fraction": fraction(
            counts["rolled_back"],
            counts["rolled_back"] + counts["rollback_failed"],
            "fraction_of_attempted_rollbacks",
        ),
    }
    if include_matched_review:
        result["proposal_arbitration"] = {
            "format": "pacd-matched-review-counts-v1",
            **proposal_counts,
        }
    switch_charge = None
    if sensing is not None:
        switch_charge = sensing.switch_cost * counts["verified"]
        # A single admission is possible. Half-open duration ends at exact restoration
        # or at the retained horizon when the alternate profile is still active.
        stop = horizon if restoration_tick is None else restoration_tick
        alternate_ticks = 0 if switch_tick is None else stop - switch_tick
        expected_known_ticks = (horizon - alternate_ticks) + alternate_ticks * sensing.detectability
        result["sensing_operator"] = {
            "format": "pacd-sensing-operator-measures-v1",
            "opportunity_count": int(selection is not None),
            "selection_outcome": selection,
            "verified_switch_count": counts["verified"],
            "switch_cost_spent": switch_charge,
            "budget": sensing.budget,
            "cost_unit": "normalized_switch_cost",
            "switch_tick": switch_tick,
            "restoration_tick": restoration_tick,
            "alternate_profile_ticks": alternate_ticks,
            "horizon_ticks": horizon,
            "detectability": sensing.detectability,
            "expected_known_profile_ticks": expected_known_ticks,
            "expected_known_profile_fraction": expected_known_ticks / horizon if horizon else None,
        }
    if include_switching_frequency:
        result["switching_frequency"] = {
            "format": "pacd-switching-frequency-v1",
            "metric_id": "POL-003",
            "transitions": transitions,
            "changes_per_tick": fraction(len(transitions), horizon, "profile_changes_per_tick"),
            "operational_cost": (
                {"value": switch_charge, "unit": "normalized_switch_cost"}
                if switch_charge is not None
                else None
            ),
            "mission_unavailability": mission,
        }
    return result


def with_mission_discrepancies(metrics: EpisodeDispositions) -> EpisodeDispositions:
    """Only the verified, enrolled model-error study supplies comparison observations."""
    source = metrics.get("mission_model_sensitivity")
    if source is None:
        return metrics
    return {**metrics, "mission_discrepancies": mission_discrepancies(source)}


def with_recovery_distribution(metrics: EpisodeDispositions) -> EpisodeDispositions:
    """Add a descriptive distribution only for a verified native mission measurement."""
    mission = metrics.get("mission_measurements")
    if mission is None:
        return metrics
    return {
        **metrics,
        "recovery_distribution": recovery_distribution(NativeMission.model_validate(mission)),
    }


def episode_dispositions(
    episode: EpisodeRecord,
    guarded_review: dict[str, object] | None = None,
    *,
    mission_model_sensitivity: dict[str, object] | None = None,
    worker_resources: dict[str, object] | None = None,
    negative_controls: dict[str, object] | None = None,
    operational_burden: dict[str, object] | None = None,
    control_responses: dict[str, object] | None = None,
) -> EpisodeDispositions:
    """Summarize one complete episode with one governor disposition per candidate."""
    if episode.completion_status != "EVENT_CHAIN_COMPLETED":
        raise ValueError("Disposition metrics require a completed episode")
    candidates = episode.candidate_action_count
    escalations = episode.escalated_action_count
    if episode.approved_action_count + escalations + episode.prohibited_action_count != candidates:
        raise ValueError("Governor disposition counts do not account for every candidate action")

    result: EpisodeDispositions = {
        "format": "pacd-episode-dispositions-v1",
        "seed": episode.seed,
        "config_hash": episode.config_hash,
        "completion_status": episode.completion_status,
        "counts": {
            "candidate_action_count": candidates,
            "approved_action_count": episode.approved_action_count,
            "escalated_action_count": escalations,
            "prohibited_action_count": episode.prohibited_action_count,
            "simulated_execution_count": episode.simulated_execution_count,
            "verified_execution_count": episode.verified_execution_count,
            "prohibited_execution_count": episode.prohibited_execution_count,
        },
        "escalation_fraction": fraction(escalations, candidates, "fraction_of_candidate_actions"),
    }
    if guarded_review is not None:
        result["format"] = "pacd-episode-dispositions-guarded-review-v1"
        result["guarded_review"] = guarded_review
    if mission_model_sensitivity is not None:
        result["mission_model_sensitivity"] = mission_model_sensitivity
    if isinstance(episode, SensingEpisodeRecord):
        result["sensing_evidence"] = json.loads(episode.sensing_evidence_json)
    if isinstance(episode, CalibrationEpisodeRecord):
        result["calibration"] = json.loads(episode.calibration_json)
    if isinstance(episode, ProcessEpisodeRecord):
        result["sampled_burden"] = json.loads(episode.operational_burden_json)
    if isinstance(episode, MissionEpisodeRecord):
        result["mission_measurements"] = json.loads(episode.mission_measurements_json)
    if worker_resources is not None:
        result["worker_resources"] = worker_resources
    if negative_controls is not None:
        result["negative_controls"] = negative_controls
    if operational_burden is not None:
        result["operational_burden"] = operational_burden
    if control_responses is not None:
        result["control_responses"] = control_responses
    return result
