"""Exact arithmetic and rejection oracles on in-memory evaluator observations."""

from copy import deepcopy
from typing import Any

import pytest
import yaml
from conftest import CONFIG_ROOT

from pacd_sim.configuration import MissionModelStudy, ScenarioConfig
from pacd_sim.constants import SERVICE_INTERRUPTION_FILE
from pacd_sim.metrics.mission_discrepancies import mission_discrepancies
from pacd_sim.metrics.mission_model_error import ModelObservation, mission_model_sensitivity
from pacd_sim.reproducibility.canonical import canonical_sha256


def _study(
    *, horizon: int = 3, zero_reference: bool = False, zero_variant: bool = False
) -> dict[str, Any]:
    # Both functions are down throughout. Only the development weights differ.
    scenario = yaml.safe_load((CONFIG_ROOT / "scenarios" / SERVICE_INTERRUPTION_FILE).read_bytes())
    if zero_reference:
        for mission in scenario["missions"]:
            mission["criticality"] = 0.0
    digest = canonical_sha256(scenario)
    weights = [("mission-a", 0.0 if zero_variant else 0.3)]
    if zero_variant:
        weights.append(("mission-b", 0.0))
    study = MissionModelStudy.model_validate(
        {
            "format": "diagnostic_mission_model_error_v1",
            "truth_scenario_sha256": digest,
            "variants": [
                {
                    "name": "reweighted",
                    "omitted_dependencies": [],
                    "changed_weights": [{"mission_id": name, "weight": w} for name, w in weights],
                }
            ],
        }
    )
    observation = ModelObservation(0, "a" * 64, (), (("reweighted", ()),))
    return mission_model_sensitivity(
        study, ScenarioConfig.model_validate(scenario), digest, [observation], horizon
    )


def test_distinct_denominators_can_mask_contributions_without_cancelling_weighted_ticks() -> None:
    source = _study()
    original = deepcopy(source)
    report: dict[str, Any] = mission_discrepancies(source)
    assert source == original
    (case,) = report["variants"]
    assert report["reference_possible_weighted_ticks_exact"] == "3"
    assert case["variant_possible_weighted_ticks_exact"] == "12/5"
    # A lost 3/2 weighted ticks under the reference and 9/10 under the alternative.
    # B lost 3/2 under each. Their normalized contributions change from 1/2 to 3/8 and 5/8.
    assert case["weighted_loss_error_exact"] == "-3/5"
    assert case["weighted_loss_cancellation"] == "none"
    assert case["loss_fraction_error_exact"] == "0"
    assert case["loss_fraction_cancellation"] == "complete"
    assert [
        (item["weighted_loss_error_exact"], item["loss_fraction_contribution_error_exact"])
        for item in case["per_mission"]
    ] == [("-3/5", "-1/8"), ("0", "1/8")]


@pytest.mark.parametrize(
    ("options", "weighted"),
    [({"horizon": 0}, "0"), ({"zero_variant": True}, "-3"), ({"zero_reference": True}, "9/10")],
)
def test_unknown_share_does_not_erase_absolute_errors(
    options: dict[str, Any], weighted: str
) -> None:
    report: dict[str, Any] = mission_discrepancies(_study(**options))
    (case,) = report["variants"]
    assert case["loss_fraction_error_exact"] is case["loss_fraction_cancellation"] is None
    assert case["weighted_loss_error_exact"] == weighted
    assert case["weighted_loss_cancellation"] == "none"
    assert all(m["loss_fraction_contribution_error_exact"] is None for m in case["per_mission"])
    assert all(m["unavailable_ticks_error"] == 0 for m in case["per_mission"])


@pytest.mark.negative
def test_conflicting_versions_coverage_and_arithmetic_are_refused() -> None:
    source = _study()
    for section, change in [
        ("source", {"scope": "alternative_trajectory"}),
        ("source", {"study_sha256": "0" * 64}),
        ("source", {"reference_observations": []}),
        ("source", {"variants": []}),
        ("point", {"index": 2}),
        ("variant", {"name": "other"}),
        ("variant", {"definition_sha256": "0" * 64}),
        ("variant", {"loss_fraction_error_exact": "1/9"}),
        ("variant", {"operational_missions_by_observation": []}),
        ("variant", {"operational_missions_by_observation": [["mission-a"]]}),
        ("variant_loss", {"horizon_ticks": 2}),
        ("variant_loss", {"possible_weighted_ticks": 3.0}),
        ("component", {"mission_id": "mission-b"}),
        ("component", {"criticality": True}),
        ("component", {"unavailable_ticks": 2}),
        ("component", {"weighted_loss": 0.3}),
    ]:
        modified = deepcopy(source)
        variant = modified["variants"][0]
        sections = {
            "source": modified,
            "point": modified["reference_observations"][0],
            "variant": variant,
            "variant_loss": variant["mission_loss"],
            "component": modified["reference_loss"]["per_mission"][0],
        }
        sections[section].update(change)
        with pytest.raises(ValueError):
            mission_discrepancies(modified)


@pytest.mark.negative
@pytest.mark.parametrize(("mission", "weight"), [("mission-c", 0.9), ("mission-a", 0.5)])
def test_rehashed_changes_require_known_missions_and_different_weights(
    mission: str, weight: float
) -> None:
    source = _study()
    variant = source["variants"][0]
    definition = variant["definition"]
    definition["changed_weights"] = [{"mission_id": mission, "weight": weight}]
    variant["definition_sha256"] = canonical_sha256(definition)
    source["study_sha256"] = canonical_sha256(
        {
            "format": "diagnostic_mission_model_error_v1",
            "truth_scenario_sha256": source["truth_scenario_sha256"],
            "variants": [definition],
        }
    )
    with pytest.raises(ValueError, match="changed weight on a known mission"):
        mission_discrepancies(source)
