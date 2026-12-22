"""The producer's pinned delay census cannot survive substituted plans or retimed rows."""

import json
import runpy
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import REPO_ROOT, IsolatedWorkspace
from reproducibility.test_diagnostic_replay import _rewrite_raw_events_with_refreshed_closure

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import SENSING_EVIDENCE_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command


@pytest.mark.negative
def test_plan_substitution_and_rehashed_delivery(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    planner = runpy.run_path(str(REPO_ROOT / "docs/work_orders/passive_plan.py"))
    plan: ComparisonPlan = planner["passive_plan"](ws.repo_root)
    path = ws.root / "controls.json"
    path.write_bytes(canonical_json_bytes(plan))
    pin = ["--plan", str(path), "--plan-sha256", canonical_sha256(plan)]
    flag = "--telemetry-delay"
    first = []
    for a in plan.attempts[:2]:
        root = command(
            "diagnostic",
            "--scenario",
            str(ws.config_root / "scenarios" / (a.expected.scenario + ".yaml")),
            "--baseline",
            str(ws.config_root / "defenders/static_review.yaml"),
            "--metrics",
            str(ws.config_root / "metrics" / SENSING_EVIDENCE_FILE),
            "--seed",
            str(a.seed),
            *pin,
            "--invocation-id",
            a.invocation_id,
        )["run_dir"]
        first.append(Path(root))
    original = command("metrics", *pin, flag)
    pair = original["telemetry_delay"]["curves"][0]
    assert pair["status"] == "all_levels_observed"
    assert pair["points"][1]["change_from_nominal"]["delivered"] == -2
    nominal, delayed = (point["observed"] for point in pair["points"])
    assert delayed["due_by_tick"][2]["none_due"]
    assert not nominal["due_by_tick"][2]["none_due"]
    assert delayed["due_by_tick"][6]["quiet_delivered"] == 1
    assert delayed["due_by_tick"][8]["delivered"] == 1
    for before, after in zip(nominal["opportunities"], delayed["opportunities"], strict=True):
        for k in ("sensor_id", "event_id", "measured_tick"):
            assert before[k] == after[k]
        if after["status"] == "not_covered":
            assert before["due_tick"] is after["due_tick"] is None
        else:
            assert after["due_tick"] == before["due_tick"] + 2
        if after["status"] == "delivered":
            assert before["signal"] == after["signal"]
            assert after["delivered_tick"] == after["due_tick"]
        else:
            assert after["quiet"] is after["signal"] is after["age_ticks"] is None

    substitute = plan.model_dump(mode="json")
    substitute["attempts"][0]["cell_id"] = "other-cell"
    other = ws.root / "other.json"
    other.write_bytes(canonical_json_bytes(substitute))
    wrong = command(
        "metrics", "--plan", str(other), "--plan-sha256", canonical_sha256(substitute), flag
    )
    assert [s["status"] for s in wrong["attempts"][:2]] == ["INVALID", "INVALID"]
    assert all(p["observed"] is None for p in wrong["telemetry_delay"]["curves"][0]["points"])

    table = pq.read_table(first[1] / "raw/events.parquet")
    rows = table.to_pylist()
    row = next(
        r for r in rows if r["event_type"] == "sensor_opportunity" and r["outcome"] == "delivered"
    )
    data = json.loads(row["payload_json"])
    data["delivered_tick"] = data["measured_tick"]
    row["payload_json"] = canonical_json_bytes(data).decode()
    _rewrite_raw_events_with_refreshed_closure(first[1], rows, schema=table.schema)
    invalid = command("metrics", *pin, flag)
    assert invalid["attempts"][1]["status"] == "INVALID"
    points = invalid["telemetry_delay"]["curves"][0]["points"]
    assert points[0]["observed"] == nominal and points[1]["observed"] is None
    assert all(p["change_from_nominal"] is None for p in points)
