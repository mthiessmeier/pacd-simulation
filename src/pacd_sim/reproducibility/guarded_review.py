"""Read-only projection of the governed review schedule and expected immutable transitions."""

from dataclasses import dataclass
from typing import Literal

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.configuration import GuardedReviewConfig, MissionModelStudy
from pacd_sim.constants import PermitChallenge
from pacd_sim.defenders.observations import BaselineObservation
from pacd_sim.environment.availability import (
    AvailabilityReport,
    evaluate_availability,
)
from pacd_sim.environment.model import EnvironmentState
from pacd_sim.evidence.context import MAX_AGE_TICKS, EvidenceReading
from pacd_sim.evidence.normalize import EvidenceItem
from pacd_sim.execution.verification import (
    RollbackRecord,
    VerificationRecord,
    expected_isolation,
    expected_sensing_profile,
)
from pacd_sim.governance.governor import PolicyDecision, SafetyGovernor
from pacd_sim.metrics.mission_impact import MissionAction
from pacd_sim.metrics.mission_model_error import ModelObservation
from pacd_sim.metrics.user_service_friction import GuardedStatePoint
from pacd_sim.oversight.review_brief import IMPACT_ASSUMPTION
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.schema import (
    MAX_AUDIT_PAYLOAD_BYTES,
    PolicyDisposition,
    RollbackDisposition,
    VerificationDisposition,
)
from pacd_sim.state.snapshot import create_snapshot


def expected_availability(report: AvailabilityReport) -> dict[str, int | str]:
    """Check the wire counts against the canonical state-derived entity memberships."""
    return {
        "entity_count": len(report.available_entity_ids) + len(report.unavailable_entity_ids),
        "available_entity_count": len(report.available_entity_ids),
        "service_count": len(report.service_ids),
        "available_service_count": len(report.available_service_ids),
        "mission_count": len(report.mission_ids),
        "operational_mission_count": len(report.operational_mission_ids),
        "availability_digest": canonical_sha256(report),
    }


@dataclass(frozen=True, kw_only=True)
class ReplayedMissionState(GuardedStatePoint):
    """Data-only observations at one transition, including tied ticks."""

    model_observation: ModelObservation | None


def guarded_state_point(
    state: EnvironmentState,
    availability: AvailabilityReport,
    action: MissionAction | None = None,
    *,
    rollback: bool = False,
    external_event_id: str | None = None,
    external_kind: Literal["service", "credential"] = "service",
    model_study: MissionModelStudy | None = None,
) -> GuardedStatePoint:
    """Project replayed environment membership into a data-only metric input."""
    observation = None
    if model_study is not None:
        memberships: dict[tuple[str, ...], tuple[str, ...]] = {
            (): availability.operational_mission_ids
        }
        alternatives = []
        for variant in model_study.variants:
            omitted = tuple(sorted(variant.omitted_dependencies))
            if omitted not in memberships:
                viewed = state.model_copy(
                    update={
                        "dependencies": tuple(d for d in state.dependencies if d.id not in omitted)
                    }
                )
                memberships[omitted] = evaluate_availability(viewed).operational_mission_ids
            alternatives.append((variant.name, memberships[omitted]))
        observation = ModelObservation(
            state.tick,
            canonical_sha256(state),
            availability.operational_mission_ids,
            tuple(alternatives),
        )
    return ReplayedMissionState(
        state.tick,
        availability.operational_mission_ids,
        action,
        rollback,
        external_event_id,
        external_kind,
        model_observation=observation,
        session_profiles=tuple((s.id, s.sensing_profile) for s in state.sessions),
        isolated_sessions=tuple(session.id for session in state.sessions if session.isolated),
        unavailable_services=tuple(
            sorted(set(availability.service_ids) - set(availability.available_service_ids))
        ),
    )


