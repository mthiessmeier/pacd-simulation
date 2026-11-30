"""Versioned joins to observed condition, scenario and summary files after receipt verification."""

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest
from conftest import IsolatedWorkspace

from pacd_sim.constants import ATTRIBUTED_METRIC_FILE, DEFAULT_METRIC_FILE, PROVENANCE_METRIC_FILE
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.manifest import semantic_events_hash, semantic_summary_hash
from pacd_sim.reproducibility.reportable import git_commit

from .test_approval_burden import Command
from .test_comparison_plan import example


@pytest.mark.scenario
@pytest.mark.parametrize(
    "metrics", [DEFAULT_METRIC_FILE, PROVENANCE_METRIC_FILE, ATTRIBUTED_METRIC_FILE]
)
def test_observed_join_identifies_all_physical_peers(
    isolated_workspace: IsolatedWorkspace, command: Command, metrics: str
) -> None:
    ws = isolated_workspace
    result = command("diagnostic", "--metrics", str(ws.config_root / "metrics" / metrics))
    run = Path(result["run_dir"])
    assert "episode_provenance" not in command("verify", str(run))
    report = command("verify", str(run), "--show-episode-provenance")
    join = report["episode_provenance"]
    cfg = json.loads((run / "canonical_config.json").read_bytes())
    assert join["format"] == "pacd-verified-episode-provenance-v1"
    assert join["run_id"] == run.name and join["seed"] == result["seed"]
    assert join["code_commit"] == git_commit(ws.repo_root)
    assert (
        join["manifest_sha256"] == hashlib.sha256((run / "manifest.json").read_bytes()).hexdigest()
    )
    assert (
        join["configuration_hash"]
        == hashlib.sha256((run / "canonical_config.json").read_bytes()).hexdigest()
    )
    for role, component in (("scenario", "scenario"), ("condition", "baseline_definition")):
        data = cfg[component]
        wire = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        assert join[role] == {
            "name": data["name"],
            "schema_version": data["schema_version"],
            "sha256": hashlib.sha256(wire).hexdigest(),
        }
    for field, stem, extensions in (
        ("raw_events", "raw/events", ("jsonl", "parquet")),
        ("episode_summary", "derived/episode_summary", ("csv", "parquet")),
    ):
        for ext in extensions:
            assert (
                join[field][ext + "_sha256"]
                == hashlib.sha256((run / (stem + "." + ext)).read_bytes()).hexdigest()
            )
    raw = pq.read_table(run / "raw/events.parquet").to_pylist()
    assert all(
        (r["run_id"], r["config_hash"]) == (join["run_id"], join["configuration_hash"]) for r in raw
    )
    assert (
        join["raw_events"]["semantic_sha256"]
        == semantic_events_hash(raw)
        == semantic_events_hash(
            [json.loads(line) for line in (run / "raw/events.jsonl").read_bytes().splitlines()]
        )
    )
    assert join["episode_summary"]["semantic_sha256"] == semantic_summary_hash(
        run / "derived/episode_summary.parquet"
    )
    receipt = Path(result["receipt_path"])
    data = json.loads(receipt.read_bytes())
    assert "evidence_package_digest" in data
    receipt.write_bytes(canonical_json_bytes(data | {"evidence_package_digest": "1" * 64}))
    failed = command("verify", str(run), "--show-episode-provenance", code=1)
    assert failed["semantic_content_valid"] and not failed["execution_identity_assured"]
    assert "episode_provenance" not in failed


@pytest.mark.scenario
@pytest.mark.parametrize(
    ("option", "alternate"),
    [
        ("scenarios", "diagnostic_limitations_identity.yaml"),
        ("defenders", "static_review.yaml"),
    ],
)
def test_versioned_observed_join_cannot_fill_another_cell(
    isolated_workspace: IsolatedWorkspace, command: Command, option: str, alternate: str
) -> None:
    ws = isolated_workspace
    doc = example(ws)
    path = ws.root / "plan.json"
    path.write_bytes(canonical_json_bytes(doc))
    plan = ["--plan", str(path), "--plan-sha256", canonical_sha256(doc)]
    wrong = [
        "--scenario" if option == "scenarios" else "--baseline",
        str(ws.config_root / option / alternate),
    ]
    alternate_run = command("diagnostic", *wrong)
    foreign = command("verify", alternate_run["run_dir"], "--show-episode-provenance")[
        "episode_provenance"
    ]
    attempt = doc["attempts"][0]
    selection = ["--invocation-id", attempt["invocation_id"]]
    command("diagnostic", *plan, *selection, *wrong, code=2)
    assert command("metrics", *plan)["observed_counts"] is None
    correct = command("diagnostic", *plan, *selection)
    observed = command("verify", correct["run_dir"], "--show-episode-provenance")[
        "episode_provenance"
    ]
    entry = command("metrics", *plan)["attempts"][0]
    assert entry["status"] == "COMPLETED" and entry["observed"] == attempt["expected"]
    for role in ("scenario", "condition"):
        assert entry["observed"][role] == observed[role]["name"]
    differing = "scenario" if option == "scenarios" else "condition"
    assert (
        observed["seed"] == foreign["seed"]
        and observed[differing]["sha256"] != foreign[differing]["sha256"]
    )
    assert (
        entry["observed"]["config_sha256"]
        == observed["configuration_hash"]
        != foreign["configuration_hash"]
    )
