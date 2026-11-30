"""Verified registry joins and independent changes to embedded scenario definitions."""

import hashlib
import json
from copy import deepcopy
from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest
from conftest import IsolatedWorkspace
from pydantic import ValidationError
from reproducibility.test_diagnostic_replay import _refresh_integrity_closure

from pacd_sim.constants import DEFAULT_SCENARIO_FILE, REGISTRY_METRIC_FILE
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.episode_provenance import EmbeddedRegistryDigests
from pacd_sim.reproducibility.manifest import RunManifest
from pacd_sim.reproducibility.verify import VerificationResult

from .test_approval_burden import Command


def test_optional_registry_preserves_the_prior_positional_result_constructor() -> None:
    initial = VerificationResult(Path("retained"), False, (), (), None, None)
    prior_fields = [f.name for f in fields(initial) if f.name != "registry_provenance"]
    values = [getattr(initial, name) for name in prior_fields]
    values[prior_fields.index("sensor_coverage")] = {"original": True}
    legacy = VerificationResult(*values)
    assert legacy.registry_provenance is None
    assert legacy.to_dict()["sensor_coverage"] == {"original": True}


@pytest.mark.reproducibility
def test_manifest_registry_identity_is_rebuilt_from_each_retained_source(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    ws = isolated_workspace
    legacy = Path(command("diagnostic")["run_dir"])
    assert "registry_identity" not in json.loads((legacy / "manifest.json").read_bytes())
    root = Path(
        command("diagnostic", "--metrics", str(ws.config_root / "metrics" / REGISTRY_METRIC_FILE))[
            "run_dir"
        ]
    )
    path = root / "manifest.json"
    original = json.loads(path.read_bytes())
    record = original["registry_identity"]
    config = json.loads((root / "canonical_config.json").read_bytes())["scenario"]
    observed = command("verify", str(root), "--show-registry-provenance")["registry_provenance"]
    assert record == {
        **observed["registries"],
        "profile": "embedded_scenario_v1",
        "scenario_sha256": canonical_sha256(config),
        "ordered_events_sha256": canonical_sha256(config["events"]),
    }
    model = RunManifest.model_validate(original)
    with pytest.raises(ValidationError):
        RunManifest.model_validate(model.model_copy(update={"registry_identity": record}))
    for field in (
        "scenario_settings",
        "topology",
        "missions",
        "scripted_adversary_events",
        "ordered_events_sha256",
        "scenario_sha256",
    ):
        path.write_bytes(
            canonical_json_bytes(original | {"registry_identity": record | {field: "a" * 64}})
        )
        _refresh_integrity_closure(root, ())
        checked = command("verify", str(root), "--show-registry-provenance", code=1)
        assert checked["semantic_content_valid"] is False and "registry_provenance" not in checked
    path.write_bytes(
        canonical_json_bytes({k: v for k, v in original.items() if k != "registry_identity"})
    )
    _refresh_integrity_closure(root, ())
    assert "registry_provenance" not in command(
        "verify", str(root), "--show-registry-provenance", code=1
    )


@pytest.mark.reproducibility
def test_registry_join_reconstructs_received_config_and_requires_original_custody(
    isolated_workspace: IsolatedWorkspace, command: Command
) -> None:
    result = command("diagnostic")
    run = Path(result["run_dir"])
    original = command("verify", str(run), "--show-episode-provenance")
    assert "registry_provenance" not in original
    together = command(
        "verify", str(run), "--show-registry-provenance", "--show-episode-provenance"
    )
    registry = together.pop("registry_provenance")
    assert original == together
    config = json.loads((run / "canonical_config.json").read_bytes())
    s = config["scenario"]
    assert (
        registry["run_id"] == run.name
        and registry["code_commit"] == original["episode_provenance"]["code_commit"]
    )
    assert registry["configuration_sha256"] == canonical_sha256(config) == result["config_hash"]
    assert (
        registry["scenario_sha256"]
        == canonical_sha256(s)
        == original["episode_provenance"]["scenario"]["sha256"]
    )
    assert (
        registry["manifest_sha256"]
        == hashlib.sha256((run / "manifest.json").read_bytes()).hexdigest()
    )
    assert registry["ordered_events_sha256"] == canonical_sha256(s["events"])
    fields = {"identities", "sessions", "services"}
    settings = {k: v for k, v in s.items() if k not in fields | {"missions", "events"}}
    settings["events"] = [ev for ev in s["events"] if ev["kind"] != "simulated_adversary"]
    assert registry["registries"] == {
        "scenario_settings": canonical_sha256(settings),
        "topology": canonical_sha256({k: s[k] for k in fields}),
        "missions": canonical_sha256({"missions": s["missions"]}),
        "scripted_adversary_events": canonical_sha256(
            {"events": [ev for ev in s["events"] if ev["kind"] == "simulated_adversary"]}
        ),
    }
    receipt = Path(result["receipt_path"])
    data = json.loads(receipt.read_bytes())
    receipt.write_bytes(canonical_json_bytes(data | {"evidence_package_digest": "0" * 64}))
    invalid = command("verify", str(run), "--show-registry-provenance", code=1)
    assert invalid["semantic_content_valid"] and not invalid["execution_identity_assured"]
    assert "registry_provenance" not in invalid


@pytest.mark.reproducibility
def test_registry_changes_remain_attributable_to_their_source_fields(
    isolated_workspace: IsolatedWorkspace,
) -> None:
    source: dict[str, Any] = load_yaml_config(
        isolated_workspace.config_root / "scenarios" / DEFAULT_SCENARIO_FILE
    )
    expected = EmbeddedRegistryDigests.from_scenario(source).model_dump()
    for category in expected:
        changed = deepcopy(source)
        if category == "scenario_settings":
            changed["default_seed"] += 1
        elif category == "topology":
            assert "dependencies" not in source
            changed["dependencies"] = []
        elif category == "missions":
            changed["missions"][0]["criticality"] = 0.43
        else:
            events = [ev for ev in changed["events"] if ev["kind"] == "simulated_adversary"]
            events[0]["tick"] += 1
        actual = EmbeddedRegistryDigests.from_scenario(changed).model_dump()
        assert {k for k in expected if expected[k] != actual[k]} == {category}
        assert canonical_sha256(changed) != canonical_sha256(source)
    # Moving two events between the component lists changes their full script ordering.
    mixed = deepcopy(source)
    mixed["events"].reverse()
    assert (
        len(mixed["events"]) == 2
        and EmbeddedRegistryDigests.from_scenario(mixed).model_dump() == expected
    )
    assert canonical_sha256(mixed["events"]) != canonical_sha256(source["events"])
