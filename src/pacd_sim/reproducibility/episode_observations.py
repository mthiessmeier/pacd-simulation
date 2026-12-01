"""Check cross-event source identities before reducing native evaluator measurements."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pacd_sim.configuration import GuardedReviewConfig, ScenarioConfig
from pacd_sim.constants import (
    DIAGNOSTIC_COMPROMISE_THRESHOLD,
    MATCHED_REVIEW_NAMES,
    MATCHED_SUBMISSION_ORDINAL,
)
from pacd_sim.reproducibility.canonical import canonical_sha256


def _ballot(
    policy: str,
    ordinal: int,
    decision: dict[str, Any],
    subject: str,
    tick: int,
    signal: float,
    history: dict[str, tuple[int, bool]],
) -> None:
    record = decision.get("specialist_review")
    if policy not in MATCHED_REVIEW_NAMES:
        if record is not None:
            raise ValueError("Unexpected specialist ballot for the selected condition")
        return
    if not isinstance(record, dict):
        raise ValueError("Matched condition decision requires its complete specialist ballot")
    prior = history.get(subject)
    if prior is not None and tick - prior[0] > 3:
        prior = None
    elevated = subject != "synthetic-unknown" and signal >= 0.75
    confirmed = elevated and prior is not None and (prior[0] < tick or prior[1])
    expected_corroboration = (
        "no_subject"
        if subject == "synthetic-unknown"
        else "below_threshold"
        if not elevated
        else "proposed"
        if confirmed
        else "awaiting_corroboration"
    )
    prior_tick = prior[0] if prior else None
    if (
        record.get("corroboration_outcome") != expected_corroboration
        or "previous_elevated_tick" not in record
        or type(record["previous_elevated_tick"]) is not type(prior_tick)
        or record["previous_elevated_tick"] != prior_tick
    ):
        raise ValueError("Specialist history contradicts its observed reading prefix")
    if elevated:
        history[subject] = tick, confirmed
    else:
        history.pop(subject, None)
    roles = record.get("role_action_ids")
    if roles != {
        "static": f"action-static-review-{ordinal}" if elevated else None,
        "pacd": f"action-pacd-review-{ordinal}" if confirmed else None,
    }:
        raise ValueError("Incomplete specialist role identities")
    eligible = []
    for role in ("pacd", "static"):
        member = roles[role]
        if member is not None:
            if member != f"action-{role}-review-{ordinal}":
                raise ValueError("Specialist proposal belongs to a different role or delivery")
            eligible.append(member)
    opportunity = ordinal == MATCHED_SUBMISSION_ORDINAL
    offered = eligible if opportunity else []
    coordinated = policy == "review_coordinated_v1"
    forwarded = offered[:1] if coordinated else offered
    rule = (
        "minimum_cost_then_stable_order_per_type_and_target"
        if coordinated
        else "forward_all_in_stable_order"
    )
    admitted = decision["candidate_action_id"]
    suppressed = [action for action in forwarded if action != admitted]
    if (
        record.get("opportunity") is not opportunity
        or record.get("selection_rule") != rule
        or record.get("offered_action_ids") != offered
        or record.get("forwarded_action_ids") != forwarded
        or record.get("arbitration_suppressed_ids") != offered[len(forwarded) :]
        or record.get("episode_suppressed_ids") != suppressed
        or (admitted is not None and (not forwarded or admitted != forwarded[0]))
    ):
        raise ValueError("Offered, forwarded, suppressed and admitted specialist actions disagree")


def _remember_availability(store: dict[str, dict[str, Any]], summary: dict[str, Any]) -> None:
    digest = summary["availability_digest"]
    for group, subset in (
        ("entity_count", "available_entity_count"),
        ("service_count", "available_service_count"),
        ("mission_count", "operational_mission_count"),
    ):
        if (
            type(summary.get(group)) is not int
            or type(summary.get(subset)) is not int
            or not 0 <= summary[subset] <= summary[group]
        ):
            raise ValueError("Availability counts contradict the recorded population")
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(ch not in "0123456789abcdef" for ch in digest)
        or store.setdefault(digest, summary) != summary
    ):
        raise ValueError("Availability identity has inconsistent observed counts")


@dataclass
class _ReviewObservations:
    settings: GuardedReviewConfig | None
    admissions: dict[str, tuple[object, object, object]] = field(default_factory=dict)
    scheduled: dict[str, tuple[int, int]] = field(default_factory=dict)
    expected_assessments: set[str] = field(default_factory=set)
    assessments: set[str] = field(default_factory=set)
    resolved: set[str] = field(default_factory=set)

    def wake_tick(self, due: int, expiry: int) -> int:
        return (
            expiry + 1
            if self.settings and self.settings.response == "no_response"
            else min(due, expiry + 1)
        )

    def observe(
        self, row: Mapping[str, object], payload: dict[str, Any], following: Mapping[str, object]
    ) -> None:
        outcome = row["outcome"]
        if outcome not in {"pending", "approved", "denied", "expired", "override_assessment"}:
            return
        override = self.settings.override_policy if self.settings else None
        key = payload.get("request_digest")
        if not isinstance(key, str):
            raise ValueError("Queue observation requires an original request digest")
        if outcome == "pending":
            self.admissions[key] = (
                row["action_id"],
                row["entity_id"],
                payload["binding"]["due_tick"],
            )
            binding = payload["binding"]
            settings = self.settings
            if settings is None:
                raise ValueError("A review was admitted without a governed queue")
            start = payload_tick(row)
            due, expiry = start + settings.delay_ticks, start + settings.validity_ticks
            if (
                type(binding["due_tick"]) is not int
                or type(binding["expires_tick"]) is not int
                or binding["due_tick"] != due
                or binding["expires_tick"] != expiry
            ):
                raise ValueError("Admission timing differs from the governed queue")
            self.scheduled[key] = due, expiry
            if (
                override is not None
                and self.settings is not None
                and self.settings.response == "approve"
                and binding["due_tick"] == binding["action"]["tick"]
                and binding["due_tick"] <= min(binding["expires_tick"], self.settings.end_tick)
            ):
                self.expected_assessments.add(key)
        elif outcome in {"approved", "denied", "expired"}:
            if key not in self.scheduled or key in self.resolved or self.settings is None:
                raise ValueError("Review ruling lacks its original unique admission")
            due, expiry = self.scheduled[key]
            tick = payload_tick(row)
            wanted = (
                "expired"
                if tick > expiry
                else "denied"
                if (
                    self.settings.response == "deny"
                    or (override == "veto_approval" and tick == due)
                )
                else "approved"
            )
            if tick != self.wake_tick(due, expiry) or outcome != wanted:
                raise ValueError("Review ruling or wait contradicts the governed queue")
            self.resolved.add(key)
        elif outcome == "override_assessment":
            veto = override == "veto_approval"
            if (
                override is None
                or key in self.assessments
                or self.admissions.get(key) != (row["action_id"], row["entity_id"], row["tick"])
                or payload.get("override_policy") != override
                or payload.get("original_response") != "approve"
                or payload.get("final_response") != ("deny" if veto else "approve")
                or payload.get("direction") != ("approve_to_deny" if veto else "none")
                or payload.get("rationale")
                != ("preserve_mission_continuity" if veto else "retain_planned_response")
            ):
                raise ValueError(
                    "Override assessment conflicts with its enrolled request or observed ruling"
                )

            if (
                following["event_type"] != "guarded_review"
                or following["outcome"] != ("denied" if veto else "approved")
                or following["action_id"] != row["action_id"]
                or following["entity_id"] != row["entity_id"]
                or following["tick"] != row["tick"]
                or json.loads(str(following["payload_json"])).get("request_digest") != key
            ):
                raise ValueError("Override assessment lacks its corresponding terminal ruling")
            self.assessments.add(key)

    def finish(self) -> None:
        if self.assessments != self.expected_assessments:
            raise ValueError("Override assessments do not cover the eligible admitted requests")
        if self.settings is not None and self.resolved != {
            key
            for key, (due, expiry) in self.scheduled.items()
            if self.wake_tick(due, expiry) <= self.settings.end_tick
        }:
            raise ValueError(
                "Resolved and censored requests do not reconcile to the governed horizon"
            )


def _implicit_candidates(scenario: ScenarioConfig, rows: list[dict[str, object]]) -> None:
    """Attribute the single scripted candidate roster to its original belief snapshot."""
    observations = {e.id: e for e in scenario.events}
    beliefs: dict[str, float] = {}
    snapshot: set[str] | None = None
    selected_event = False
    trigger_tick = None
    seen = []
    actions = {a.id: a for a in scenario.actions}
    for row in rows:
        kind = row["event_type"]
        if kind not in {"observation", "hypothesis", "candidate_action"}:
            continue
        data = json.loads(str(row["payload_json"]))
        if kind == "observation":
            selected_event = (
                snapshot is None and observations[data["event_id"]].kind == "simulated_adversary"
            )
        elif kind == "hypothesis":
            probability = data["compromise_probability"]
            if type(probability) not in (float, int) or not 0 <= probability <= 1:
                raise ValueError("Invalid belief in the implicit candidate source")
            beliefs[str(row["entity_id"])] = probability
            if selected_event:
                # The diagnostic source takes its proposal snapshot before evaluating any
                # member of this configured roster. Later dispatches cannot change the snapshot.
                snapshot = {
                    session.id
                    for session in scenario.sessions
                    if beliefs.get(session.identity_id, 0.0) >= DIAGNOSTIC_COMPROMISE_THRESHOLD
                }
                trigger_tick = row["tick"]
                selected_event = False
        else:
            action = actions.get(str(row["action_id"]))
            if (
                snapshot is None
                or action is None
                or row["tick"] != trigger_tick
                or row["entity_id"] != action.target_id
                or data["configuration_version"] != scenario.protocol_version
                or data["action_type"] != action.action_type
                or data["reversible"] is not action.reversible
                or data["requested_authority"] != action.requested_authority
            ):
                raise ValueError(
                    "Implicit candidate contradicts its original configured occurrence"
                )
            proposed = (
                action.action_type == "isolate_session"
                and action.target_id in snapshot
                and action.reversible
                and action.requested_authority == "automatic"
            )
            expected = "defender-pacd-diagnostic" if proposed else "diagnostic-safety-probe"
            if data["proposer"] != expected:
                raise ValueError(
                    "Implicit candidate issuer differs from its original observed proposal"
                )
            seen.append(action.id)
    if seen != (list(actions) if snapshot is not None else []):
        raise ValueError("Implicit candidate sequence differs from its original declared roster")


def validate_episode_observations(scenario: ScenarioConfig, rows: list[dict[str, object]]) -> None:
    available: dict[str, dict[str, Any]] = {}
    state_availability: dict[str, str] = {}
    last_availability: str | None = None
    submitted: set[int] = set()
    queue = _ReviewObservations(scenario.guarded_review)
    reads = 0
    first = rows[0]
    null_identity = canonical_sha256(
        {
            "evidence_label": first["evidence_label"],
            "schema_version": first["schema_version"],
            "name": "null_diagnostic_baseline",
            "observations": "synthetic_only",
            "actions": "none",
        }
    )
    review_enabled = first["condition_id"] != null_identity
    if not review_enabled:
        _implicit_candidates(scenario, rows)
    decisions = 0
    history: dict[str, tuple[int, bool]] = {}
    signal = 0.0
    last_read_tick = 0
    if scenario.guarded_review is not None and rows[-1]["tick"] != scenario.guarded_review.end_tick:
        raise ValueError("Episode terminal tick differs from the governed review horizon")
    for index, row in enumerate(rows):
        kind = row["event_type"]
        payload = json.loads(str(row["payload_json"]))
        if kind == "observation":
            reads += 1
            last_read_tick = payload_tick(row)
            signal = payload["signal"]
        if kind in {"baseline_decision", "defender_decision"}:
            policy = payload["policy"]
            expected = {
                "evidence_label": row["evidence_label"],
                "schema_version": row["schema_version"],
                "name": policy,
                "observations": "synthetic_only",
                "actions": "require_human_review",
            }
            if canonical_sha256(expected) != row["condition_id"]:
                raise ValueError("Condition decision contradicts the original condition identity")
            decisions += 1
            _ballot(policy, reads, payload, str(row["entity_id"]), last_read_tick, signal, history)
            candidate = payload["candidate_action_id"]
            if (candidate is not None) != (row["outcome"] == "proposed"):
                raise ValueError("Condition decision outcome contradicts its submission")
            if candidate is not None:
                following = rows[index + 1]
                if (
                    following["event_type"] != "candidate_action"
                    or following["outcome"] != "candidate_only"
                    or following["action_id"] != candidate
                    or following["tick"] != row["tick"]
                    or following["entity_id"] != row["entity_id"]
                    or json.loads(str(following["payload_json"])).get("proposer") != policy
                ):
                    raise ValueError(
                        "Submitted candidate does not match its original condition decision"
                    )
                submitted.add(index + 1)
        if kind == "candidate_action" and index not in submitted:
            if review_enabled or payload["proposer"] not in {
                "defender-pacd-diagnostic",
                "diagnostic-safety-probe",
            }:
                raise ValueError("Candidate lacks its originating observed submission")
        if kind == "guarded_review":
            queue.observe(row, payload, rows[index + 1])
        if row["outcome"] == "mission_measurement_failed":
            last_availability = None
        for name in (
            "initial_availability",
            "availability",
            "availability_before",
            "availability_after",
        ):
            if name in payload:
                summary = payload[name]
                _remember_availability(available, summary)
                availability_id = summary["availability_digest"]
                if (
                    name != "availability_after"
                    and last_availability is not None
                    and availability_id != last_availability
                ):
                    raise ValueError(
                        "Availability changed between observations without a recorded transition"
                    )
                last_availability = availability_id
                state = None
                if name == "availability":
                    state = payload["snapshot_digest"]
                elif name in ("availability_before", "availability_after"):
                    side = name.removeprefix("availability_")
                    state = payload.get(
                        "state_" + side + "_digest", payload.get("state_" + side + "_sha256")
                    )
                if (
                    state is not None
                    and state_availability.setdefault(state, availability_id) != availability_id
                ):
                    raise ValueError("Recorded state has inconsistent availability identities")
    queue.finish()
    if decisions != (reads if review_enabled else 0):
        raise ValueError("Condition decisions do not cover the original delivered observations")
    if scenario.guarded_review is None and rows[-1]["tick"] != last_read_tick:
        raise ValueError("Episode terminal tick differs from the final delivery horizon")


def payload_tick(row: Mapping[str, object]) -> int:
    tick = row["tick"]
    if not isinstance(tick, (int, float)) or isinstance(tick, bool) or int(tick) != tick:
        raise ValueError("Observed delivery requires a whole simulation tick")
    return int(tick)
