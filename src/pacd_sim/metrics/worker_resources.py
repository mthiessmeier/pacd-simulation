"""Bounded, observational worker resource records for the two matched review conditions."""

import json
from typing import Annotated, Literal, Self, cast

from pydantic import BeforeValidator, ConfigDict, Field, model_validator

from pacd_sim.constants import MATCHED_SUBMISSION_ORDINAL
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import Sha256Digest, Signed64Count, StableId, StrictFrozenModel


class DecisionCPU(StrictFrozenModel):
    model_config = ConfigDict(revalidate_instances="always")

    sequence: Signed64Count
    row_sha256: Sha256Digest
    cpu_ns: Signed64Count


type PeakMethod = Literal[
    "windows_peak_working_set",
    "linux_ru_maxrss_kib",
    "darwin_ru_maxrss_bytes",
    "unavailable_shared_process",
    "unavailable_platform",
    "unavailable_read_error",
]
type WorkerScope = Literal["dedicated_worker", "shared_test_process"]


class WorkerResources(StrictFrozenModel):
    """A producer observation tied to one run, condition, and ordered decision rows."""

    model_config = ConfigDict(revalidate_instances="always")

    profile: Literal["matched_worker_resources_v1"]
    run_id: StableId
    config_sha256: Sha256Digest
    condition: Literal["review_independent_v1", "review_coordinated_v1"]
    scope: WorkerScope
    episode_cpu_ns: Signed64Count
    decisions: Annotated[
        tuple[DecisionCPU, ...],
        Field(max_length=100),
        BeforeValidator(lambda v: tuple(v) if isinstance(v, list) else v),
    ]
    peak_method: PeakMethod
    peak_resident_bytes: Annotated[int, Field(gt=0, lt=2**63)] | None

    @model_validator(mode="after")
    def _consistent_measurements(self) -> Self:
        if self.peak_method.startswith("unavailable") != (self.peak_resident_bytes is None):
            raise ValueError("peak measurement requires a matching method and observation")
        if (self.scope == "shared_test_process") != (
            self.peak_method == "unavailable_shared_process"
        ):
            raise ValueError("a shared test process cannot supply an episode memory peak")
        if sum(d.cpu_ns for d in self.decisions) > self.episode_cpu_ns:
            raise ValueError("decision CPU intervals exceed total episode process CPU")
        seq = [d.sequence for d in self.decisions]
        if seq != sorted(set(seq)):
            raise ValueError("expected distinct ordered decision rows")
        return self


def verified_worker_resources(
    observation: object,
    rows: tuple[dict[str, object], ...],
    *,
    run_id: str,
    config_hash: str,
    condition: str,
    os_class: str,
) -> dict[str, object]:
    """Check identities and realized opportunities without resampling historical clocks."""
    resource = WorkerResources.model_validate(observation)
    if (resource.run_id, resource.config_sha256, resource.condition) != (
        run_id,
        config_hash,
        condition,
    ):
        raise ValueError(
            "worker resource observation belongs to a different run, configuration or condition"
        )
    systems = {
        "windows_peak_working_set": "Windows",
        "linux_ru_maxrss_kib": "Linux",
        "darwin_ru_maxrss_bytes": "Darwin",
    }
    if resource.peak_method in systems and systems[resource.peak_method] != os_class:
        raise ValueError("resource peak method contradicts the producer operating system")
    if resource.peak_method == "unavailable_platform" and os_class in systems.values():
        raise ValueError("reported unsupported peak method on a supported system")
    decisions = [r for r in rows if r["event_type"] == "baseline_decision"]
    if len(decisions) != len(resource.decisions):
        raise ValueError("resource observations must cover every matched review decision")
    proposals = 0
    opportunities = 0
    for row, sample in zip(decisions, resource.decisions, strict=True):
        if (row["sequence"], canonical_sha256(row)) != (sample.sequence, sample.row_sha256):
            raise ValueError("resource observation does not bind the exact decision row")
        ballot = json.loads(cast(str, row["payload_json"]))["specialist_review"]
        proposals += len(ballot["offered_action_ids"])
        opportunities += int(ballot["opportunity"])
    return resource.model_dump(mode="json") | {
        "cpu_unit": "process_nanoseconds",
        "episode_cpu_window": "after_governed_input_validation_through_summary_generation",
        "decision_cpu_window": "matched_proposal_arbitration_and_episode_gate_before_audit",
        "peak_window": "dedicated_process_lifetime_through_summary_sample",
        "observed_submission_opportunities": opportunities,
        "planning_budget": {
            "governed_submission_ordinal": MATCHED_SUBMISSION_ORDINAL,
            "submission_opportunities_per_episode": 1,
            "decision_cpu_quota_ns": None,
        },
        "offered_proposals": proposals,
    }
