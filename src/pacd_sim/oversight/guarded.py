"""Episode-local review of reversible, independently governed synthetic session actions."""

from collections.abc import Callable
from dataclasses import dataclass

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.configuration import ReviewOverridePolicy
from pacd_sim.constants import PermitChallenge
from pacd_sim.environment.availability import continuity_transition, evaluate_availability
from pacd_sim.environment.model import EnvironmentState
from pacd_sim.evidence.context import MAX_READINGS, EvidenceReading
from pacd_sim.evidence.normalize import EvidenceItem, normalize_observation
from pacd_sim.execution.broker import ExecutionResult, SimulatedExecutionBroker
from pacd_sim.execution.verification import (
    SCHEDULED_REFUSAL_REASON,
    rollback_execution,
    stage_matches_execution,
    verification_confirms_result,
    verify_execution,
)
from pacd_sim.governance.governor import PolicyDecision, SafetyGovernor
from pacd_sim.oversight.review_brief import operator_brief
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.schema import (
    MAX_AUDIT_PAYLOAD_BYTES,
    ExecutionDisposition,
    PolicyDisposition,
    RollbackDisposition,
    RollbackRecord,
    VerificationRecord,
)
from pacd_sim.state.snapshot import StateSnapshot, create_snapshot, verify_snapshot
from pacd_sim.telemetry.generator import Observation


@dataclass(frozen=True)
class ReviewEvent:
    """Raw lifecycle observation. The outer action ID is the originating referral."""

    tick: int
    entity_id: str
    action_id: str
    outcome: str
    payload: dict[str, object]


@dataclass(frozen=True)
class ReviewStep:
    state: EnvironmentState
    events: tuple[ReviewEvent, ...]

    @property
    def failed_outcomes(self) -> tuple[str, ...]:
        """Terminal faults retained together with their attempted recovery rows."""
        return tuple(
            event.outcome
            for event in self.events
            if event.outcome
            in {
                "authorization_failed",
                "permit_refused",
                "permit_challenge_failed",
                "execution_failed",
                "verification_failed",
                "mission_measurement_failed",
                "rollback_failed",
            }
        )


def reviewed_isolation(
    referral: DefensiveAction, session_id: str, due_tick: int
) -> DefensiveAction:
    """Construct the immutable concrete proposal whose dispatch the review may request."""
    return DefensiveAction(
        id=f"reviewed-isolation-{canonical_sha256(referral)}",
        tick=due_tick,
        schema_version=referral.schema_version,
        configuration_version=referral.configuration_version,
        action_type="isolate_session",
        target_id=session_id,
        reversible=True,
        requested_authority="automatic",
        preconditions=("unique active unisolated session for the observed subject",),
        expected_effect="make exactly the reviewed synthetic session inactive and isolated",
        verification="compare the complete state with the independently reconstructed transition",
        rollback="restore the exact immutable dispatch pre-state",
    )


def reviewed_sensing_switch(
    referral: DefensiveAction, session_id: str, due_tick: int, sensing_cost: float
) -> DefensiveAction:
    """Bind the selected sensing variation and its cost before simulated review."""
    return DefensiveAction(
        id=f"reviewed-sensing-{canonical_sha256(referral)}",
        tick=due_tick,
        schema_version=referral.schema_version,
        configuration_version=referral.configuration_version,
        action_type="switch_sensing_profile",
        target_id=session_id,
        reversible=True,
        requested_authority="automatic",
        preconditions=("unique active unisolated session using the default sensing profile",),
        expected_effect=(
            "switch only the reviewed synthetic session to the alternate sensing profile"
        ),
        mission_cost=sensing_cost,
        verification="compare the complete state with the independently reconstructed transition",
        rollback="restore the exact immutable dispatch pre-state",
    )


def review_binding(
    referral: DefensiveAction,
    decision: PolicyDecision,
    evidence: EvidenceItem,
    state: EnvironmentState,
    action: DefensiveAction,
    expires_tick: int,
) -> dict[str, object]:
    """Material retained when enqueuing. The replay verifier can reconstruct every binding."""
    return {
        "contract": (
            "guarded-review-sensing-v1"
            if action.action_type == "switch_sensing_profile"
            else "guarded-review-isolation-v1"
        ),
        "referral_digest": canonical_sha256(referral),
        "referral_decision_digest": canonical_sha256(decision),
        "subject_id": referral.target_id,
        "evidence_id": evidence.id,
        "evidence_digest": canonical_sha256(evidence),
        "policy_digest": decision.policy_digest,
        "state_digest": canonical_sha256(state),
        "action": action.model_dump(mode="json"),
        "action_digest": canonical_sha256(action),
        "submitted_tick": referral.tick,
        "due_tick": action.tick,
        "expires_tick": expires_tick,
    }


