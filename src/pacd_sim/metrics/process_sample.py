"""Occurrence-specific process observations collected before the final raw marker."""

from collections.abc import Mapping, Sequence
from typing import Literal, Self

from pydantic import Field, model_validator

from pacd_sim.metrics.worker_resources import PeakMethod, WorkerResources, WorkerScope
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import Sha256Digest, Signed64Count, StableId, StrictFrozenModel


class PreterminalProcess(StrictFrozenModel):
    profile: Literal["preterminal_process_v1"] = "preterminal_process_v1"
    cpu_window: Literal["after_input_validation_to_preterminal_sample"] = (
        "after_input_validation_to_preterminal_sample"
    )
    peak_window: Literal["dedicated_process_lifetime_to_preterminal_sample"] = (
        "dedicated_process_lifetime_to_preterminal_sample"
    )
    run_id: StableId
    config_sha256: Sha256Digest
    condition_id: Sha256Digest
    preceding_row_sha256: Sha256Digest
    preceding_sequence: Signed64Count
    scope: WorkerScope
    os_class: StableId
    start_process_ns: Signed64Count | None
    end_process_ns: Signed64Count | None
    episode_cpu_ns: Signed64Count | None
    peak_method: PeakMethod
    peak_resident_bytes: int | None = Field(gt=0, lt=2**63)

    @model_validator(mode="after")
    def _check_sample(self) -> Self:
        if self.scope == "shared_test_process":
            if (self.start_process_ns, self.end_process_ns, self.episode_cpu_ns) != (
                None,
                None,
                None,
            ):
                raise ValueError(
                    "Shared-process intervals cannot supply dedicated CPU observations"
                )
        elif (
            self.start_process_ns is None
            or self.end_process_ns is None
            or self.episode_cpu_ns != self.end_process_ns - self.start_process_ns
        ):
            raise ValueError(
                "CPU sample must equal the difference of the dedicated process clock readings"
            )
        if (self.peak_method == "unavailable_shared_process") != (
            self.scope == "shared_test_process"
        ):
            raise ValueError("Process peak method contradicts its measurement scope")
        if self.peak_method.startswith("unavailable") != (self.peak_resident_bytes is None):
            raise ValueError("Process peak requires matching method and bytes")
        known = {
            "Windows": "windows_peak_working_set",
            "Linux": "linux_ru_maxrss_kib",
            "Darwin": "darwin_ru_maxrss_bytes",
        }
        if self.peak_resident_bytes is not None and known.get(self.os_class) != self.peak_method:
            raise ValueError("Process peak method contradicts the producer operating system")
        if self.peak_method == "unavailable_platform" and self.os_class in known:
            raise ValueError("Supported platform reported as unsupported")
        return self

    @classmethod
    def from_wire(cls, value: object) -> Self:
        sample = cls.model_validate(value)
        if sample.model_dump() != value:
            raise ValueError(
                "Process observation must include its complete window and field declarations"
            )
        return sample

    def verify_prefix(self, rows: Sequence[Mapping[str, object]]) -> None:
        if not rows:
            raise ValueError("Process observation requires a preceding observation")
        last = rows[-1]
        if (
            self.run_id,
            self.config_sha256,
            self.condition_id,
            self.preceding_sequence,
            self.preceding_row_sha256,
        ) != (
            last["run_id"],
            last["config_hash"],
            last["condition_id"],
            last["sequence"],
            canonical_sha256(last),
        ):
            raise ValueError("Process sample differs from its preceding raw episode and sequence")

    def verify_later_sample(self, later: WorkerResources, os_class: str) -> None:
        if (self.run_id, self.config_sha256, self.scope, self.os_class) != (
            later.run_id,
            later.config_sha256,
            later.scope,
            os_class,
        ):
            raise ValueError(
                "Process samples differ in occurrence, configuration, scope or operating system"
            )
        if self.episode_cpu_ns is not None and not (
            sum(d.cpu_ns for d in later.decisions) <= self.episode_cpu_ns <= later.episode_cpu_ns
        ):
            raise ValueError("Process samples contradict their nested CPU observation windows")
        if (
            self.peak_resident_bytes is not None
            and later.peak_resident_bytes is not None
            and self.peak_resident_bytes > later.peak_resident_bytes
        ):
            raise ValueError("Process lifetime peak decreases between the two observations")

    def comparison_contract(self) -> dict[str, object]:
        # Only the kind of instrument is repeatable. Full observations remain in both
        # physical peers, are independently custody-checked and have their own digest.
        return {
            "profile": self.profile,
            "cpu_window": self.cpu_window,
            "peak_window": self.peak_window,
        }