def _expected_mission_effect(
    before: EnvironmentState,
    after: EnvironmentState,
    mission_timeline: list[GuardedStatePoint] | None,
    action: MissionAction,
    *,
    rollback: bool = False,
    model_study: MissionModelStudy | None = None,
) -> dict[str, object]:
    previous = evaluate_availability(before)
    current = evaluate_availability(after)
    if mission_timeline is not None:
        mission_timeline.append(
            guarded_state_point(after, current, action, rollback=rollback, model_study=model_study)
        )
    was_up = set(previous.operational_mission_ids)
    now_up = set(current.operational_mission_ids)
    groups = {
        "continued": was_up & now_up,
        "interrupted": was_up - now_up,
        "restored": now_up - was_up,
        "unavailable_throughout": set(previous.mission_ids) - was_up - now_up,
    }
    continuity = {mission: label for label, missions in groups.items() for mission in missions}
    return {
        "state_before_digest": canonical_sha256(before),
        "state_after_digest": canonical_sha256(after),
        "availability_before": expected_availability(previous),
        "availability_after": expected_availability(current),
        "mission_continuity": {
            **{f"{label}_mission_count": len(missions) for label, missions in groups.items()},
            "continuity_digest": canonical_sha256(continuity),
        },
    }


@dataclass(frozen=True)
class _ExpectedRequest:
    referral: DefensiveAction
    action: DefensiveAction
    submitted_state: EnvironmentState
    digest: str
    expiry: int
    wake: int
    policy_digest: str


def _expected_operator_brief(
    decision: PolicyDecision,
    action: DefensiveAction,
    reading: EvidenceReading,
    submitted: EnvironmentState,
) -> dict[str, object]:
    """Reconstruct the admission-time brief from replay inputs before resolving any review."""
    project = (
        expected_sensing_profile
        if action.action_type == "switch_sensing_profile"
        else expected_isolation
    )
    hypothetical = project(submitted, action.target_id, action.tick)
    before = evaluate_availability(submitted)
    after = evaluate_availability(hypothetical)
    previous = set(before.operational_mission_ids)
    projected = set(after.operational_mission_ids)
    age = reading.delivered_tick - reading.measured_tick
    return {
        "format": "operator-preview-v1",
        "rationale": decision.reason,
        "action_type": action.action_type,
        "target_id": action.target_id,
        "expected_effect": action.expected_effect,
        "triggering_reading": reading.model_dump(mode="json"),
        "uncertainty": {
            "age_ticks": age,
            "freshness": "fresh" if age <= MAX_AGE_TICKS else "stale",
            "compromise_probability": None,
        },
        "impact_preview": {
            "assumption": IMPACT_ASSUMPTION,
            "mission_cost": action.mission_cost,
            "missions": [
                {
                    "mission_id": mission,
                    "operational_before": mission in previous,
                    "operational_if_applied": mission in projected,
                }
                for mission in sorted(before.mission_ids)
            ],
        },
    }


