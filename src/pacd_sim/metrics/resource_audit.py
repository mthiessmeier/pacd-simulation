"""Audit individual observations from a pinned plan without pooling unlike conditions."""

import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import cast

from pacd_sim.comparison import ComparisonPlan, PlannedAttempt, condition_contract
from pacd_sim.constants import MATCHED_REVIEW_NAMES, MATCHED_SUBMISSION_ORDINAL
from pacd_sim.reproducibility.canonical import canonical_sha256

type _Record = Mapping[str, object]


def _proposals(
    rows: Sequence[_Record], condition: str, *, review: bool, sensing: bool
) -> dict[str, object]:
    """Count proposals before suppression and reconcile admissions to actual submissions."""
    decisions = [r for r in rows if r["event_type"] in ("baseline_decision", "defender_decision")]
    candidates = [r for r in rows if r["event_type"] == "candidate_action"]
    proposers = [json.loads(str(r["payload_json"]))["proposer"] for r in candidates]
    specialist = condition in MATCHED_REVIEW_NAMES
    submitted: list[str] = []
    offered = arbitration = suppressed = opportunities = 0
    for row in decisions:
        payload = json.loads(str(row["payload_json"]))
        if payload["policy"] != condition:
            raise ValueError("Resource decision belongs to another condition")
        candidate = payload["candidate_action_id"]
        if candidate is not None:
            submitted.append(candidate)
        if specialist:
            ballot = payload["specialist_review"]
            offered += len(ballot["offered_action_ids"])
            arbitration += len(ballot["arbitration_suppressed_ids"])
            suppressed += len(ballot["episode_suppressed_ids"])
            opportunities += int(ballot["opportunity"])
        else:
            offered += int(payload.get("raw_candidate_action_id", candidate) is not None)
            suppressed += int(payload.get("duplicate_suppressed", False))
            if sensing:
                opportunities += int(payload["opportunity"])
    if review and (
        submitted != [row["action_id"] for row in candidates]
        or any(proposer != condition for proposer in proposers)
        or offered != len(submitted) + suppressed + arbitration
    ):
        raise ValueError("Offered and submitted proposals do not reconcile")
    return {
        "basis": (
            "specialist_offers"
            if specialist
            else "review_decisions"
            if review
            else "no_decision_stream"
        ),
        "decision_count": len(decisions),
        "decision_rows_by_source": (
            dict(Counter(str(row["source_module"]) for row in decisions))
            if rows and "source_module" in rows[0]
            else None
        ),
        "decision_rows_sha256": canonical_sha256(decisions),
        "candidate_rows_sha256": canonical_sha256(candidates),
        "candidate_rows_by_proposer": dict(Counter(proposers)),
        "offered_proposals": offered if review else None,
        "arbitration_suppressed": arbitration if specialist else None,
        "duplicate_suppressed": suppressed if review else None,
        "submitted_proposals": len(submitted) if review else None,
        "observed_submission_opportunities": opportunities if specialist else None,
        "observed_sensing_opportunities": opportunities if sensing else None,
    }


def _measurements(worker: _Record | None) -> dict[str, object]:
    if worker is None:
        return {
            "scope": None,
            "cpu_unit": None,
            "episode_cpu_status": "no_resource_profile",
            "episode_cpu_ns": None,
            "episode_cpu_window": None,
            "decision_cpu_status": "no_resource_profile",
            "decision_cpu_total_ns": None,
            "decision_cpu_window": None,
            "decision_samples_sha256": None,
            "peak_status": "no_resource_profile",
            "peak_resident_bytes": None,
            "peak_method": None,
            "peak_window": None,
        }
    samples = cast(list[dict[str, object]], worker["decisions"])
    return {
        "episode_cpu_status": "observed",
        "decision_cpu_status": "observed" if samples else "no_decision_samples",
        "decision_cpu_total_ns": (
            sum(cast(int, sample["cpu_ns"]) for sample in samples) if samples else None
        ),
        "decision_samples_sha256": canonical_sha256(samples),
        "peak_status": (
            "observed" if worker["peak_resident_bytes"] is not None else worker["peak_method"]
        ),
        **{
            key: worker[key]
            for key in (
                "scope",
                "cpu_unit",
                "episode_cpu_ns",
                "episode_cpu_window",
                "decision_cpu_window",
                "peak_resident_bytes",
                "peak_method",
                "peak_window",
            )
        },
    }


