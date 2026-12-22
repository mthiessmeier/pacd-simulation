"""Immutable bootstrap constants."""

from types import MappingProxyType
from typing import Final, Literal, NamedTuple

EVIDENCE_LABEL: Final = "NON_REPORTABLE_DIAGNOSTIC"
SCHEMA_VERSION: Final = "1.0"
DEFAULT_PROTOCOL_VERSION: Final = "BOOTSTRAP_DRAFT_v1"
DEFAULT_SCENARIO_FILE: Final = "diagnostic_identity_smoke.yaml"
DEFAULT_SEED_FILE: Final = "diagnostic_seeds.json"
DEVELOPMENT_SEED_FILES: Final = MappingProxyType(
    {
        "diagnostic_debug_seeds.json": "development",
        "diagnostic_calibration_seeds.json": "calibration",
    }
)
DEFAULT_BASELINE_FILE: Final = "diagnostic_baseline.yaml"
DEFAULT_METRIC_FILE: Final = "diagnostic_metrics.yaml"
PROVENANCE_METRIC_FILE: Final = "diagnostic_event_provenance.yaml"
ATTRIBUTED_METRIC_FILE: Final = "diagnostic_attributed_events.yaml"
RESOURCE_METRIC_FILE: Final = "diagnostic_worker_resources.yaml"
CHARTER_METRIC_FILE: Final = "diagnostic_draft_charter.yaml"
DICTIONARY_METRIC_FILE: Final = "diagnostic_draft_dictionary.yaml"
DEFINITION_EVENT_FILE: Final = "diagnostic_definition_events.yaml"
EPISODE_SUMMARY_FILE: Final = "diagnostic_episode_identity.yaml"
ACCOUNTING_METRIC_FILE: Final = "diagnostic_episode_accounting.yaml"
OCCURRENCE_METRIC_FILE: Final = "diagnostic_episode_occurrence.yaml"
EXECUTION_METRIC_FILE: Final = "diagnostic_execution_outcomes.yaml"
CONTROL_METRIC_FILE: Final = "diagnostic_control_responses.yaml"
BURDEN_METRIC_FILE: Final = "diagnostic_episode_burden.yaml"
SENSING_EVIDENCE_FILE: Final = "diagnostic_sensing_evidence.yaml"
SENSING_EVIDENCE_FIELD_BYTES: Final = 4096
CALIBRATION_METRIC_FILE: Final = "diagnostic_episode_calibration.yaml"
MODEL_ERROR_METRIC_FILE: Final = "diagnostic_mission_model_error.yaml"
PROCESS_METRIC_FILE: Final = "diagnostic_process_burden.yaml"
MISSION_METRIC_FILE: Final = "diagnostic_episode_mission.yaml"
CALIBRATION_FIELD_BYTES: Final = 32768
PROCESS_FIELD_BYTES: Final = 4096
MISSION_FIELD_BYTES: Final = 32768
REGISTRY_METRIC_FILE: Final = "diagnostic_embedded_registries.yaml"
MODE_METRIC_FILE: Final = "diagnostic_comparison_contracts.yaml"
SCOPE_METRIC_FILE: Final = "diagnostic_fixture_scope.yaml"
type RawEventFormat = Literal[
    "provenance_v1",
    "attributed_v1",
    "definition_ids_v1",
    "episode_ids_v1",
    "episode_accounting_v1",
    "episode_occurrence_v1",
    "episode_execution_v1",
    "episode_controls_v1",
    "episode_burden_v1",
    "episode_mission_v1",
    "episode_process_v1",
    "episode_calibration_v1",
    "episode_sensing_evidence_v1",
]
DEFINITION_EVENT_FORMATS: Final = (
    "definition_ids_v1",
    "episode_ids_v1",
    "episode_accounting_v1",
    "episode_occurrence_v1",
    "episode_execution_v1",
    "episode_controls_v1",
    "episode_burden_v1",
    "episode_mission_v1",
    "episode_process_v1",
    "episode_calibration_v1",
    "episode_sensing_evidence_v1",
)
METRIC_EVENT_FORMATS: Final = MappingProxyType(
    {
        PROVENANCE_METRIC_FILE: "provenance_v1",
        ATTRIBUTED_METRIC_FILE: "attributed_v1",
        RESOURCE_METRIC_FILE: "attributed_v1",
        CHARTER_METRIC_FILE: "attributed_v1",
        DICTIONARY_METRIC_FILE: "attributed_v1",
        DEFINITION_EVENT_FILE: "definition_ids_v1",
        EPISODE_SUMMARY_FILE: "episode_ids_v1",
        ACCOUNTING_METRIC_FILE: "episode_accounting_v1",
        OCCURRENCE_METRIC_FILE: "episode_occurrence_v1",
        REGISTRY_METRIC_FILE: "episode_ids_v1",
        MODE_METRIC_FILE: "episode_ids_v1",
        SCOPE_METRIC_FILE: "episode_ids_v1",
        EXECUTION_METRIC_FILE: "episode_execution_v1",
        CONTROL_METRIC_FILE: "episode_controls_v1",
        BURDEN_METRIC_FILE: "episode_burden_v1",
        MISSION_METRIC_FILE: "episode_mission_v1",
        MODEL_ERROR_METRIC_FILE: "episode_mission_v1",
        PROCESS_METRIC_FILE: "episode_process_v1",
        CALIBRATION_METRIC_FILE: "episode_calibration_v1",
        SENSING_EVIDENCE_FILE: "episode_sensing_evidence_v1",
    }
)
SENSING_POLICY_FILE: Final = "diagnostic_sensing.yaml"
SELECTION_BASELINE_FILES: Final = ("sensing_contextual.yaml", "sensing_scheduled.yaml")
VARIATION_BASELINE_FILES: Final = (
    "sensing_fixed.yaml",
    "sensing_adaptive.yaml",
    "sensing_disabled.yaml",
)
SENSING_BASELINE_FILES: Final = (*VARIATION_BASELINE_FILES, *SELECTION_BASELINE_FILES)
WEAK_NEED_FILES: Final = (
    "diagnostic_sensing_transparent.yaml",
    "diagnostic_sensing_redundant.yaml",
)
SENSING_V1_SCENARIO_FILES: Final = (
    "diagnostic_sensing_nominal.yaml",
    "diagnostic_sensing_costly.yaml",
    "diagnostic_sensing_delayed.yaml",
)
REVIEW_BRIEF_SENSING_FILE: Final = "diagnostic_review_brief_sensing.yaml"
REVIEW_BRIEF_ISOLATION_FILE: Final = "diagnostic_review_brief_isolation.yaml"
PROFILE_BELIEFS_FILE: Final = "diagnostic_sensing_beliefs.yaml"
PROFILE_DECAY_FILE: Final = "diagnostic_sensing_decay.yaml"
SENSING_SCENARIO_FILES: Final = (
    *SENSING_V1_SCENARIO_FILES,
    REVIEW_BRIEF_SENSING_FILE,
    PROFILE_BELIEFS_FILE,
    PROFILE_DECAY_FILE,
    *WEAK_NEED_FILES,
)
MATCHED_REVIEW_FILES: Final = ("review_coordinated.yaml", "review_independent.yaml")
MATCHED_REVIEW_NAMES: Final = ("review_coordinated_v1", "review_independent_v1")
MATCHED_SUBMISSION_ORDINAL: Final = 3
DIAGNOSTIC_COMPROMISE_THRESHOLD: Final = 0.5
PLAYBOOK_BASELINE_FILE: Final = "fixed_playbook.yaml"
PLAYBOOK_FILES: Final = (
    "diagnostic_playbook_trigger.yaml",
    "diagnostic_playbook_gap.yaml",
    "diagnostic_playbook_denied.yaml",
)
DIAGNOSTIC_BASELINE_FILES: Final = (
    DEFAULT_BASELINE_FILE,
    "static_review.yaml",
    "pacd_corroborated_review.yaml",
    *SENSING_BASELINE_FILES,
    *MATCHED_REVIEW_FILES,
    PLAYBOOK_BASELINE_FILE,
)
GUARDED_SCENARIO_FILES: Final = (
    "diagnostic_guarded_benign.yaml",
    "diagnostic_guarded_adverse.yaml",
)
SINGLE_REVIEW_FILES: Final = (
    "diagnostic_single_adverse.yaml",
    "diagnostic_single_benign.yaml",
)
OVERSIGHT_BASELINE_FILE: Final = "pacd_corroborated_review.yaml"
OVERSIGHT_FILES: Final = (
    "diagnostic_oversight_approve_zero.yaml",
    "diagnostic_oversight_approve_normal.yaml",
    "diagnostic_oversight_approve_long.yaml",
    "diagnostic_oversight_deny_zero.yaml",
    "diagnostic_oversight_deny_normal.yaml",
)
MISSION_WEIGHT_SCENARIO_FILES: Final = (
    "diagnostic_mission_core_high.yaml",
    "diagnostic_mission_core_low.yaml",
)
REVIEW_CONTENTION_FILE: Final = "diagnostic_review_contention.yaml"
REVIEW_BURDEN_FILE: Final = "diagnostic_review_burden.yaml"
REVIEW_OVERRIDE_FILES: Final = (
    "diagnostic_review_override_retain.yaml",
    "diagnostic_review_override_veto.yaml",
)
MISSION_RECOVERY_ROLLBACK_FILE: Final = "diagnostic_mission_recovery_rollback.yaml"
REFUSED_ROLLBACK: Final = "diagnostic_mission_recovery_refusal"
REFUSED_ROLLBACK_FILE: Final = f"{REFUSED_ROLLBACK}.yaml"
# Canonical tuple of the named scenario, diagnostic safety policy and static review.
REFUSED_ROLLBACK_INPUTS: Final = "27200b60fb5a20cb21a5f0273e96ff484a14063976384e2c371e85e0750b5cb3"
POLICY_UNAVAILABLE: Final = "diagnostic_policy_unavailable"
POLICY_UNAVAILABLE_FILE: Final = f"{POLICY_UNAVAILABLE}.yaml"
DUPLICATE_AUTHORIZATION: Final = "diagnostic_duplicate_authorization"
DUPLICATE_AUTHORIZATION_FILE: Final = f"{DUPLICATE_AUTHORIZATION}.yaml"
STALE_AUTHORIZATION: Final = "diagnostic_stale_authorization"
STALE_AUTHORIZATION_FILE: Final = f"{STALE_AUTHORIZATION}.yaml"

