"""Print a prospective controlled plan and pin without launching any episodes."""

import argparse
import json
from pathlib import Path
from uuid import uuid4

from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import PASSIVE_QUALITY, SENSING_EVIDENCE_FILE
from pacd_sim.harness.run import load_yaml_config, validate_diagnostic_configuration_files
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit, git_is_dirty


def passive_plan(
    repo: Path, *, include_half: bool = False, quality: bool = False
) -> ComparisonPlan:
    """Enroll both development seeds and one repeat under its own invocation."""
    if quality and include_half:
        raise ValueError("Use separate plans for quality controls and half-delivery delays")
    head = git_commit(repo)
    if git_is_dirty(repo):
        raise ValueError("Enroll a clean, committed checkout")
    expected = {}
    names = ["diagnostic_sensor_fabric", "diagnostic_sensor_delayed"]
    if quality:
        names = list(PASSIVE_QUALITY)
    if include_half:
        names.extend(["diagnostic_sensor_half_delivery", "diagnostic_sensor_half_delayed"])
    for name in names:
        hashes = validate_diagnostic_configuration_files(
            repo,
            scenario_file=f"{name}.yaml",
            defender_file="static_review.yaml",
            metric_file=SENSING_EVIDENCE_FILE,
        )
        scenario = load_yaml_config(repo / "configs" / "scenarios" / f"{name}.yaml")
        expected[name] = {
            "scenario": name,
            "condition": "static_signal_review_v1",
            "code_commit": head,
            "config_sha256": hashes["config_hash"],
            "seed_registry_sha256": hashes["seed_registry_hash"],
            "events_sha256": canonical_sha256(scenario["events"]),
        }
    if git_commit(repo) != head or git_is_dirty(repo):
        raise ValueError("Source checkout changed during enrollment")
    cells = [(seed, name) for seed in (424242, 424243) for name in expected]
    cells.append((424242, "diagnostic_sensor_noisy" if quality else "diagnostic_sensor_delayed"))
    return ComparisonPlan.model_validate(
        {
            "format": "pacd-development-comparison-plan-v1",
            "evidence_label": "NON_REPORTABLE_DIAGNOSTIC",
            "attempts": [
                {
                    "attempt_id": f"passive-{i}",
                    "cell_id": f"{name}-{seed}",
                    "invocation_id": uuid4().hex,
                    "comparison_mode": "controlled",
                    "expected": expected[name],
                    "seed": seed,
                }
                for i, (seed, name) in enumerate(cells, 1)
            ],
        }
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    study = parser.add_mutually_exclusive_group()
    study.add_argument(
        "--quality", action="store_true", help="Use the eight single-impairment quality controls"
    )
    study.add_argument(
        "--include-half", action="store_true", help="Also pair the two half-delivery conditions"
    )
    options = parser.parse_args()
    plan = passive_plan(
        Path(__file__).resolve().parents[2],
        include_half=options.include_half,
        quality=options.quality,
    )
    print(json.dumps({"plan": plan.model_dump(mode="json"), "sha256": canonical_sha256(plan)}))