def verified_resource_observation(
    config: _Record,
    manifest: _Record,
    rows: Sequence[_Record],
    worker: _Record | None,
    *,
    manifest_sha256: str,
    raw_semantic_sha256: str,
    raw_parquet_sha256: str,
    raw_jsonl_sha256: str,
) -> dict[str, object]:
    """Project only the already authenticated manifest, configuration and raw snapshot."""
    access = condition_contract(config)
    metric = cast(_Record, config["metric_definition"])
    profile = metric.get("resource_profile")
    scenario = cast(_Record, config["scenario"])
    sensing = cast(_Record | None, scenario.get("sensing_operator"))
    proposals = _proposals(
        rows,
        access.condition,
        review=access.actions == "require_human_review",
        sensing=sensing is not None,
    )
    if (worker is None) != (profile is None) or (
        worker is not None
        and (
            worker["profile"] != profile
            or worker["condition"] != access.condition
            or worker["run_id"] != manifest["run_id"]
            or worker["config_sha256"] != manifest["config_hash_start"]
            or worker["offered_proposals"] != proposals["offered_proposals"]
            or worker["observed_submission_opportunities"]
            != proposals["observed_submission_opportunities"]
        )
    ):
        raise ValueError("Worker resources differ from the verified condition or decisions")
    specialist = access.condition in MATCHED_REVIEW_NAMES
    planning_budget: dict[str, object] = {
        "governed_submission_ordinal": MATCHED_SUBMISSION_ORDINAL if specialist else None,
        "submission_opportunities_per_episode": 1 if specialist else None,
        "decision_cpu_quota_ns": None,
    }
    if worker is not None and worker["planning_budget"] != planning_budget:
        raise ValueError("Unexpected matched review planning budget")
    early = None
    if metric.get("raw_event_format") == "episode_process_v1":
        early = json.loads(str(rows[-1]["payload_json"]))["process_observation"]
        if canonical_sha256(early) != manifest["preterminal_process_sha256"]:
            raise ValueError("Preterminal sample differs from the verified occurrence")
    return {
        "manifest_sha256": manifest_sha256,
        "raw_semantic_sha256": raw_semantic_sha256,
        "raw_jsonl_sha256": raw_jsonl_sha256,
        "raw_parquet_sha256": raw_parquet_sha256,
        "config_sha256": manifest["config_hash_start"],
        "metric_definition_sha256": manifest["metric_definition_hash"],
        "code_commit": manifest["code_commit"],
        "access": access.model_dump(),
        "resource_profile": profile,
        "preterminal_process": early,
        "preterminal_process_sha256": manifest.get("preterminal_process_sha256"),
        "runtime": {
            "os_class": manifest["os_class"],
            "python_version": manifest["python_version"],
            "lockfile_sha256": manifest["lockfile_hash"],
            "cpu_worker_count": manifest["cpu_worker_count"],
        },
        "hardware_allocation": None,
        "planning_budget_basis": "matched_review_contract" if specialist else None,
        "planning_budget": planning_budget | {"memory_quota_bytes": None},
        "modeled_switch_budget": sensing["budget"] if sensing is not None else None,
        "proposals": proposals,
        "measurements": _measurements(worker),
    }


def _system_contexts(
    attempts: list[PlannedAttempt], observations: Mapping[str, _Record]
) -> list[dict[str, object]]:
    """List observed differences only within original, verified system-level contexts."""
    groups: dict[tuple[str, str, int, str], list[PlannedAttempt]] = defaultdict(list)
    for attempt in attempts:
        expected = attempt.expected
        contract = expected.condition_contract
        if contract is not None and attempt.comparison_mode == "system_level":
            key = (
                contract.comparison_context_sha256,
                expected.code_commit,
                attempt.seed,
                expected.seed_registry_sha256,
            )
            groups[key].append(attempt)
    contexts = []
    for key, members in groups.items():
        if len({m.expected.condition for m in members}) < 2:
            continue
        contracts = [m.expected.condition_contract for m in members]
        runtimes = [cast(_Record, observations[m.attempt_id]["runtime"]) for m in members]
        unknown = [k for k in runtimes[0] if any(r[k] in (None, "UNAVAILABLE") for r in runtimes)]
        contexts.append(
            {
                "comparison_context_sha256": key[0],
                "code_commit": key[1],
                "seed": key[2],
                "seed_registry_sha256": key[3],
                "attempt_ids": [m.attempt_id for m in members],
                "differing_access": [
                    k
                    for k in ("observations", "actions")
                    if len({getattr(c, k) for c in contracts}) > 1
                ],
                "unavailable_runtime_fields": unknown,
                "differing_runtime_fields": [
                    k for k in runtimes[0] if k not in unknown and len({r[k] for r in runtimes}) > 1
                ],
            }
        )
    return contexts


def resource_audit(
    plan: ComparisonPlan,
    digest: str,
    rows: Sequence[_Record],
    observations: Mapping[str, _Record],
    pairs: Sequence[_Record],
    *,
    mixed: bool,
) -> dict[str, object]:
    """Retain the plan order, including every retry and every withheld observation."""
    slots = []
    verified = []
    for attempt, row in zip(plan.attempts, rows, strict=True):
        observed = observations.get(attempt.attempt_id) if row["status"] == "COMPLETED" else None
        mode_basis = None
        if observed is not None:
            verified.append(attempt)
            mode_basis = "verified_manifest" if row.get("mode_binding") else "pinned_ownership"
        pair = attempt.coordination_pair
        contract = attempt.expected.condition_contract
        slots.append(
            {
                "attempt_id": attempt.attempt_id,
                "invocation_id": attempt.invocation_id,
                "cell_id": attempt.cell_id,
                "retry_of": attempt.retry_of,
                "seed": attempt.seed,
                "mode": attempt.comparison_mode,
                "verified_mode_basis": mode_basis,
                "condition": attempt.expected.condition,
                "declared_access": contract.model_dump() if contract else None,
                "pair_id": pair.pair_id if pair else None,
                "declared_role": attempt.expected.condition if pair else None,
                "status": row["status"],
                "reason": row["reason"],
                "run_id": row["run_id"],
                "metrics_sha256": row["metrics_sha256"],
                "allocated_worker_policy_sha256": row.get("allocated_worker_policy_sha256"),
                "observed": observed,
            }
        )
    return {
        "format": "pacd-planned-resource-audit-v1",
        "plan_sha256": digest,
        "scope": "individual_attempts",
        "units": {"cpu": "process_nanoseconds", "peak_resident": "bytes", "proposals": "count"},
        "declared_worker_policy": plan.worker_policy.model_dump() if plan.worker_policy else None,
        "attempts": slots,
        "context_status": "withheld_incompatible_definitions" if mixed else "separate_conditions",
        "system_level_contexts": None if mixed else _system_contexts(verified, observations),
        "controlled_pairs": None
        if mixed
        else [
            {"pair_id": pair["pair_id"], "coordination_status": pair["status"]} for pair in pairs
        ],
    }