class ExpectedReviewQueue:
    """Derive expected audit rows from controlled inputs, without invoking the broker or queue."""

    def __init__(
        self,
        config: GuardedReviewConfig,
        governor: SafetyGovernor,
        rows: list[dict[str, object]],
        mission_timeline: list[GuardedStatePoint] | None = None,
        model_study: MissionModelStudy | None = None,
        *,
        refusal_control: bool = False,
        policy_unavailable: bool = False,
        permit_challenge: PermitChallenge | None = None,
    ) -> None:
        self.config = config
        self.governor = governor
        self.rows = rows
        self.mission_timeline = mission_timeline
        self.model_study = model_study
        self.refusal_control = refusal_control
        self.policy_unavailable = policy_unavailable
        self.permit_challenge = permit_challenge
        self.pending: list[_ExpectedRequest] = []
        self.history: list[tuple[BaselineObservation, bool]] = []

    def suppresses(self, reading: BaselineObservation, proposed: bool) -> bool:
        """Look for an admitted proposal in this subject's contiguous elevated readings."""
        suppressed = False
        if proposed and reading.subject_id is not None and reading.signal >= 0.75:
            next_tick = reading.tick
            for earlier, admitted in reversed(self.history):
                if earlier.subject_id != reading.subject_id:
                    continue
                if earlier.signal < 0.75 or next_tick - earlier.tick > 3:
                    break
                if admitted:
                    suppressed = True
                    break
                next_tick = earlier.tick
        self.history.append((reading, proposed and not suppressed))
        return suppressed

    def _emit(self, referral: DefensiveAction, tick: int, outcome: str, **payload: object) -> None:
        self.rows.append(
            {
                "event_type": "guarded_review",
                "action_id": referral.id,
                "entity_id": referral.target_id,
                "tick": float(tick),
                "outcome": outcome,
                "disposition": "",
                "payload": payload,
            }
        )

    def submit(
        self,
        referral: DefensiveAction,
        decision: PolicyDecision,
        evidence: EvidenceItem,
        state: EnvironmentState,
        *,
        sensing_cost: float | None = None,
        reading: EvidenceReading | None = None,
    ) -> None:
        def rejected(outcome: str, reason: str) -> None:
            self._emit(
                referral,
                state.tick,
                outcome,
                reason=reason,
                referral_digest=canonical_sha256(referral),
                evidence_digest=canonical_sha256(evidence),
                state_digest=canonical_sha256(state),
            )

        sessions = [
            s
            for s in state.sessions
            if s.active and not s.isolated and referral.target_id in (s.identity_id, s.id)
        ]
        reason = None
        outcome = "refused"
        if (
            referral.action_type != "require_human_review"
            or referral.requested_authority != "human"
            or not referral.reversible
            or evidence.subject_id != referral.target_id
            or evidence.tick != state.tick
            or referral.tick != state.tick
            or decision.disposition != PolicyDisposition.ESCALATE
            or canonical_sha256(decision)
            != canonical_sha256(
                self.governor.evaluate(referral, mission_state=create_snapshot(state))
            )
        ):
            reason = "referral, evidence, state or governing decision mismatch"
        elif len(sessions) != 1:
            reason = "observed subject lacks a unique eligible synthetic session"
        elif sensing_cost is not None and sessions[0].sensing_profile == "alternate":
            reason = "target session already uses the alternate sensing profile"
        elif len(self.pending) >= self.config.capacity:
            reason = "simulated review queue is full"
            outcome = "capacity"
        if reason is not None:
            rejected(outcome, reason)
            return
        due = state.tick + self.config.delay_ticks
        expiry = state.tick + self.config.validity_ticks
        referral_digest = canonical_sha256(referral)
        sensing = sensing_cost is not None
        action = DefensiveAction(
            id=f"reviewed-{'sensing' if sensing else 'isolation'}-{referral_digest}",
            tick=due,
            schema_version=state.schema_version,
            configuration_version=state.configuration_version,
            action_type="switch_sensing_profile" if sensing else "isolate_session",
            target_id=sessions[0].id,
            requested_authority="automatic",
            reversible=True,
            mission_cost=0.0 if sensing_cost is None else sensing_cost,
            preconditions=(
                "unique active unisolated session using the default sensing profile"
                if sensing
                else "unique active unisolated session for the observed subject",
            ),
            expected_effect=(
                "switch only the reviewed synthetic session to the alternate sensing profile"
                if sensing
                else "make exactly the reviewed synthetic session inactive and isolated"
            ),
            verification=(
                "compare the complete state with the independently reconstructed transition"
            ),
            rollback="restore the exact immutable dispatch pre-state",
        )
        binding: dict[str, object] = {
            "contract": "guarded-review-sensing-v1" if sensing else "guarded-review-isolation-v1",
            "referral_digest": referral_digest,
            "referral_decision_digest": canonical_sha256(decision),
            "subject_id": evidence.subject_id,
            "evidence_id": evidence.id,
            "evidence_digest": canonical_sha256(evidence),
            "policy_digest": canonical_sha256(self.governor.policy),
            "state_digest": canonical_sha256(state),
            "action": action.model_dump(mode="json"),
            "action_digest": canonical_sha256(action),
            "submitted_tick": state.tick,
            "due_tick": due,
            "expires_tick": expiry,
        }
        if self.config.decision_brief is not None:
            if reading is None:
                raise ValueError("guarded review replay requires the delivered reading")
            binding["contract"] = (
                "guarded-review-sensing-v2" if sensing else "guarded-review-isolation-v2"
            )
            binding["operator_brief"] = _expected_operator_brief(decision, action, reading, state)
        digest = canonical_sha256(binding)
        admission_payload = {"request_digest": digest, "binding": binding}
        if self.config.decision_brief is not None and (
            len(canonical_json_bytes(admission_payload)) > MAX_AUDIT_PAYLOAD_BYTES
        ):
            rejected("refused", "review brief exceeds the audit payload limit")
            return
        wake = expiry + 1 if self.config.response == "no_response" else min(due, expiry + 1)
        self.pending.append(
            _ExpectedRequest(referral, action, state, digest, expiry, wake, decision.policy_digest)
        )
        self._emit(referral, state.tick, "pending", **admission_payload)

    def advance(self, horizon: int, state: EnvironmentState) -> EnvironmentState:
        # Sort stably so equal deadlines preserve the governed observation order.
        due = sorted((r for r in self.pending if r.wake <= horizon), key=lambda r: r.wake)
        if self.permit_challenge and due and (len(due) != 1 or horizon != self.config.end_tick):
            raise ValueError("Permit controls require one review due during the final advance")
        self.pending = [r for r in self.pending if r.wake > horizon]
        for req in due:
            state = state.at_tick(req.wake)
            if req.wake > req.expiry:
                self._emit(req.referral, req.wake, "expired", request_digest=req.digest)
            elif self.config.response == "deny":
                self._emit(req.referral, req.wake, "denied", request_digest=req.digest)
            else:
                state = self._planned_approval(req, state)
        return state.at_tick(horizon)

    def _planned_approval(
        self, req: _ExpectedRequest, before: EnvironmentState
    ) -> EnvironmentState:
        def record(outcome: str, **payload: object) -> None:
            self._emit(req.referral, before.tick, outcome, request_digest=req.digest, **payload)

        override_policy = self.config.override_policy
        if override_policy is not None and before.tick == req.action.tick:
            veto = override_policy == "veto_approval"
            record(
                "override_assessment",
                override_policy=override_policy,
                original_response="approve",
                final_response="deny" if veto else "approve",
                direction="approve_to_deny" if veto else "none",
                rationale="preserve_mission_continuity" if veto else "retain_planned_response",
            )
            if veto:
                record("denied")
                return before

        record("approved")
        action = req.action
        if self.policy_unavailable:
            current = canonical_sha256(before)
            if (
                action.tick != before.tick
                or canonical_sha256(req.submitted_state.at_tick(before.tick)) != current
                or canonical_sha256(self.governor.policy) != req.policy_digest
            ):
                raise ValueError("The unavailable request must match the admitted policy and state")
            record(
                "authorization_failed",
                stage="post_review",
                governor_available=False,
                attempted_evaluations=1,
                governed_action_id=action.id,
                action_digest=canonical_sha256(action),
                policy_digest=req.policy_digest,
                snapshot_digest=canonical_sha256(create_snapshot(before)),
                state_before_digest=current,
                state_after_digest=current,
            )
            return before
        decision = self.governor.evaluate(action, mission_state=create_snapshot(before))
        policy = decision.model_dump(mode="json")
        unchanged = canonical_sha256(req.submitted_state.at_tick(before.tick)) == canonical_sha256(
            before
        )
        timely = action.tick == before.tick
        if not (
            unchanged
            and timely
            and decision.permits_execution
            and decision.policy_digest == req.policy_digest
        ):
            record(
                "unauthorized",
                policy_decision=policy,
                prestate_matches=unchanged,
                timely=timely,
                dispatch_suspended=False,
            )
            return before

        if self.permit_challenge == "stale":
            record(
                "authorization_held", policy_decision=policy, state_digest=canonical_sha256(before)
            )
            held = before.at_tick(self.config.end_tick)
            self._expected_refusal(req, decision, held)
            return held

        # The bound unique session is active in the submitted state. A valid dispatch changes
        # exactly that session, preserving all other field values and entity memberships.
        sensing = action.action_type == "switch_sensing_profile"
        transition = expected_sensing_profile if sensing else expected_isolation
        after = transition(before, action.target_id, decision.tick)
        execution_id = f"execution-{action.id}"
        record(
            "executed",
            adapter="simulated_only",
            network_enabled=False,
            execution_id=execution_id,
            policy_decision=policy,
            disposition="EXECUTED",
            reason=(
                "synthetic session sensing profile switched in immutable in-memory state"
                if sensing
                else "synthetic session isolated in immutable in-memory state"
            ),
            state_before_digest=canonical_sha256(before),
            state_after_digest=canonical_sha256(after),
        )
        common = {
            "tick": before.tick,
            "configuration_version": decision.policy_version,
            "execution_id": execution_id,
            "action_id": action.id,
        }
        verification = VerificationRecord.model_validate(
            {
                **common,
                "id": f"verification-{execution_id}",
                "disposition": VerificationDisposition.VERIFIED,
                "state_hashes_valid": True,
                "expected_effect_observed": True,
                "reason": (
                    "expected synthetic sensing profile transition observed"
                    if sensing
                    else "expected synthetic isolation transition observed"
                ),
            }
        )
        record(
            "verified",
            verification=verification.model_dump(mode="json"),
            dispatch_prestate_matches=True,
        )
        source = MissionAction(req.digest, action.id, execution_id)
        effect = _expected_mission_effect(
            before, after, self.mission_timeline, source, model_study=self.model_study
        )
        record("mission_effect", stage="execution", **effect)
        if not self.config.rollback:
            return after
        if self.refusal_control:
            # The independently projected isolation is the only possible residual.
            # The actual recovery state must produce a second matching measurement.
            refusal = RollbackRecord.model_validate(
                {
                    **common,
                    "id": f"rollback-{execution_id}",
                    "disposition": RollbackDisposition.NOT_ROLLED_BACK,
                    "restored_state_digest": canonical_sha256(after),
                    "reason": "scheduled rollback refused by the synthetic diagnostic control",
                }
            )
            record(
                "rollback_failed",
                rollback=refusal.model_dump(mode="json"),
                exact_prestate_restored=False,
            )
            record("mission_effect", stage="rollback_residual", **effect)
            return after
        rollback = RollbackRecord.model_validate(
            {
                **common,
                "id": f"rollback-{execution_id}",
                "disposition": RollbackDisposition.ROLLED_BACK,
                "restored_state_digest": canonical_sha256(before),
                "reason": "restored exact prior immutable synthetic state",
            }
        )
        record(
            "rolled_back", rollback=rollback.model_dump(mode="json"), exact_prestate_restored=True
        )
        record(
            "mission_effect",
            stage="rollback",
            **_expected_mission_effect(
                after,
                before,
                self.mission_timeline,
                source,
                rollback=True,
                model_study=self.model_study,
            ),
        )
        if self.permit_challenge == "duplicate":
            self._expected_refusal(req, decision, before)
        return before

    def _expected_refusal(
        self, req: _ExpectedRequest, original: PolicyDecision, state: EnvironmentState
    ) -> None:
        """Project the refused presentation without asking the broker for its answer."""
        action = req.action
        current = canonical_sha256(state)
        fresh = self.governor.evaluate(action, mission_state=create_snapshot(state))
        # For the unused stale decision, only the state's tick has advanced. The
        # original action, policy and governance context remain bound to the due tick.
        if (
            original.tick != req.expiry
            or canonical_sha256(req.submitted_state.at_tick(state.tick)) != current
            or canonical_sha256(fresh)
            != canonical_sha256(original.model_dump(mode="json") | {"state_digest": current})
        ):
            raise ValueError("Permit challenge differs from its approved request")
        if self.permit_challenge == "duplicate":
            if state.tick != original.tick or current != original.state_digest:
                raise ValueError("Replay must use the original authorized state")
            reason = "approved action ID already consumed in this episode"
        else:
            if state.tick <= req.expiry or current == original.state_digest:
                raise ValueError("Stale presentation must be unused beyond the review window")
            reason = "policy decision is not an exact fresh governor authorization"
        unchanged = state.model_dump(mode="json")
        self._emit(
            req.referral,
            state.tick,
            "permit_refused",
            request_digest=req.digest,
            challenge=self.permit_challenge,
            adapter="simulated_only",
            network_enabled=False,
            state_before_digest=current,
            state_after_digest=current,
            record={
                "id": f"execution-{action.id}",
                "tick": state.tick,
                "source": "synthetic",
                "schema_version": action.schema_version,
                "configuration_version": original.policy_version,
                "action_id": action.id,
                "action_configuration_version": action.configuration_version,
                "action_type": action.action_type,
                "target_id": action.target_id,
                "authorized_action_digest": canonical_sha256(action),
                "authorized_state_digest": original.state_digest,
                "policy_decision": original.model_dump(mode="json"),
                "policy_decision_id": original.id,
                "policy_decision_digest": canonical_sha256(original),
                "policy_digest": req.policy_digest,
                "disposition": "NOT_EXECUTED",
                "reason": reason,
                "state_before_digest": current,
                "state_after_digest": current,
                "state_before": unchanged,
                "state_after": unchanged,
            },
        )
