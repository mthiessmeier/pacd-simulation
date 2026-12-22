"""Pre-arbitration input evidence for a pinned pair of verified specialist runs."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from pacd_sim.configuration import ScenarioConfig
from pacd_sim.reproducibility.canonical import (
    canonical_json_bytes,
    canonical_sha256,
    derive_component_seed,
)
from pacd_sim.reproducibility.metric_definition import MetricDefinitionIdentity

type Row = Mapping[str, object]


@dataclass(frozen=True)
class ControlledInputs:
    """Separate the common inputs from the condition-specific episode receipt."""

    common: bytes
    run_id: str
    config_sha256: str
    raw_semantic_sha256: str

    def describe(self) -> dict[str, object]:
        fields = json.loads(self.common)
        return {
            "run_id": self.run_id,
            "config_sha256": self.config_sha256,
            "raw_semantic_sha256": self.raw_semantic_sha256,
            "inputs_sha256": canonical_sha256(fields),
            "component_sha256": {key: canonical_sha256(value) for key, value in fields.items()},
            "inputs": fields,
        }


def _visible(
    rows: Sequence[Row], scenario: ScenarioConfig, seed: int
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Join replayed observations to what each role was shown, before any arbitration."""
    sources = [r for r in rows if r["event_type"] == "observation"]
    decisions = [r for r in rows if r["event_type"] == "baseline_decision"]
    events = sorted(scenario.events, key=lambda e: (e.tick, e.id))
    visible = []
    streams = []
    for ordinal, (event, row, decision) in enumerate(
        zip(events, sources, decisions, strict=True), 1
    ):
        raw = json.loads(str(row["payload_json"]))
        ballot = json.loads(str(decision["payload_json"]))
        sensor = "sensor-synthetic-diagnostic"
        namespace = f"telemetry/{sensor}/{event.id}"
        subject = row["entity_id"]
        reading = {
            "tick": event.tick + scenario.telemetry.delay_ticks,
            "subject_id": None if subject == "synthetic-unknown" else subject,
            "signal": raw["signal"],
        }
        if (
            raw["sensor_id"] != sensor
            or raw["event_id"] != event.id
            or row["tick"] != reading["tick"]
            or decision["tick"] != row["tick"]
            or subject != decision["entity_id"]
            or cast(int, row["sequence"]) >= cast(int, decision["sequence"])
            or ballot["observation_id"] != f"observation-{sensor}-{event.id}"
            or ballot["observation_sha256"] != canonical_sha256(reading)
        ):
            raise ValueError("Controlled decision differs from its verified delivery")
        visible.append(
            {
                "ordinal": ordinal,
                "fields": reading,
                "observation_sha256": ballot["observation_sha256"],
            }
        )
        streams.append(
            {
                "ordinal": ordinal,
                "namespace": namespace,
                "component_seed_hex": f"{derive_component_seed(seed, namespace):016x}",
                "measurement_tick": event.tick,
            }
        )
    return visible, streams


def controlled_inputs(
    config: Row,
    rows: Sequence[Row],
    raw_semantic_sha256: str,
    definition: MetricDefinitionIdentity | None,
) -> ControlledInputs:
    """Only the evaluator sees the reconstructed streams and scenario context."""
    scenario = ScenarioConfig.model_validate(config["scenario"])
    guard = scenario.guarded_review
    if not rows or guard is None or scenario.observation_sources is not None:
        raise ValueError("Expected governed specialist telemetry")
    seed = cast(int, rows[0]["seed"])
    visible, streams = _visible(rows, scenario, seed)
    condition = cast(Row, config["baseline_definition"])
    metric = cast(Row, config["metric_definition"])
    fields = {
        "interface": {
            "observations": condition["observations"],
            "actions": condition["actions"],
            "reading_fields": ["tick", "subject_id", "signal"],
            "guard_sha256": canonical_sha256(guard),
            "policy_sha256": canonical_sha256(config["safety_policy"]),
        },
        "visible_readings": visible,
        "sensor": {
            "id": "sensor-synthetic-diagnostic",
            "enabled": True,
            "coverage": 1.0,
            "integrity": 1.0,
            "matched_signal_mean": guard.matched_signal_mean,
            **scenario.telemetry.model_dump(mode="json"),
        },
        "exogenous": {
            "events_sha256": canonical_sha256(cast(Row, config["scenario"])["events"]),
            "seed": seed,
            "streams": streams,
        },
        "measurement": {
            "metric_input_sha256": canonical_sha256(metric),
            "schema_version": metric["schema_version"],
            "raw_event_format": metric.get("raw_event_format"),
            "dictionary": None if definition is None else definition.model_dump(mode="json"),
        },
    }
    return ControlledInputs(
        canonical_json_bytes(fields),
        str(rows[0]["run_id"]),
        canonical_sha256(config),
        raw_semantic_sha256,
    )


def input_parity(
    status: str, left: ControlledInputs | None, right: ControlledInputs | None
) -> dict[str, object]:
    """Only two eligible members with equal canonical inputs establish parity."""
    paired = left is not None and right is not None and left.common == right.common
    comparisons = None
    if left is not None and right is not None:
        a, b = json.loads(left.common), json.loads(right.common)
        comparisons = {
            key: key in a
            and key in b
            and canonical_json_bytes(a[key]) == canonical_json_bytes(b[key])
            for key in sorted(set(a) | set(b))
        }
    return {
        "format": "pacd-paired-inputs-v1",
        "stream_basis": "reconstructed_component_ids",
        "eligible": status == "matched" and paired,
        "agreement": comparisons,
        "coordinated": left.describe() if left is not None else None,
        "independent": right.describe() if right is not None else None,
    }
