"""Reconstruct both native benign control dimensions from either original raw peer."""

import csv
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.audit.writer import AuditWriter
from pacd_sim.constants import CONTROL_METRIC_FILE
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.metrics.control_responses import CONTROL_GROUPS, validate_control_partitions
from pacd_sim.metrics.summarize import (
    CONTROL_SUMMARY_SCHEMA,
    summarize_raw_events,
    summary_from_raw_table,
)
from pacd_sim.reproducibility.canonical import canonical_json, canonical_sha256
from pacd_sim.reproducibility.manifest import semantic_summary_hash

from .test_approval_burden import Command


@pytest.mark.reproducibility
@pytest.mark.parametrize(
    ("scenario", "baseline", "expected_cases", "adverse"),
    [
        ("diagnostic_guarded_benign.yaml", "review_coordinated.yaml", 4, 1),
        ("diagnostic_identity_smoke.yaml", "diagnostic_baseline.yaml", 1, 0),
    ],
)
def test_native_case_partitions_and_original_inventory(
    isolated_workspace: IsolatedWorkspace,
    command: Command,
    scenario: str,
    baseline: str,
    expected_cases: int,
    adverse: int,
) -> None:
    ws = isolated_workspace
    run = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / scenario),
            "--baseline",
            str(ws.config_root / "defenders" / baseline),
            "--metrics",
            str(ws.config_root / "metrics" / CONTROL_METRIC_FILE),
            "--seed",
            "424242",
        )["run_dir"]
    )
    assert command("verify", str(run))["valid"]
    view = command("metrics", str(run), "--control-responses")["metrics"]["control_responses"]
    raw = pq.read_table(run / "raw/events.parquet")
    lines = [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
    assert lines == raw.to_pylist()
    summary = pq.read_table(run / "derived/episode_summary.parquet")
    assert summary.schema.equals(CONTROL_SUMMARY_SCHEMA, check_metadata=True)
    (row,) = summary.to_pylist()
    assert row == summary_from_raw_table(pa.Table.from_pylist(lines, schema=raw.schema))
    assert row["benign_case_count"] == len(view["cases"]) == expected_cases
    assert len(json.loads(row["benign_response_interrupted_indices"])) == adverse
    for dimension, group in CONTROL_GROUPS.items():
        for value, name in group.items():
            assert json.loads(row[name]) == [
                i for i, c in enumerate(view["cases"]) if c[dimension] == value
            ]
    payload = json.loads(lines[-1]["payload_json"])
    script = payload["evaluator_scenario"]
    assert canonical_sha256(script) == lines[0]["scenario_id"]
    assert [e["id"] for e in script["events"] if e["kind"] == "benign_administrative"] == [
        c["event_id"] for c in view["cases"]
    ]
    assert all("evaluator_scenario" not in json.loads(r["payload_json"]) for r in lines[:-1])
    if expected_cases == 4:
        observed = [i for i, r in enumerate(lines) if r["event_type"] == "observation"]
        first, third = observed[0], observed[2]

        def altered_payload(i: int, field: str, value: object) -> list[dict[str, Any]]:
            changed = deepcopy(lines)
            item = json.loads(changed[i]["payload_json"])
            item[field] = value
            changed[i]["payload_json"] = canonical_json(item)
            return changed

        wrong_subject = deepcopy(lines)
        wrong_subject[third + 3]["entity_id"] = "foreign"
        wrong_events = deepcopy(lines)
        one, three = (json.loads(lines[i]["payload_json"]) for i in (first, third))
        one["event_id"], three["event_id"] = three["event_id"], one["event_id"]
        for index, edited in ((first, one), (third, three)):
            wrong_events[index]["payload_json"] = canonical_json(edited)
        for bad in (
            wrong_events,
            wrong_subject,
            altered_payload(
                third, "event_id", json.loads(lines[first]["payload_json"])["event_id"]
            ),
            altered_payload(third, "event_kind", "unrelated"),
            altered_payload(
                third + 1,
                "evidence_id",
                json.loads(lines[first + 1]["payload_json"])["evidence_id"],
            ),
            altered_payload(
                third + 4,
                "observation_id",
                json.loads(lines[first + 4]["payload_json"])["observation_id"],
            ),
            altered_payload(third + 4, "observation_sha256", "0" * 64),
            altered_payload(third + 4, "evaluator_scenario", script),
        ):
            with pytest.raises(ValueError):
                summary_from_raw_table(pa.Table.from_pylist(bad, schema=raw.schema))
        effect = next(i for i, r in enumerate(lines) if r["outcome"] == "mission_effect")
        continuity = json.loads(lines[effect]["payload_json"])["mission_continuity"]
        for key, value in (
            ("state_after_digest", "0" * 64),
            ("stage", "rollback"),
            ("mission_continuity", continuity | {"interrupted_mission_count": 0}),
            ("mission_continuity", continuity | {"interrupted_mission_count": True}),
        ):
            with pytest.raises(ValueError):
                summary_from_raw_table(
                    pa.Table.from_pylist(altered_payload(effect, key, value), schema=raw.schema)
                )
    csv_path = run / "derived/episode_summary.csv"
    with csv_path.open(encoding="utf8", newline="") as stream:
        (csv_row,) = csv.DictReader(stream)
    assert csv_row == {k: str(v) for k, v in row.items()}
    assert (
        semantic_summary_hash(csv_path)
        == semantic_summary_hash(summary.to_pylist())
        == row["summary_semantic_hash"]
    )
    rebuilt = ws.root / "var/tmp/rebuilt-controls"
    summarize_raw_events(run / "raw/events.parquet", rebuilt, workspace_root=ws.root)
    for name in ("episode_summary.csv", "episode_summary.parquet"):
        assert (rebuilt / name).read_bytes() == (run / "derived" / name).read_bytes()
    script["events"][0]["id"] = "foreign"
    lines[-1]["payload_json"] = canonical_json(payload)
    with pytest.raises(ValueError, match="original scenario identity"):
        summary_from_raw_table(pa.Table.from_pylist(lines, schema=raw.schema))
    for invalid in ("[false]", "[0,0]", "[100]", "[0, 1]", "[]"):
        wrong = dict(row, benign_classification_satisfied_indices=invalid)
        with pytest.raises(ValueError):
            validate_control_partitions(wrong, expected_cases)


def test_bounded_native_ordinals_handle_zero_and_full_governed_inventory() -> None:
    for count in (0, 100):
        row = {name: "[]" for group in CONTROL_GROUPS.values() for name in group.values()}
        for group in CONTROL_GROUPS.values():
            row[next(iter(group.values()))] = canonical_json(list(range(count)))
        validate_control_partitions(row, count)
        if count:
            row["benign_response_unassessed_indices"] = "[99]"
            with pytest.raises(ValueError, match="partition"):
                validate_control_partitions(row, count)


@pytest.mark.parametrize(
    ("scenario", "count"),
    [("diagnostic_guarded_adverse.yaml", 0), ("diagnostic_sensor_outage.yaml", 3)],
)
def test_empty_and_passive_inventory_retains_unassessed_cases(
    isolated_workspace: IsolatedWorkspace, command: Command, scenario: str, count: int
) -> None:
    ws = isolated_workspace
    root = Path(
        command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / scenario),
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
            "--metrics",
            str(ws.config_root / "metrics" / CONTROL_METRIC_FILE),
        )["run_dir"]
    )
    row = summary_from_raw_table(pq.read_table(root / "raw/events.parquet"))
    assert command("verify", str(root))["valid"] and row["benign_case_count"] == count
    assert json.loads(str(row["benign_classification_unassessed_indices"])) == list(range(count))
    view = command("metrics", str(root), "--control-responses")["metrics"]["control_responses"]
    assert json.loads(str(row["benign_response_unassessed_indices"])) == [
        i for i, c in enumerate(view["cases"]) if c["response_status"] == "unassessed"
    ]


