"""Check passive scripts, per-session truth, missing pairs and the sample clock."""

from collections.abc import Mapping
from typing import Any

import pytest
from conftest import CONFIG_ROOT
from pydantic import ValidationError

from pacd_sim.configuration import PassiveProfileBeliefs, ScenarioConfig
from pacd_sim.constants import PROFILE_BELIEFS_FILE
from pacd_sim.harness.run import load_yaml_config
from pacd_sim.metrics.profile_reliability import profile_reliability
from pacd_sim.metrics.user_service_friction import GuardedStatePoint
from pacd_sim.reproducibility.canonical import canonical_sha256


def probe(tick: int, dated: int | None, profile: str = "default") -> dict[str, object]:
    return {
        "tick": tick,
        "estimate": None if dated is None else {"as_of_tick": dated, "profile": profile},
    }


def script(*samples: Mapping[str, object]) -> dict[str, object]:
    return dict(
        model="scripted_passive_observer_v1",
        session_id="target",
        max_age_ticks=1,
        probes=list(samples),
    )


def point(tick: int, *profiles: tuple[str, str]) -> GuardedStatePoint:
    return GuardedStatePoint(
        tick, (), isolated_sessions=(), unavailable_services=(), session_profiles=profiles
    )


def test_per_session_truth_final_at_tick_and_staleness_boundary() -> None:
    inputs = PassiveProfileBeliefs.model_validate(
        script(probe(0, 0), probe(2, 1), probe(3, 0), probe(4, None), probe(5, 5))
    )
    timeline = [
        point(0, ("other", "default"), ("target", "alternate")),
        point(2, ("target", "default")),
        point(2, ("target", "alternate")),
        point(3, ("target", "default")),
        point(5, ("other", "default")),
    ]
    view: dict[str, Any] = profile_reliability(inputs, timeline)
    assert [s["correct"] for s in view["samples"]] == [False, False, True, None, None]
    assert [s["stale"] for s in view["samples"]] == [False, False, True, None, False]
    assert view["samples"][-1]["actual_profile"] is None
    assert view["sample_count"] == 5 and view["missing_pair_count"] == 2
    assert view["agreement"] == dict(
        numerator=1, denominator=3, unit="fraction_of_comparable_probes", value=1 / 3
    )


@pytest.mark.parametrize("dated,timeline", [(None, [point(0, ("target", "default"))]), (0, [])])
def test_no_comparable_pairs(dated: int | None, timeline: list[GuardedStatePoint]) -> None:
    view: dict[str, Any] = profile_reliability(
        PassiveProfileBeliefs.model_validate(script(probe(0, dated))), timeline
    )
    assert view["agreement"] == dict(
        numerator=0, denominator=0, unit="fraction_of_comparable_probes", value=None
    )
    assert view["missing_pair_count"] == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"probes": []},
        {"probes": [probe(3, 4)]},
        {"probes": [probe(2, 1), probe(2, 0)]},
        {"probes": [probe(2, 1), probe(1, 0)]},
        {"probes": [probe(9, 0)]},
        {"max_age_ticks": -1},
        {"session_id": "unknown"},
        {"probes": [probe(3, 2, "unknown")]},
    ],
)
def test_invalid_script_rejected(changes: dict[str, object]) -> None:
    raw: dict[str, Any] = load_yaml_config(CONFIG_ROOT / "scenarios" / PROFILE_BELIEFS_FILE)
    raw["profile_beliefs"].update(changes)
    with pytest.raises(ValidationError):
        ScenarioConfig.model_validate(raw)


def test_script_is_bound_to_configuration_and_requires_sensing() -> None:
    raw: dict[str, Any] = load_yaml_config(CONFIG_ROOT / "scenarios" / PROFILE_BELIEFS_FILE)
    original = canonical_sha256(ScenarioConfig.model_validate(raw))
    assert original == canonical_sha256(raw)
    raw["profile_beliefs"]["probes"][0]["estimate"]["profile"] = "alternate"
    assert canonical_sha256(ScenarioConfig.model_validate(raw)) != original
    del raw["sensing_operator"]
    with pytest.raises(ValidationError, match="guarded sensing"):
        ScenarioConfig.model_validate(raw)
