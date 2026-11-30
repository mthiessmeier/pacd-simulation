"""Content identities observed in a single verified diagnostic snapshot."""

from typing import Annotated, Literal

from pydantic import Field

from pacd_sim.schema import NonemptyText, Sha256Digest, Signed64Count, StableId, StrictFrozenModel


class DefinitionIdentity(StrictFrozenModel):
    name: NonemptyText
    schema_version: Literal["1.0"]
    sha256: Sha256Digest


class RawEventDigests(StrictFrozenModel):
    jsonl_sha256: Sha256Digest
    parquet_sha256: Sha256Digest
    semantic_sha256: Sha256Digest


class SummaryDigests(StrictFrozenModel):
    csv_sha256: Sha256Digest
    parquet_sha256: Sha256Digest
    semantic_sha256: Sha256Digest


class EpisodeProvenance(StrictFrozenModel):
    """External join from run and configuration to observed definitions and physical peers."""

    format: Literal["pacd-verified-episode-provenance-v1"] = "pacd-verified-episode-provenance-v1"
    evidence_label: Literal["NON_REPORTABLE_DIAGNOSTIC"] = "NON_REPORTABLE_DIAGNOSTIC"
    run_id: StableId
    seed: Signed64Count
    configuration_hash: Sha256Digest
    code_commit: Annotated[str, Field(pattern=r"^[a-f0-9]{40}$", max_length=40)]
    scenario: DefinitionIdentity
    condition: DefinitionIdentity
    manifest_sha256: Sha256Digest
    raw_events: RawEventDigests
    episode_summary: SummaryDigests
