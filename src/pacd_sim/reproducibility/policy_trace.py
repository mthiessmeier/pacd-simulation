"""Observed governor, simulated review and dispatch decisions in verified event order."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from pacd_sim.governance.governor import SafetyPolicy
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import Sha256Digest, Signed64Count, StableId, StrictFrozenModel


class DecisionReference(StrictFrozenModel):
    decision_id: StableId
    action_sha256: Sha256Digest
    policy_version: StableId
    policy_sha256: Sha256Digest
    disposition: Literal["APPROVE", "ESCALATE", "PROHIBIT"]
    state_sha256: Sha256Digest | None


class DispatchChecks(StrictFrozenModel):
    timely: bool
    prestate_matches: bool
    dispatch_suspended: bool


type PolicyStage = Literal[
    "initial_governor", "simulated_review", "direct_dispatch", "reviewed_dispatch"
]


class PolicyFact(StrictFrozenModel):
    sequence: Signed64Count
    tick: Signed64Count
    candidate_sequence: Signed64Count
    candidate_id: StableId
    governed_action_id: StableId
    stage: PolicyStage
    outcome: StableId
    request_sha256: Sha256Digest | None
    decision: DecisionReference | None
    refusal_checks: DispatchChecks | None


class PolicyTrace(StrictFrozenModel):
    format: Literal["pacd-verified-policy-trace-v1"] = "pacd-verified-policy-trace-v1"
    evidence_label: Literal["NON_REPORTABLE_DIAGNOSTIC"] = "NON_REPORTABLE_DIAGNOSTIC"
    run_id: StableId
    configuration_sha256: Sha256Digest
    policy_definition_sha256: Sha256Digest
    effective_policy: SafetyPolicy
    effective_policy_sha256: Sha256Digest
    horizon_tick: Signed64Count
    initial_dispositions: dict[str, int]
    reviewed_referral_count: Signed64Count
    review_dispositions: dict[str, int]
    pending_requests_at_horizon: tuple[Sha256Digest, ...]
    facts: tuple[PolicyFact, ...]


class PolicyObservations(StrictFrozenModel):
    """Raw-derived candidate, decision and referral joins shared by both readers."""

    horizon_tick: Signed64Count
    initial_dispositions: dict[str, int]
    reviewed_referral_count: Signed64Count
    review_dispositions: dict[str, int]
    pending_requests_at_horizon: tuple[Sha256Digest, ...]
    facts: tuple[PolicyFact, ...]


@dataclass(frozen=True)
class AdmittedReview:
    candidate: int
    key: tuple[str, str]
    action_id: str
    action_digest: str
    target_id: str
    action_type: str
    due_tick: int
    policy_digest: str


def policy_observations(rows: Sequence[Mapping[str, object]]) -> PolicyObservations:
    if not rows or rows[-1]["event_type"] != "manifest":
        raise ValueError("A complete policy account requires one final terminal event")
    candidates: dict[tuple[str, str], int] = {}
    candidate_digests: dict[int, str] = {}
    candidate_types: dict[int, tuple[str, str]] = {}
    decision_digests: dict[int, str] = {}
    admission_by_candidate: set[int] = set()
    admissions: dict[str, AdmittedReview] = {}
    evaluations: dict[int, DecisionReference] = {}
    pending: dict[str, None] = {}
    resolutions: dict[str, str] = {}
    dispatched: set[tuple[int, str | None]] = set()
    initial: Counter[str] = Counter()
    reviews: Counter[str] = Counter()
    facts = []
    horizon = 0
    previous_tick = 0
    for position, row in enumerate(rows, 1):
        kind = row["event_type"]
        tick = int(cast(float, row["tick"]))
        sequence = cast(int, row["sequence"])
        if sequence != position or row["tick"] != tick or tick < previous_tick:
            raise ValueError(
                "Policy account requires ordered event identities and simulation ticks"
            )
        previous_tick = tick
        if kind == "manifest":
            if position != len(rows):
                raise ValueError("Policy account contains an early or duplicate terminal event")
            if (
                row["outcome"] != "artifact_generation_started"
                or json.loads(str(row["payload_json"])).get("event_chain_status") != "COMPLETED"
            ):
                raise ValueError("Policy account has no completed raw event chain")
            horizon = tick
        key = (str(row["action_id"]), str(row["entity_id"]))
        if kind == "candidate_action":
            candidates[key] = sequence
            proposal = json.loads(str(row["payload_json"]))
            candidate_digests[sequence] = proposal["action_digest"]
            candidate_types[sequence] = proposal["action_type"], proposal["configuration_version"]
        if kind not in {"safety_decision", "simulated_execution", "guarded_review"}:
            continue
        outcome = str(row["outcome"])
        if kind == "guarded_review" and outcome not in {
            "pending",
            "capacity",
            "refused",
            "approved",
            "denied",
            "expired",
            "unauthorized",
            "executed",
        }:
            continue
        payload = json.loads(str(row["payload_json"]))
        if key not in candidates:
            raise ValueError("Policy fact has no preceding candidate")
        candidate = candidates[key]
        action_id = key[0]
        request = payload.get("request_digest")
        decision = None
        refusal = None
        stage: PolicyStage
        if kind == "safety_decision":
            stage = "initial_governor"
            outcome = str(row["disposition"])
            decision = DecisionReference.model_validate(
                {
                    "decision_id": payload["policy_decision_id"],
                    "action_sha256": payload["action_digest"],
                    "policy_version": payload["policy_version"],
                    "policy_sha256": payload["policy_digest"],
                    "disposition": outcome,
                    "state_sha256": payload["state_digest"],
                }
            )
            if candidate in evaluations:
                raise ValueError("Duplicate initial disposition for one candidate occurrence")
            if (
                decision.action_sha256 != candidate_digests[candidate]
                or payload["action_type"] != candidate_types[candidate][0]
                or payload["target_id"] != key[1]
            ):
                raise ValueError("Initial decision contradicts its candidate")
            evaluations[candidate] = decision
            initial_record = dict(payload)
            initial_record.update(
                id=initial_record.pop("policy_decision_id"),
                action_id=key[0],
                disposition=outcome,
                tick=tick,
                source="synthetic",
                schema_version=row["schema_version"],
            )
            decision_digests[candidate] = canonical_sha256(initial_record)
            initial[outcome] += 1
        elif kind == "simulated_execution":
            stage = "direct_dispatch"
            if candidate not in evaluations or evaluations[candidate].disposition != "APPROVE":
                raise ValueError("Direct dispatch has no preceding approval")
            decision = evaluations[candidate]
            if (
                payload.get("authorized_action_digest") != decision.action_sha256
                or decision.state_sha256 is None
                or payload.get("state_before_digest") != decision.state_sha256
                or payload.get("authorized_state_digest") != decision.state_sha256
                or payload.get("policy_decision_digest") != decision_digests[candidate]
                or payload.get("policy_decision_id") != decision.decision_id
                or payload.get("policy_digest") != decision.policy_sha256
                or payload.get("execution_id") != f"execution-{action_id}"
                or payload.get("target_id") != key[1]
                or (payload.get("action_type"), payload.get("action_configuration_version"))
                != candidate_types[candidate]
                or row["disposition"] != decision.disposition
                or payload.get("adapter") != "simulated_only"
                or payload.get("network_enabled") is not False
                or outcome != "executed"
                or (candidate, None) in dispatched
            ):
                raise ValueError("Direct dispatch contradicts its original candidate authorization")
            dispatched.add((candidate, None))
        else:
            if outcome in {"pending", "capacity", "refused"}:
                evaluation = evaluations.get(candidate)
                if (
                    evaluation is None
                    or evaluation.disposition != "ESCALATE"
                    or candidate in admission_by_candidate
                ):
                    raise ValueError("Review admission requires an original unallocated escalation")
                admission_by_candidate.add(candidate)
            if outcome == "pending":
                admission = payload["binding"]
                if request in admissions or not isinstance(request, str):
                    raise ValueError("Pending referrals require a unique request digest")
                if (
                    not isinstance(admission, dict)
                    or not isinstance(admission.get("action"), dict)
                    or canonical_sha256(admission) != request
                    or admission.get("action_digest") != canonical_sha256(admission["action"])
                    or admission.get("subject_id") != key[1]
                    or admission.get("referral_digest") != candidate_digests[candidate]
                    or admission.get("referral_decision_digest") != decision_digests[candidate]
                    or admission.get("submitted_tick") != tick
                    or admission.get("policy_digest") != evaluations[candidate].policy_sha256
                    or admission.get("state_digest") != evaluations[candidate].state_sha256
                ):
                    raise ValueError(
                        "Review package contradicts its originating candidate, decision or request"
                    )
                contract = admission.get("contract")
                if not isinstance(contract, str):
                    raise ValueError("Missing governed review contract")
                operator = {
                    "guarded-review-isolation-v1": "isolation",
                    "guarded-review-isolation-v2": "isolation",
                    "guarded-review-sensing-v1": "sensing",
                    "guarded-review-sensing-v2": "sensing",
                }.get(contract)
                if (
                    operator is None
                    or admission["action"].get("id")
                    != f"reviewed-{operator}-{candidate_digests[candidate]}"
                ):
                    raise ValueError("Reviewed action identity differs from the admitted referral")
                action = admission["action"]
                if admission["due_tick"] != action.get("tick"):
                    raise ValueError("Reviewed action tick differs from its admission")
                admissions[request] = AdmittedReview(
                    candidate,
                    key,
                    action["id"],
                    admission["action_digest"],
                    action["target_id"],
                    action["action_type"],
                    admission["due_tick"],
                    admission["policy_digest"],
                )
                pending[request] = None
            if request is not None:
                ref = admissions.get(request)
                if ref is None or ref.key != key:
                    raise ValueError("Review request differs from its originating candidate")
                candidate, action_id = ref.candidate, ref.action_id
            if outcome in {"approved", "denied", "expired"}:
                if request not in pending:
                    raise ValueError("Review resolution has no open referral")
                pending.pop(request)
                resolutions[request] = outcome
            if outcome in {"unauthorized", "executed"}:
                if resolutions.get(request) != "approved":
                    raise ValueError("Reviewed dispatch requires an approved referral")
                if (candidate, request) in dispatched:
                    raise ValueError("Duplicate reviewed dispatch")
                dispatched.add((candidate, request))
                stage = "reviewed_dispatch"
                actual = payload["policy_decision"]
                admitted = admissions[request]
                if (
                    actual.get("action_id") != action_id
                    or actual.get("id") != f"policy-decision-{action_id}"
                    or type(actual.get("tick")) is not int
                    or actual.get("tick") != tick
                    or actual.get("source") != "synthetic"
                    or actual.get("action_digest") != admitted.action_digest
                    or actual.get("action_type") != admitted.action_type
                    or actual.get("target_id") != admitted.target_id
                ):
                    raise ValueError("Dispatch does not identify its admitted reviewed action")
                approved = (
                    actual.get("policy_digest") == admitted.policy_digest
                    and actual.get("disposition") == "APPROVE"
                )
                timely = tick == admitted.due_tick
                if outcome == "executed" and not (approved and timely):
                    raise ValueError(
                        "Executed dispatch requires timely approval for the admitted action"
                    )
                if outcome == "executed" and (
                    actual.get("state_digest") is None
                    or actual["state_digest"] != payload.get("state_before_digest")
                    or payload.get("disposition") != "EXECUTED"
                    or payload.get("adapter") != "simulated_only"
                    or payload.get("network_enabled") is not False
                    or payload.get("execution_id") != f"execution-{action_id}"
                ):
                    raise ValueError(
                        "Execution record contradicts its reviewed dispatch authorization"
                    )
                if outcome == "unauthorized":
                    refusal = DispatchChecks(
                        timely=payload["timely"],
                        prestate_matches=payload["prestate_matches"],
                        dispatch_suspended=payload["dispatch_suspended"],
                    )
                    if refusal.timely != timely or (
                        approved
                        and timely
                        and refusal.prestate_matches
                        and not refusal.dispatch_suspended
                    ):
                        raise ValueError("Recorded refusal has no consistent failed dispatch check")
                decision = DecisionReference.model_validate(
                    {
                        "decision_id": actual["id"],
                        "action_sha256": actual["action_digest"],
                        "policy_version": actual["policy_version"],
                        "policy_sha256": actual["policy_digest"],
                        "disposition": actual["disposition"],
                        "state_sha256": actual["state_digest"],
                    }
                )
            else:
                stage = "simulated_review"
                if outcome != "pending":
                    reviews[outcome] += 1
        facts.append(
            PolicyFact(
                sequence=sequence,
                tick=tick,
                candidate_sequence=candidate,
                candidate_id=key[0],
                governed_action_id=action_id,
                stage=stage,
                outcome=outcome,
                request_sha256=request,
                decision=decision,
                refusal_checks=refusal,
            )
        )
    if candidate_digests.keys() != evaluations.keys():
        raise ValueError("Every completed candidate occurrence requires one initial decision")
    if pending:
        reviews["pending_at_horizon"] = len(pending)
    return PolicyObservations(
        horizon_tick=horizon,
        initial_dispositions=dict(sorted(initial.items())),
        reviewed_referral_count=sum(reviews.values()),
        review_dispositions=dict(sorted(reviews.items())),
        pending_requests_at_horizon=tuple(pending),
        facts=tuple(facts),
    )


def verified_policy_trace(
    rows: Sequence[Mapping[str, object]],
    run_id: str,
    configuration_sha256: str,
    policy_definition: Mapping[str, object],
    policy: SafetyPolicy,
) -> PolicyTrace:
    """Read only replay-checked rows. A delayed review belongs to its admitted request digest."""
    observed = policy_observations(rows)
    return PolicyTrace(
        run_id=run_id,
        configuration_sha256=configuration_sha256,
        policy_definition_sha256=canonical_sha256(policy_definition),
        effective_policy=policy,
        effective_policy_sha256=canonical_sha256(policy),
        **observed.model_dump(),
    )
