"""Endpoint-specific qualification for prospective matched worker resource observations."""

from dataclasses import replace

import pytest
from conftest import IsolatedWorkspace

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import RESOURCE_METRIC_FILE
from pacd_sim.metrics.coordination import CoordinationEvidence
from pacd_sim.metrics.dispositions import EpisodeDispositions, fraction
from pacd_sim.metrics.registered import Outcome
from pacd_sim.metrics.resource_pairs import (
    ResourceRuntime,
    pair_resource_observations,
    resource_denominators,
)
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256

from .test_approval_burden import Command
from .test_paired_coordination import launch, paired_plan


@pytest.mark.scenario
@pytest.mark.parametrize("observed", [True, False])
def test_pinned_resource_pairs_keep_every_enrollment_and_independent_denominators(
    isolated_workspace: IsolatedWorkspace, command: Command, observed: bool
) -> None:
    ws = isolated_workspace
    metric = RESOURCE_METRIC_FILE if observed else "diagnostic_metrics.yaml"
    doc = paired_plan(ws, metric)
    plan = ComparisonPlan.model_validate(doc)
    path = ws.root / "paired-resources.json"
    pin = canonical_sha256(plan)
    path.write_bytes(canonical_json_bytes(plan))
    args = ["metrics", "--plan", str(path), "--plan-sha256", pin]
    initial = command(*args, "--paired-resources")["paired_coordination"][
        "worker_resource_denominators"
    ]
    assert initial["enrolled_pairs"] == 3 and all(
        d["observed_pairs"] == 0 and d["sum_independent_minus_coordinated"] is None
        for d in initial["endpoints"].values()
    )
    for row in doc["attempts"][:3]:
        launch(ws, command, path, pin, row, metric_file=metric)
    plain = command(*args)
    result = command(*args, "--paired-resources")
    view = result["paired_coordination"]
    assert result["status_counts"] == plain["status_counts"]
    assert "worker_resource_denominators" not in plain["paired_coordination"]
    assert [p["status"] for p in view["pairs"]] == [
        "matched",
        "partner_not_completed",
        "partner_not_completed",
    ]
    pair = view["pairs"][0]["worker_resources"]
    counts = view["worker_resource_denominators"]["endpoints"]
    assert counts["episode_cpu_ns"] == {
        "observed_pairs": 0,
        "unresolved_pairs": 3,
        "sum_independent_minus_coordinated": None,
    }
    if observed:
        assert pair["coordinated"]["scope"] == "shared_test_process"
        assert pair["independent"]["recorded_runtime"] == pair["coordinated"]["recorded_runtime"]
        assert counts["offered_proposals"] == {
            "observed_pairs": 1,
            "unresolved_pairs": 2,
            "sum_independent_minus_coordinated": 0,
        }
        assert pair["endpoints"]["episode_cpu_ns"]["status"] == "dedicated_workers_required"
        assert view["pairs"][1]["worker_resources"]["coordinated"]["run_id"] is not None
    else:
        assert all(
            v["status"] == "missing_resource_observation" for v in pair["endpoints"].values()
        )
    single = view["pairs"][1]["worker_resources"]
    assert single["independent"] is None and all(
        v["status"] == "partner_not_completed" for v in single["endpoints"].values()
    )
    assert command(*args, "--paired-resources") == result
    assert result["report_sha256"] == canonical_sha256(
        {k: v for k, v in result.items() if k != "report_sha256"}
    )
    command("metrics", "--plan", str(path), "--paired-resources", code=2)
    command("metrics", "--plan", str(path), "--plan-sha256", "a" * 64, "--paired-resources", code=2)


def test_runtime_and_method_qualify_only_the_measured_endpoint() -> None:
    runtime = ResourceRuntime("Linux", "3.13.15", "1" * 64)
    evidence = CoordinationEvidence("2" * 64, "3" * 64, 1, 2, runtime)

    def arm(cpu: int, peak: int | None, offers: int) -> Outcome:
        metrics: EpisodeDispositions = {
            "format": "test",
            "seed": 1,
            "config_hash": "2" * 64,
            "completion_status": "EVENT_CHAIN_COMPLETED",
            "counts": {},
            "escalation_fraction": fraction(0, 0, "test"),
            "worker_resources": {
                "condition": "matched",
                "scope": "dedicated_worker",
                "planning_budget": {"slots": 1},
                "decisions": [{"cpu_ns": cpu - 1}],
                "episode_cpu_ns": cpu,
                "peak_method": "linux_ru_maxrss_kib" if peak else "unavailable_read_error",
                "peak_resident_bytes": peak,
                "offered_proposals": offers,
                "observed_submission_opportunities": 1,
            },
        }
        return Outcome(
            "COMPLETED", "verified_completion", "run", metrics, coordination_evidence=evidence
        )

    left, right = arm(13, 100, 2), arm(10, 120, 2)
    _, good = pair_resource_observations("matched", left, right)
    assert {k: v["independent_minus_coordinated"] for k, v in good.items()} == {
        "episode_cpu_ns": -3,
        "decision_cpu_total_ns": -3,
        "peak_resident_bytes": 20,
        "offered_proposals": 0,
        "observed_submission_opportunities": 0,
    }
    _, unknown = pair_resource_observations("matched", left, arm(10, None, 2))
    assert unknown["peak_resident_bytes"]["status"] == "endpoint_unobserved"
    assert unknown["episode_cpu_ns"] == good["episode_cpu_ns"]
    changed = replace(
        right,
        coordination_evidence=replace(
            evidence, resource_runtime=ResourceRuntime("Linux", "3.13.15", "UNAVAILABLE")
        ),
    )
    _, incompatible = pair_resource_observations("matched", left, changed)
    assert incompatible["episode_cpu_ns"]["status"] == "recorded_runtime_mismatch_or_unavailable"
    assert incompatible["offered_proposals"] == good["offered_proposals"]
    for status in ("controlled_inputs_mismatch", "decision_inputs_mismatch"):
        _, blocked = pair_resource_observations(status, left, right)
        assert all(
            v == {"status": status, "independent_minus_coordinated": None} for v in blocked.values()
        )
    totals = resource_denominators([good, unknown, incompatible])
    assert totals["enrolled_pairs"] == 3
