"""Content identities observed in a single verified diagnostic snapshot."""

from typing import Annotated, Literal, cast

from pydantic import ConfigDict, Field

from pacd_sim.reproducibility.canonical import canonical_sha256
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


class EmbeddedRegistryDigests(StrictFrozenModel):
    model_config = ConfigDict(revalidate_instances="always")
    scenario_settings: Sha256Digest
    topology: Sha256Digest
    missions: Sha256Digest
    scripted_adversary_events: Sha256Digest

    @classmethod
    def from_scenario(cls, scenario: dict[str, object]) -> "EmbeddedRegistryDigests":
        """Partition the verified source fields while preserving each list's order and omissions."""
        topology = {
            "identities",
            "sessions",
            "services",
            "assets",
            "credentials",
            "dependencies",
            "availability_model",
        }
        missions = {"missions", "critical_mission_ids"}
        events = cast(list[dict[str, object]], scenario["events"])
        settings = {k: v for k, v in scenario.items() if k not in topology | missions | {"events"}}
        settings["events"] = [event for event in events if event["kind"] != "simulated_adversary"]
        return cls(
            scenario_settings=canonical_sha256(settings),
            topology=canonical_sha256({k: scenario[k] for k in topology if k in scenario}),
            missions=canonical_sha256({k: scenario[k] for k in missions if k in scenario}),
            scripted_adversary_events=canonical_sha256(
                {"events": [event for event in events if event["kind"] == "simulated_adversary"]}
            ),
        )


class ManifestRegistryIdentity(EmbeddedRegistryDigests):
    """Manifest-native component IDs and the complete source that establishes their ordering."""

    profile: Literal["embedded_scenario_v1"]
    scenario_sha256: Sha256Digest
    ordered_events_sha256: Sha256Digest

    @classmethod
    def bind(cls, scenario: dict[str, object]) -> "ManifestRegistryIdentity":
        return cls(
            **EmbeddedRegistryDigests.from_scenario(scenario).model_dump(),
            profile="embedded_scenario_v1",
            scenario_sha256=canonical_sha256(scenario),
            ordered_events_sha256=canonical_sha256(scenario["events"]),
        )


class RegistryProvenance(StrictFrozenModel):
    format: Literal["pacd-embedded-registry-provenance-v1"] = "pacd-embedded-registry-provenance-v1"
    evidence_label: Literal["NON_REPORTABLE_DIAGNOSTIC"] = "NON_REPORTABLE_DIAGNOSTIC"
    run_id: StableId
    configuration_sha256: Sha256Digest
    manifest_sha256: Sha256Digest
    code_commit: Annotated[str, Field(pattern=r"^[a-f0-9]{40}$", max_length=40)]
    scenario_sha256: Sha256Digest
    ordered_events_sha256: Sha256Digest
    registries: EmbeddedRegistryDigests
