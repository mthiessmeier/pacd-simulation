"""Observed governor, simulated review and dispatch decisions in verified event order."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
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


def policy_observations(rows: Sequence[Mapping[str, object]]) -> PolicyObservations:
    candidates: dict[tuple[str, str], int] = {}
    admissions: dict[str, tuple[int, str]] = {}
    evaluations: dict[int, DecisionReference] = {}
    admitted_keys: dict[str, tuple[str, str]] = {}
    pending: dict[str, None] = {}
    initial: Counter[str] = Counter()
    reviews: Counter[str] = Counter()
    facts = []
    horizon = 0
    for row in rows:
        kind = row["event_type"]
        tick = int(cast(float, row["tick"]))
        sequence = cast(int, row["sequence"])
        if kind == "manifest":
            horizon = tick
        key = (str(row["action_id"]), str(row["entity_id"]))
        if kind == "candidate_action":
            candidates[key] = sequence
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
            evaluations[candidate] = decision
            initial[outcome] += 1
        elif kind == "simulated_execution":
            stage = "direct_dispatch"
            if candidate not in evaluations:
                raise ValueError("Dispatch has no preceding decision")
            decision = evaluations[candidate]
        else:
            if outcome == "pending":
                admission = payload["binding"]
                if request in admissions or not isinstance(request, str):
                    raise ValueError("Pending referrals require a unique request digest")
                admissions[request] = (candidate, admission["action"]["id"])
                admitted_keys[request] = key
                pending[request] = None
            if request is not None:
                if admitted_keys.get(request) != key:
                    raise ValueError("Review request differs from its originating candidate")
                candidate, action_id = admissions[request]
            if outcome in {"approved", "denied", "expired"}:
                if request not in pending:
                    raise ValueError("Review resolution has no open referral")
                pending.pop(request)
            if outcome in {"unauthorized", "executed"}:
                stage = "reviewed_dispatch"
                actual = payload["policy_decision"]
                if outcome == "unauthorized":
                    refusal = DispatchChecks(
                        timely=payload["timely"],
                        prestate_matches=payload["prestate_matches"],
                        dispatch_suspended=payload["dispatch_suspended"],
                    )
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
