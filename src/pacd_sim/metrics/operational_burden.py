"""Observed proposal, simulated review and process measurements for one verified episode."""

import json
from collections.abc import Mapping, Sequence
from typing import Literal, Self, cast

from pydantic import TypeAdapter, model_validator

from pacd_sim.configuration import BaselineConfig, MatchedReviewConfig, ReviewConfig, ScenarioConfig
from pacd_sim.metrics.process_sample import PreterminalProcess
from pacd_sim.metrics.review_routing import guarded_review_projections
from pacd_sim.metrics.worker_resources import WorkerResources
from pacd_sim.reproducibility.canonical import canonical_json, canonical_sha256
from pacd_sim.schema import Sha256Digest, Signed64Count, StrictFrozenModel


def operational_burden(
    rows: Sequence[Mapping[str, object]],
    *,
    run_id: str,
    config_sha256: str,
    raw_sha256: str,
    matched_review: bool,
    approval_burden: Mapping[str, object] | None,
    worker_resources: Mapping[str, object] | None,
) -> dict[str, object]:
    submissions: list[dict[str, object]] = []
    probes: list[dict[str, object]] = []
    ballots = []
    offered = 0
    for row in rows:
        if row["event_type"] not in {"candidate_action", "baseline_decision"}:
            continue
        payload = json.loads(str(row["payload_json"]))
        reference = {
            "sequence": row["sequence"],
            "tick": row["tick"],
            "raw_row_sha256": canonical_sha256(row),
        }
        if row["event_type"] == "candidate_action":
            owner = payload["proposer"]
            group = probes if owner == "diagnostic-safety-probe" else submissions
            group.append(reference | {"action_id": row["action_id"], "proposer": owner})
        elif "specialist_review" in payload:
            ballot = payload["specialist_review"]
            offered += len(ballot["offered_action_ids"])
            ballots.append(reference | {"offered_action_ids": ballot["offered_action_ids"]})
    queue = approval_burden or {}
    process = worker_resources or {}
    return {
        "format": "pacd-operational-burden-v1",
        "run_id": run_id,
        "config_sha256": config_sha256,
        "raw_semantic_sha256": raw_sha256,
        "proposals": {
            "submitted_candidate_count": len(submissions),
            "submissions": submissions,
            "diagnostic_probe_count": len(probes),
            "diagnostic_probes": probes,
            "specialist_offer_count": offered if matched_review else None,
            "specialist_ballots": ballots,
        },
        "simulated_review": {
            "scope": "observed_simulated_queue"
            if approval_burden is not None
            else "queue_not_modeled",
            "clock_unit": "simulation_ticks",
            **{
                key: queue.get(key)
                for key in (
                    "request_count",
                    "requests",
                    "observed_request_ticks",
                    "resolved_wait_denominator",
                    "resolved_wait_sum_ticks",
                    "override_count",
                )
            },
            "override_status": queue.get("override_status", "queue_not_modeled"),
        },
        "process": {
            "scope": process.get("scope", "not_recorded"),
            "cpu_unit": "process_nanoseconds",
            "memory_unit": "bytes",
            **{
                key: process.get(key)
                for key in (
                    "episode_cpu_ns",
                    "episode_cpu_window",
                    "decision_cpu_window",
                    "peak_resident_bytes",
                    "peak_window",
                )
            },
            "decision_samples": process.get("decisions"),
            "peak_method": process.get("peak_method", "not_recorded"),
            "resource_record_sha256": canonical_sha256(
                {k: process[k] for k in WorkerResources.model_fields}
            )
            if process
            else None,
        },
    }