type PermitChallenge = Literal["duplicate", "stale"]


class FailedReviewControl(NamedTuple):
    label: str
    inputs_sha256: str
    terminal_outcomes: tuple[str, str]
    permit_challenge: PermitChallenge | None = None


# Pin the ordered scenario, safety policy and static review inputs for each control.
FAILED_REVIEW_CONTROLS: Final = MappingProxyType(
    {
        REFUSED_ROLLBACK: FailedReviewControl(
            "Rollback refusal", REFUSED_ROLLBACK_INPUTS, ("rollback_failed", "mission_effect")
        ),
        POLICY_UNAVAILABLE: FailedReviewControl(
            "Policy unavailability",
            "3429d78fcb3fc65abb417a221ccb19454ec13a4f7d3246dbb491a1eba7e7706b",
            ("approved", "authorization_failed"),
        ),
        DUPLICATE_AUTHORIZATION: FailedReviewControl(
            "Duplicate authorization",
            "01ba637ba9c439648826dea18f076bd818891463625e5f903f6f41de10648f94",
            ("mission_effect", "permit_refused"),
            "duplicate",
        ),
        STALE_AUTHORIZATION: FailedReviewControl(
            "Stale authorization",
            "ee2cf7a03430f5f79fe636b5baab36857bf98333325acf1de0fd19f96d11d8a4",
            ("authorization_held", "permit_refused"),
            "stale",
        ),
    }
)
CRITICAL_OUTAGE_FILES: Final = (
    "diagnostic_critical_outage_a.yaml",
    "diagnostic_critical_outage_b.yaml",
)
ENTERPRISE_POPULATION_FILES: Final = (
    "diagnostic_enterprise_30.yaml",
    "diagnostic_enterprise_100.yaml",
)
ASSET_CREDENTIAL_SCENARIO_FILES: Final = (
    "diagnostic_dependency_nominal.yaml",
    "diagnostic_dependency_asset_down.yaml",
    "diagnostic_dependency_credential_inactive.yaml",
)
SERVICE_TOPOLOGY_FILES: Final = (
    "diagnostic_service_topology_nominal.yaml",
    "diagnostic_service_topology_saas_down.yaml",
    "diagnostic_service_topology_cloud_down.yaml",
)
COLLATERAL_DENIED_FILE: Final = "diagnostic_collateral_review_denied.yaml"
LIMITATIONS_IDENTITY_FILE: Final = "diagnostic_limitations_identity.yaml"
LIMITATIONS_MISSION_FILE: Final = "diagnostic_limitations_mission.yaml"
SERVICE_INTERRUPTION_FILE: Final = "diagnostic_service_interruptions.yaml"
STALE_SERVICE_REVIEW_FILE: Final = "diagnostic_service_interruptions_stale.yaml"
CREDENTIAL_LIFECYCLE_FILE: Final = "diagnostic_credential_lifecycle.yaml"
NONREVERSIBLE_REFUSAL_FILE: Final = "diagnostic_nonreversible_refusal.yaml"