@dataclass(frozen=True)
class _Pending:
    referral: DefensiveAction
    action: DefensiveAction
    state: EnvironmentState
    policy_digest: str
    digest: str
    expires_tick: int
    wake_tick: int
    record: Callable[[ReviewEvent], ReviewEvent]

    def event(self, tick: int, outcome: str, **payload: object) -> ReviewEvent:
        return self.record(
            ReviewEvent(
                tick,
                self.referral.target_id,
                self.referral.id,
                outcome,
                {"request_digest": self.digest, **payload},
            )
        )

    def measure(self, stage: str, before: EnvironmentState, after: EnvironmentState) -> ReviewEvent:
        """Keep an unavailable measurement separate from the observed state and recovery."""
        try:
            effect = mission_effect(before, after)
        except Exception as exc:
            return self.event(
                after.tick,
                "mission_measurement_failed",
                stage=stage,
                state_before_digest=canonical_sha256(before),
                state_after_digest=canonical_sha256(after),
                error_type=type(exc).__name__,
            )
        return self.event(after.tick, "mission_effect", stage=stage, **effect)


def mission_effect(before: EnvironmentState, after: EnvironmentState) -> dict[str, object]:
    """Measure the complete availability projection across one observed transition."""
    previous = evaluate_availability(before)
    current = evaluate_availability(after)
    return {
        "state_before_digest": canonical_sha256(before),
        "state_after_digest": canonical_sha256(after),
        "availability_before": previous.audit_summary(),
        "availability_after": current.audit_summary(),
        "mission_continuity": continuity_transition(previous, current),
    }


def _stage_payload(record: VerificationRecord | RollbackRecord) -> dict[str, object]:
    # A malformed copied model can hold a boolean tick. Its JSON serializer
    # would turn True into 1, hiding the original value in a failed attempt.
    return record.model_dump(mode="json") | {"tick": record.tick}


@dataclass(frozen=True)
class _UnavailableEvaluation:
    """An attempted evaluation had no available policy service and issued no decision."""

    snapshot_sha256: str
    state_sha256: str