class SimulatedBurden(StrictFrozenModel):
    """Observed, raw-regenerable counts and time on the scenario clock."""

    submitted_candidates: Signed64Count
    diagnostic_probes: Signed64Count
    specialist_offers: Signed64Count | None
    admitted_requests: Signed64Count | None
    pending_at_horizon: Signed64Count | None
    observed_request_ticks: Signed64Count | None
    resolved_wait_count: Signed64Count | None
    resolved_wait_ticks: Signed64Count | None
    observed_vetoes: Signed64Count | None
    clock_unit: Literal["simulation_ticks"] = "simulation_ticks"

    @model_validator(mode="after")
    def _reconcile_waits(self) -> Self:
        pending, observed = self.pending_at_horizon, self.observed_request_ticks
        count, wait = self.resolved_wait_count, self.resolved_wait_ticks
        if self.admitted_requests is None:
            if any(v is not None for v in (pending, observed, count, wait, self.observed_vetoes)):
                raise ValueError("An unmodeled queue has no observed wait or veto counts")
        elif (
            pending is None
            or observed is None
            or count is None
            or wait is None
            or pending + count != self.admitted_requests
            or wait > observed
            or (not pending and wait != observed)
            or (not count and wait != 0)
            or (self.observed_vetoes is not None and self.observed_vetoes > count)
        ):
            raise ValueError("Episode queue counts and waits do not reconcile")
        return self


class NativeBurden(SimulatedBurden):
    process_scope: Literal["not_recorded_in_this_raw_format"] = "not_recorded_in_this_raw_format"
    episode_cpu_ns: None = None
    peak_resident_bytes: None = None


class SampledBurden(SimulatedBurden):
    process_observation: PreterminalProcess
    process_observation_sha256: Sha256Digest

    @model_validator(mode="after")
    def _check_observation_digest(self) -> Self:
        if canonical_sha256(self.process_observation) != self.process_observation_sha256:
            raise ValueError("Process observation does not match its occurrence digest")
        return self


def native_burden_fields(rows: list[dict[str, object]], raw_sha256: str) -> str:
    terminal = json.loads(str(rows[-1]["payload_json"]))
    definition = terminal.get("evaluator_condition")
    if canonical_sha256(definition) != rows[0]["condition_id"]:
        raise ValueError("Evaluator condition differs from the original condition identity")
    condition: BaselineConfig | ReviewConfig = TypeAdapter(
        BaselineConfig | ReviewConfig
    ).validate_python(definition)
    # The native control reducer already matches this scenario to the original raw digest.
    scenario = ScenarioConfig.model_validate(terminal["evaluator_scenario"])
    queue = None
    if scenario.guarded_review is not None:
        queue = guarded_review_projections(
            rows,
            include_review_routing=False,
            include_approval_burden=True,
            override_policy=scenario.guarded_review.override_policy,
        )["approval_burden"]
    report = operational_burden(
        rows,
        run_id=str(rows[0]["run_id"]),
        config_sha256=str(rows[0]["config_hash"]),
        raw_sha256=raw_sha256,
        matched_review=isinstance(condition, MatchedReviewConfig),
        approval_burden=queue,
        worker_resources=None,
    )
    proposals = cast(Mapping[str, object], report["proposals"])
    observed_queue = cast(Mapping[str, object], report["simulated_review"])
    requests = observed_queue["requests"]
    fields: dict[str, object] = {
        "submitted_candidates": proposals["submitted_candidate_count"],
        "diagnostic_probes": proposals["diagnostic_probe_count"],
        "specialist_offers": proposals["specialist_offer_count"],
        "admitted_requests": observed_queue["request_count"],
        "pending_at_horizon": sum(r["outcome"] == "pending_at_horizon" for r in requests)
        if isinstance(requests, list)
        else None,
        "observed_request_ticks": observed_queue["observed_request_ticks"],
        "resolved_wait_count": observed_queue["resolved_wait_denominator"],
        "resolved_wait_ticks": observed_queue["resolved_wait_sum_ticks"],
        "observed_vetoes": observed_queue["override_count"],
    }
    if rows[-1]["raw_event_format"] == "episode_process_v1":
        if not isinstance(condition, MatchedReviewConfig) or scenario.guarded_review is None:
            raise ValueError("Process measurements require a matched review configuration")
        sample = PreterminalProcess.from_wire(terminal.get("process_observation"))
        sample.verify_prefix(rows[:-1])
        return canonical_json(
            SampledBurden.model_validate(
                fields
                | {
                    "process_observation": sample,
                    "process_observation_sha256": canonical_sha256(sample),
                }
            )
        )
    return canonical_json(NativeBurden.model_validate(fields))