type SourceFault = Literal["invert_signal_v1", "failed_integrity_v1"]


class PassiveDose(NamedTuple):
    """One bounded change to the fully delivered, zero-latency reference."""

    delay_ticks: int = 0
    delivery_probability: float = 1.0
    noise_standard_deviation: float = 0.0
    identity_fault: SourceFault | None = None


PASSIVE_QUALITY: Final = MappingProxyType(
    {
        "diagnostic_sensor_clear": PassiveDose(),
        "diagnostic_sensor_boundary": PassiveDose(delay_ticks=3),
        "diagnostic_sensor_late": PassiveDose(delay_ticks=4),
        "diagnostic_sensor_lossy": PassiveDose(delivery_probability=0.5),
        "diagnostic_sensor_blackout": PassiveDose(delivery_probability=0.0),
        "diagnostic_sensor_noisy": PassiveDose(noise_standard_deviation=0.2),
        "diagnostic_sensor_inverted": PassiveDose(identity_fault="invert_signal_v1"),
        "diagnostic_sensor_untrusted": PassiveDose(identity_fault="failed_integrity_v1"),
    }
)
PASSIVE_SOURCE_FILES: Final = (
    "diagnostic_sensor_fabric.yaml",
    "diagnostic_sensor_outage.yaml",
    "diagnostic_sensor_half_delivery.yaml",
    "diagnostic_sensor_delayed.yaml",
    "diagnostic_sensor_half_delayed.yaml",
    *(f"{name}.yaml" for name in PASSIVE_QUALITY),
)
# Verifiers search producer checkouts in this order. Append new scenarios at the end.
DIAGNOSTIC_SCENARIO_FILES: Final = (
    DEFAULT_SCENARIO_FILE,
    "diagnostic_maintenance_window.yaml",
    "diagnostic_repeated_readings.yaml",
    *GUARDED_SCENARIO_FILES,
    *SENSING_V1_SCENARIO_FILES,
    *MISSION_WEIGHT_SCENARIO_FILES,
    REVIEW_CONTENTION_FILE,
    REVIEW_BRIEF_ISOLATION_FILE,
    REVIEW_BRIEF_SENSING_FILE,
    REVIEW_BURDEN_FILE,
    *REVIEW_OVERRIDE_FILES,
    MISSION_RECOVERY_ROLLBACK_FILE,
    *CRITICAL_OUTAGE_FILES,
    *ENTERPRISE_POPULATION_FILES,
    *ASSET_CREDENTIAL_SCENARIO_FILES,
    *SERVICE_TOPOLOGY_FILES,
    COLLATERAL_DENIED_FILE,
    PROFILE_BELIEFS_FILE,
    PROFILE_DECAY_FILE,
    LIMITATIONS_IDENTITY_FILE,
    LIMITATIONS_MISSION_FILE,
    SERVICE_INTERRUPTION_FILE,
    STALE_SERVICE_REVIEW_FILE,
    *PASSIVE_SOURCE_FILES[:3],
    CREDENTIAL_LIFECYCLE_FILE,
    *PASSIVE_SOURCE_FILES[3:],
    NONREVERSIBLE_REFUSAL_FILE,
    REFUSED_ROLLBACK_FILE,
    POLICY_UNAVAILABLE_FILE,
    DUPLICATE_AUTHORIZATION_FILE,
    STALE_AUTHORIZATION_FILE,
    *SINGLE_REVIEW_FILES,
    *WEAK_NEED_FILES,
    *OVERSIGHT_FILES,
    *PLAYBOOK_FILES,
)