def test_parent_refuses_internally_consistent_foreign_case_inventory(
    isolated_workspace: IsolatedWorkspace, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = isolated_workspace
    scenario = ws.config_root / "scenarios/diagnostic_guarded_benign.yaml"
    foreign = deepcopy(load_yaml_config(scenario))
    events = foreign["events"]
    assert isinstance(events, list)
    foreign["events"] = list(reversed(events))
    init = AuditWriter.__init__
    emit = AuditWriter.emit

    def change_binding(self: AuditWriter, *args: Any, **kwargs: Any) -> None:
        kwargs["definition_binding"] = kwargs["definition_binding"].model_copy(
            update={"scenario_id": canonical_sha256(foreign)}
        )
        init(self, *args, **kwargs)

    def change_declaration(self: AuditWriter, event_type: str, **kwargs: Any) -> dict[str, object]:
        if event_type == "manifest":
            kwargs["payload"] = {**kwargs["payload"], "evaluator_scenario": foreign}
        return emit(self, event_type, **kwargs)

    monkeypatch.setattr(AuditWriter, "__init__", change_binding)
    monkeypatch.setattr(AuditWriter, "emit", change_declaration)
    invocation = "de" * 16
    command(
        "diagnostic",
        "--scenario",
        str(scenario),
        "--baseline",
        str(ws.config_root / "defenders/static_review.yaml"),
        "--metrics",
        str(ws.config_root / "metrics" / CONTROL_METRIC_FILE),
        "--invocation-id",
        invocation,
        code=1,
    )
    (run,) = ws.output_root.glob("*-" + invocation)
    assert (run / "derived/episode_summary.parquet").is_file()
    summary = summary_from_raw_table(pq.read_table(run / "raw/events.parquet"))
    assert summary["scenario_id"] == canonical_sha256(foreign)
    assert not (ws.root / "var/receipts" / (invocation + ".json")).exists()
    assert not command("verify", str(run), code=1)["valid"]