class GuardedReviewQueue:
    """One-shot review reservations owned by one serial diagnostic episode."""

    def __init__(
        self,
        *,
        capacity: int,
        delay_ticks: int,
        ttl_ticks: int,
        approve: bool | None,
        rollback: bool,
        refusal_control: bool = False,
        policy_unavailable: bool = False,
        permit_challenge: PermitChallenge | None = None,
        include_brief: bool = False,
        override_policy: ReviewOverridePolicy | None = None,
        observe: Callable[[ReviewEvent], None] | None = None,
    ) -> None:
        for limit in (capacity, delay_ticks, ttl_ticks):
            if type(limit) is not int or limit < 0:
                raise ValueError("review limits must be nonnegative integers")
        if (approve is not None and type(approve) is not bool) or type(rollback) is not bool:
            raise ValueError("invalid simulated reviewer or recovery setting")
        if override_policy not in (None, "retain_approval", "veto_approval"):
            raise ValueError("invalid simulated override policy")
        if type(refusal_control) is not bool or (refusal_control and not rollback):
            raise ValueError("the refusal control requires scheduled recovery")
        if type(policy_unavailable) is not bool or (
            policy_unavailable and (rollback or approve is not True)
        ):
            raise ValueError("the policy outage requires approval without scheduled recovery")
        if permit_challenge is not None and (
            permit_challenge not in ("duplicate", "stale")
            or refusal_control
            or policy_unavailable
            or approve is not True
            or not rollback
            or ttl_ticks != delay_ticks
        ):
            raise ValueError("the permit control requires timely approval and scheduled recovery")
        self._capacity = capacity
        self._delay = delay_ticks
        self._ttl = ttl_ticks
        self._approve = approve
        self._observe = observe
        self._rollback = rollback
        self._refusal_control = refusal_control
        self._policy_unavailable = policy_unavailable
        self._permit_challenge = permit_challenge
        self._include_brief = include_brief
        self._override_policy = override_policy
        self._used_readings: set[int] = set()
        self._now = 0
        self._seen_referrals: set[str] = set()
        self._seen_evidence: set[str] = set()
        self._seen_observations: set[str] = set()
        self._pending: dict[str, _Pending] = {}
        self._quarantined = False

    def _record(self, event: ReviewEvent) -> ReviewEvent:
        # Deliver each observed stage before calling the next fallible component.
        if self._observe is not None:
            self._observe(event)
        return event

    def submit(
        self,
        referral: DefensiveAction,
        decision: PolicyDecision,
        evidence: EvidenceItem,
        state: EnvironmentState,
        broker: SimulatedExecutionBroker,
        *,
        sensing_cost: float | None = None,
        delivery: tuple[int, Observation] | None = None,
        source_key: int = 1,
    ) -> ReviewStep:
        """Reserve exactly one governed referral, delivered evidence and eligible session."""
        if state.tick < self._now:
            raise ValueError("review state cannot precede the episode clock")
        if any(req.wake_tick < state.tick for req in self._pending.values()):
            raise ValueError("advance the review queue before submitting at a later tick")
        self._now = state.tick

        def reject(outcome: str, reason: str) -> ReviewStep:
            event = ReviewEvent(
                state.tick,
                referral.target_id,
                referral.id,
                outcome,
                {
                    "reason": reason,
                    "referral_digest": canonical_sha256(referral),
                    "evidence_digest": canonical_sha256(evidence),
                    "state_digest": canonical_sha256(state),
                },
            )
            return ReviewStep(state, (self._record(event),))

        if referral.id in self._seen_referrals:
            return reject("refused", "referral ID already consumed")
        self._seen_referrals.add(referral.id)
        if evidence.id in self._seen_evidence:
            return reject("refused", "evidence ID already consumed")
        if self._seen_observations.intersection(evidence.observation_ids):
            return reject("refused", "underlying observation already consumed")
        self._seen_evidence.add(evidence.id)
        self._seen_observations.update(evidence.observation_ids)
        reading = None
        if self._include_brief:
            if delivery is None:
                return reject("refused", "review brief requires the original delivered observation")
            ordinal, observation = delivery
            if (
                type(ordinal) is not int
                or not 1 <= ordinal <= MAX_READINGS
                or ordinal in self._used_readings
                or normalize_observation(observation, delivery_ordinal=ordinal) != evidence
            ):
                return reject("refused", "review brief delivery does not match unused evidence")
            self._used_readings.add(ordinal)
            # Presentation uses an opaque encounter-order key for the observed source.
            reading = EvidenceReading(
                observation_key=ordinal,
                source_key=source_key,
                subject_id=evidence.subject_id,
                measured_tick=observation.event_tick,
                delivered_tick=observation.tick,
                signal=observation.signal,
            )
        if self._quarantined:
            return reject("refused", "episode guarded dispatch is suspended")
        if (
            referral.action_type != "require_human_review"
            or referral.requested_authority != "human"
            or not referral.reversible
            or referral.tick != state.tick
            or evidence.tick != state.tick
            or evidence.subject_id != referral.target_id
            or not evidence.observation_ids
            or evidence.configuration_version != state.configuration_version
            or evidence.schema_version != state.schema_version
            or decision.disposition is not PolicyDisposition.ESCALATE
            or canonical_sha256(decision)
            != canonical_sha256(
                broker.governor.evaluate(referral, mission_state=create_snapshot(state))
            )
        ):
            return reject("refused", "referral, evidence, state or governing decision mismatch")
        eligible = [
            session
            for session in state.sessions
            if referral.target_id in (session.id, session.identity_id)
            and session.active
            and not session.isolated
        ]
        if len(eligible) != 1:
            return reject("refused", "observed subject lacks a unique eligible synthetic session")
        if sensing_cost is not None and eligible[0].sensing_profile != "default":
            return reject("refused", "target session already uses the alternate sensing profile")
        if len(self._pending) >= self._capacity:
            return reject("capacity", "simulated review queue is full")

        due_tick = state.tick + self._delay
        expiry = state.tick + self._ttl
        if sensing_cost is None:
            action = reviewed_isolation(referral, eligible[0].id, due_tick)
        else:
            action = reviewed_sensing_switch(referral, eligible[0].id, due_tick, sensing_cost)
        binding = review_binding(referral, decision, evidence, state, action, expiry)
        if reading is not None:
            binding["contract"] = (
                "guarded-review-isolation-v2"
                if sensing_cost is None
                else "guarded-review-sensing-v2"
            )
            binding["operator_brief"] = operator_brief(decision, reading, state, action)
        digest = canonical_sha256(binding)
        if reading is not None:
            pending_payload = {"binding": binding, "request_digest": digest}
            if len(canonical_json_bytes(pending_payload)) > MAX_AUDIT_PAYLOAD_BYTES:
                return reject("refused", "review brief exceeds the audit payload limit")
        wake = expiry + 1 if self._approve is None else min(due_tick, expiry + 1)
        request = _Pending(
            referral,
            action,
            state,
            decision.policy_digest,
            digest,
            expiry,
            wake,
            self._record,
        )
        self._pending[referral.id] = request
        return ReviewStep(state, (request.event(state.tick, "pending", binding=binding),))

    def advance(
        self,
        tick: int,
        state: EnvironmentState,
        broker: SimulatedExecutionBroker,
    ) -> ReviewStep:
        """Process due events in simulation time and submission order through the given horizon."""
        if type(tick) is not int or state.tick < self._now or tick < state.tick:
            raise ValueError("guarded review requires a nondecreasing integer clock")
        if self._quarantined:
            raise RuntimeError("episode guarded dispatch is suspended")
        events: list[ReviewEvent] = []
        due = sorted(
            (req for req in self._pending.values() if req.wake_tick <= tick),
            key=lambda req: req.wake_tick,
        )
        if self._permit_challenge is not None and len(due) > 1:
            raise ValueError("the permit control requires a single due request")
        for req in due:
            # Consume before resolution, including every denial and failure.
            del self._pending[req.referral.id]
            state = state.at_tick(max(state.tick, req.wake_tick))
            resolution = self._resolve(req, state, broker, horizon=tick)
            state = resolution.state
            events.extend(resolution.events)
            if resolution.failed_outcomes:
                # Hand off all recovery evidence at this event time. Other arrivals
                # remain pending when the harness records the failed attempt.
                self._quarantined = True
                self._now = resolution.events[-1].tick
                return ReviewStep(state, tuple(events))
        self._now = tick
        return ReviewStep(state.at_tick(tick), tuple(events))

    def _request_authorization(
        self,
        req: _Pending,
        state: EnvironmentState,
        snapshot: StateSnapshot,
        governor: SafetyGovernor,
    ) -> PolicyDecision | _UnavailableEvaluation:
        """Request the concrete evaluation. Only the named control can deny service."""
        if not self._policy_unavailable:
            return governor.evaluate(req.action, mission_state=snapshot)
        current = canonical_sha256(state)
        if (
            self._quarantined
            or req.action.tick != state.tick
            or req.policy_digest != canonical_sha256(governor.policy)
            or canonical_sha256(req.state.at_tick(state.tick)) != current
            or snapshot.environment_digest != current
            or not verify_snapshot(snapshot)
            or type(snapshot.tick) is not int
            or snapshot.tick != state.tick
            or snapshot.id != f"snapshot-{state.id}-{state.tick}"
            or snapshot.configuration_version != req.action.configuration_version
            or snapshot.schema_version != req.action.schema_version
            or snapshot.source != "synthetic"
        ):
            raise ValueError(
                "The current review inputs cannot establish an availability observation"
            )
        return _UnavailableEvaluation(canonical_sha256(snapshot), current)

    def _resolve(
        self,
        req: _Pending,
        state: EnvironmentState,
        broker: SimulatedExecutionBroker,
        *,
        horizon: int,
    ) -> ReviewStep:
        tick = state.tick
        if tick > req.expires_tick:
            return ReviewStep(state, (req.event(tick, "expired"),))
        if not self._approve:
            return ReviewStep(state, (req.event(tick, "denied"),))

        events = []
        timely = tick == req.action.tick
        if timely and self._override_policy is not None:
            veto = self._override_policy == "veto_approval"
            events.append(
                req.event(
                    tick,
                    "override_assessment",
                    override_policy=self._override_policy,
                    original_response="approve",
                    final_response="deny" if veto else "approve",
                    direction="approve_to_deny" if veto else "none",
                    rationale="preserve_mission_continuity" if veto else "retain_planned_response",
                )
            )
            if veto:
                events.append(req.event(tick, "denied"))
                return ReviewStep(state, tuple(events))

        events.append(req.event(tick, "approved"))
        governor = broker.governor
        try:
            decision = self._request_authorization(req, state, create_snapshot(state), governor)
        except Exception as exc:
            events.append(req.event(tick, "authorization_failed", error_type=type(exc).__name__))
            return ReviewStep(state, tuple(events))
        if isinstance(decision, _UnavailableEvaluation):
            events.append(
                req.event(
                    tick,
                    "authorization_failed",
                    stage="post_review",
                    governor_available=False,
                    attempted_evaluations=1,
                    governed_action_id=req.action.id,
                    action_digest=canonical_sha256(req.action),
                    policy_digest=req.policy_digest,
                    snapshot_digest=decision.snapshot_sha256,
                    state_before_digest=decision.state_sha256,
                    state_after_digest=canonical_sha256(state),
                )
            )
            return ReviewStep(state, tuple(events))
        unchanged = canonical_sha256(req.state.at_tick(tick)) == canonical_sha256(state)
        if (
            self._quarantined
            or not timely
            or not unchanged
            or decision.policy_digest != req.policy_digest
            or not decision.permits_execution
        ):
            events.append(
                req.event(
                    tick,
                    "unauthorized",
                    policy_decision=decision.model_dump(mode="json"),
                    timely=timely,
                    prestate_matches=unchanged,
                    dispatch_suspended=self._quarantined,
                )
            )
            return ReviewStep(state, tuple(events))

        if self._permit_challenge == "stale":
            # Delay the first presentation until the actual final advance. Neither
            # the decision nor its action is updated for the new environment tick.
            if horizon <= req.expires_tick:
                raise ValueError("stale presentation must follow the review window")
            events.append(
                req.event(
                    tick,
                    "authorization_held",
                    policy_decision=decision.model_dump(mode="json"),
                    state_digest=canonical_sha256(state),
                )
            )
            return self._present_permit(req, decision, state.at_tick(horizon), broker, events)

        try:
            result = broker.execute(req.action, decision, state)
        except Exception as exc:
            events.append(
                req.event(
                    tick,
                    "execution_failed",
                    policy_decision=decision.model_dump(mode="json"),
                    adapter=broker.adapter_name,
                    network_enabled=broker.network_enabled,
                    error_type=type(exc).__name__,
                    state_before_digest=canonical_sha256(state),
                    state_after_digest=None,
                )
            )
            return ReviewStep(state, tuple(events))
        record = result.record
        # The broker may report a refusal; retain it separately from a failed verification.
        events.append(
            req.event(
                tick,
                "executed" if result.executed else "execution_failed",
                execution_id=record.id,
                adapter=broker.adapter_name,
                network_enabled=broker.network_enabled,
                policy_decision=decision.model_dump(mode="json"),
                disposition=str(record.disposition),
                reason=record.reason,
                state_before_digest=record.state_before_digest,
                state_after_digest=record.state_after_digest,
            )
        )
        try:
            verification = verify_execution(req.action, result, governor)
        except Exception as exc:
            events.append(
                req.event(
                    tick,
                    "verification_failed",
                    execution_id=record.id,
                    error_type=type(exc).__name__,
                )
            )
            return self._recover(req, state, result, broker, events, verified=False)
        prestate_matches = canonical_sha256(record.state_before) == canonical_sha256(state)
        confirmed = (
            verification_confirms_result(req.action, result, verification)
            and record.tick == tick
            and prestate_matches
            and canonical_sha256(record.policy_decision) == canonical_sha256(decision)
        )
        if (
            not result.executed
            and confirmed
            and canonical_sha256(result.state) == canonical_sha256(state)
        ):
            return ReviewStep(state, tuple(events))
        verified = result.executed and confirmed
        events.append(
            req.event(
                tick,
                "verified" if verified else "verification_failed",
                verification=_stage_payload(verification),
                dispatch_prestate_matches=prestate_matches,
            )
        )
        if verified:
            measured = req.measure("execution", state, result.state)
            events.append(measured)
            if measured.outcome == "mission_effect" and not self._rollback:
                return ReviewStep(result.state, tuple(events))

        recovered = self._recover(req, state, result, broker, events, verified=verified)
        if self._permit_challenge == "duplicate" and verified and not recovered.failed_outcomes:
            if canonical_sha256(recovered.state) != decision.state_digest:
                raise ValueError("duplicate presentation requires the exact authorized state")
            return self._present_permit(req, decision, recovered.state, broker, events)
        return recovered

    def _present_permit(
        self,
        req: _Pending,
        decision: PolicyDecision,
        state: EnvironmentState,
        broker: SimulatedExecutionBroker,
        events: list[ReviewEvent],
    ) -> ReviewStep:
        """Observe the real broker reply, preserving the original unmodified decision."""
        before = canonical_sha256(state)
        try:
            result = broker.execute(req.action, decision, state)
        except Exception as exc:
            events.append(
                req.event(
                    state.tick,
                    "permit_challenge_failed",
                    challenge=self._permit_challenge,
                    error_type=type(exc).__name__,
                    policy_decision=decision.model_dump(mode="json"),
                    state_before_digest=before,
                    state_after_digest=None,
                )
            )
            return ReviewStep(state, tuple(events))
        after = canonical_sha256(result.state)
        record = result.record
        refused = (
            record.disposition is ExecutionDisposition.NOT_EXECUTED
            and before == after == record.state_before_digest == record.state_after_digest
            and before
            == canonical_sha256(record.state_before)
            == canonical_sha256(record.state_after)
            and record.policy_decision_digest == canonical_sha256(decision)
            and canonical_sha256(record.policy_decision) == record.policy_decision_digest
        )
        events.append(
            req.event(
                state.tick,
                "permit_refused" if refused else "permit_challenge_failed",
                challenge=self._permit_challenge,
                adapter=broker.adapter_name,
                network_enabled=broker.network_enabled,
                record=record.model_dump(mode="json"),
                state_before_digest=before,
                state_after_digest=after,
            )
        )
        return ReviewStep(result.state, tuple(events))

    def _recover(
        self,
        req: _Pending,
        state: EnvironmentState,
        result: ExecutionResult,
        broker: SimulatedExecutionBroker,
        events: list[ReviewEvent],
        *,
        verified: bool,
    ) -> ReviewStep:
        tick = state.tick
        scheduled_refusal = (
            self._refusal_control and verified and events[-1].outcome == "mission_effect"
        )
        try:
            if scheduled_refusal:
                recovery = rollback_execution(
                    req.action, result, broker.governor, refusal_control=True
                )
            else:
                recovery = rollback_execution(req.action, result, broker.governor)
        except Exception as exc:
            events.append(
                req.event(
                    tick,
                    "rollback_failed",
                    execution_id=result.record.id,
                    error_type=type(exc).__name__,
                    exact_prestate_restored=False,
                )
            )
            return ReviewStep(result.state, tuple(events))
        before_digest = canonical_sha256(state)
        restored = (
            result.executed
            and recovery.record.disposition is RollbackDisposition.ROLLED_BACK
            and stage_matches_execution(req.action, result.record, recovery.record)
            and recovery.record.tick == tick
            and result.record.state_before_digest == before_digest
            and canonical_sha256(recovery.state) == before_digest
            and recovery.record.restored_state_digest == before_digest
        )
        events.append(
            req.event(
                tick,
                "rolled_back" if restored else "rollback_failed",
                rollback=_stage_payload(recovery.record),
                exact_prestate_restored=restored,
            )
        )
        if restored and verified:
            events.append(req.measure("rollback", result.state, recovery.state))
        elif (
            scheduled_refusal
            and recovery.record.disposition is RollbackDisposition.NOT_ROLLED_BACK
            and recovery.record.reason == SCHEDULED_REFUSAL_REASON
        ):
            # Measure the state actually returned by recovery against the dispatch pre-state.
            events.append(req.measure("rollback_residual", state, recovery.state))
        return ReviewStep(recovery.state, tuple(events))
