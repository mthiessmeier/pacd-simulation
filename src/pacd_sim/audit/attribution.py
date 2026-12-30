"""Controlled logical producers of diagnostic audit records, relative to pacd_sim."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal

type SourceModule = Literal[
    "harness.run",
    "telemetry.generator",
    "telemetry.sources",
    "evidence.normalize",
    "state.snapshot",
    "hypotheses.update",
    "defenders.baselines.static",
    "polymorphism.sensing",
    "polymorphism.selection",
    "harness.matched_review",
    "defenders.pacd.corroboration",
    "governance.governor",
    "oversight.guarded",
    "execution.broker",
    "execution.verification",
    "environment.availability",
    "environment.model",
    "defenders.baselines.playbook",
]

EVENT_SOURCES: Final[Mapping[str, tuple[SourceModule, ...]]] = MappingProxyType(
    {
        "run_started": ("harness.run",),
        "observation": ("telemetry.generator",),
        "sensor_opportunity": ("telemetry.sources",),
        "evidence": ("evidence.normalize",),
        "state_update": ("state.snapshot",),
        "hypothesis": ("hypotheses.update",),
        "baseline_decision": (
            "defenders.baselines.static",
            "polymorphism.sensing",
            "polymorphism.selection",
            "harness.matched_review",
            "defenders.baselines.playbook",
        ),
        "defender_decision": ("defenders.pacd.corroboration",),
        "candidate_action": ("harness.run",),
        "safety_decision": ("governance.governor",),
        "guarded_review": ("oversight.guarded",),
        "simulated_execution": ("execution.broker",),
        "verification": ("execution.verification", "harness.run"),
        "mission_effect": ("environment.availability",),
        "external_service_change": ("environment.model",),
        "external_credential_change": ("environment.model",),
        "audit": ("harness.run",),
        "manifest": ("harness.run",),
    }
)
