"""Parent-retained byte identities for predeclared interrupted diagnostic audits."""

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, field_validator

from pacd_sim.audit.writer import parse_event_created_at
from pacd_sim.reproducibility.receipts import read_stable_bytes
from pacd_sim.schema import Sha256Digest, StableId, StrictFrozenModel


class PrefixBinding(StrictFrozenModel):
    format: Literal["pacd-failed-raw-prefix-v1"] = "pacd-failed-raw-prefix-v1"
    run_id: StableId
    invocation_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    plan_sha256: Sha256Digest
    ownership_sha256: Sha256Digest
    captured_at: str

    @field_validator("captured_at")
    @classmethod
    def _canonical_utc(cls, value: str) -> str:
        parse_event_created_at(value)
        return value


class CapturedPrefix(PrefixBinding):
    state: Literal["captured"] = "captured"
    config_sha256: Sha256Digest
    registry_sha256: Sha256Digest
    jsonl_sha256: Sha256Digest
    parquet_sha256: Sha256Digest


class UnavailablePrefix(PrefixBinding):
    state: Literal["unavailable"] = "unavailable"
    reason: Literal["missing_input_or_raw_peer", "unreadable_input_or_raw_peer"]


type PrefixRecord = Annotated[CapturedPrefix | UnavailablePrefix, Field(discriminator="state")]
PREFIX_RECORD: TypeAdapter[PrefixRecord] = TypeAdapter(PrefixRecord)


def capture_raw_prefix(
    root: Path, *, run_id: str, invocation_id: str, plan_sha256: str, ownership_sha256: str
) -> CapturedPrefix | UnavailablePrefix:
    """Capture only fixed local paths, after the failed worker has stopped writing."""
    fields: dict[str, str] = {}
    reason: Literal["missing_input_or_raw_peer", "unreadable_input_or_raw_peer"] | None = None
    for key, name, limit in (
        ("config_sha256", "canonical_config.json", 4 * 1024**2),
        ("registry_sha256", "seed_registry.json", 4 * 1024**2),
        ("jsonl_sha256", "raw/events.jsonl", 64 * 1024**2),
        ("parquet_sha256", "raw/events.parquet", 64 * 1024**2),
    ):
        try:
            data = read_stable_bytes(root / name, max_bytes=limit)
        except FileNotFoundError:
            reason = "missing_input_or_raw_peer"
            break
        except (OSError, ValueError):
            reason = "unreadable_input_or_raw_peer"
            break
        fields[key] = hashlib.sha256(data).hexdigest()
    binding = PrefixBinding(
        run_id=run_id,
        invocation_id=invocation_id,
        plan_sha256=plan_sha256,
        ownership_sha256=ownership_sha256,
        captured_at=datetime.now(UTC).isoformat(timespec="microseconds"),
    ).model_dump()
    if reason is not None:
        return UnavailablePrefix(**binding, reason=reason)
    return CapturedPrefix.model_validate(binding | fields)