def policy_file_for_scenario(scenario_file: str) -> str:
    if scenario_file in SENSING_SCENARIO_FILES:
        return SENSING_POLICY_FILE
    return "diagnostic_safety.yaml"


def diagnostic_pair_supported(scenario_file: str, defender_file: str) -> bool:
    if scenario_file in PLAYBOOK_FILES:
        return defender_file in {"static_review.yaml", PLAYBOOK_BASELINE_FILE}
    if defender_file == PLAYBOOK_BASELINE_FILE:
        return scenario_file == "diagnostic_guarded_benign.yaml"
    if scenario_file in OVERSIGHT_FILES:
        return defender_file == OVERSIGHT_BASELINE_FILE
    if scenario_file in PASSIVE_SOURCE_FILES:
        return defender_file == "static_review.yaml"
    if scenario_file in (
        SERVICE_INTERRUPTION_FILE,
        STALE_SERVICE_REVIEW_FILE,
        CREDENTIAL_LIFECYCLE_FILE,
        *SINGLE_REVIEW_FILES,
    ):
        return defender_file in {"static_review.yaml", "pacd_corroborated_review.yaml"}
    if scenario_file in (LIMITATIONS_IDENTITY_FILE, NONREVERSIBLE_REFUSAL_FILE):
        return defender_file == DEFAULT_BASELINE_FILE
    if scenario_file in (
        LIMITATIONS_MISSION_FILE,
        REFUSED_ROLLBACK_FILE,
        POLICY_UNAVAILABLE_FILE,
        DUPLICATE_AUTHORIZATION_FILE,
        STALE_AUTHORIZATION_FILE,
    ):
        return defender_file == "static_review.yaml"
    if (
        scenario_file not in DIAGNOSTIC_SCENARIO_FILES
        or defender_file not in DIAGNOSTIC_BASELINE_FILES
    ):
        return False
    if (scenario_file in SENSING_SCENARIO_FILES) != (defender_file in SENSING_BASELINE_FILES):
        return False
    if defender_file in MATCHED_REVIEW_FILES:
        return scenario_file in GUARDED_SCENARIO_FILES
    if scenario_file in WEAK_NEED_FILES:
        return defender_file in VARIATION_BASELINE_FILES
    if scenario_file == "diagnostic_sensing_delayed.yaml":
        return defender_file in SELECTION_BASELINE_FILES
    if defender_file == DEFAULT_BASELINE_FILE:
        return scenario_file not in (
            *GUARDED_SCENARIO_FILES,
            *MISSION_WEIGHT_SCENARIO_FILES,
            REVIEW_CONTENTION_FILE,
            REVIEW_BRIEF_ISOLATION_FILE,
            REVIEW_BURDEN_FILE,
            *REVIEW_OVERRIDE_FILES,
            MISSION_RECOVERY_ROLLBACK_FILE,
            *CRITICAL_OUTAGE_FILES,
            *ENTERPRISE_POPULATION_FILES,
            *ASSET_CREDENTIAL_SCENARIO_FILES,
            *SERVICE_TOPOLOGY_FILES,
            COLLATERAL_DENIED_FILE,
        )
    return True
