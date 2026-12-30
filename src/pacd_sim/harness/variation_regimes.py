"""Prospective sensing comparisons with an expensive or redundant profile change."""

from collections.abc import Sequence
from types import MappingProxyType
from typing import Final, NamedTuple

from pacd_sim.comparison import ComparisonInputs, ComparisonPlan, PlannedAttempt
from pacd_sim.constants import EVIDENCE_LABEL, VARIATION_BASELINE_FILES, WEAK_NEED_FILES


class VariationCase(NamedTuple):
    scenario_sha256: str
    # Full bundles, in fixed, adaptive and disabled order, including native mission metrics.
    config_sha256: tuple[str, str, str]


VARIATION_CASES: Final = MappingProxyType(
    {
        "diagnostic_sensing_nominal": VariationCase(
            "a87724ef793d8b6bce720e870b334ce236ce7708f2695854e4377d98f5a247fd",
            (
                "a897a22d0655be000f41b7300676f3f78edf49f2e37a3acc61189270b6f65536",
                "7890cedb2953740ca6d107ea87303e78866f9a0369ab1d0f80afb843b9810b2e",
                "bf3f15eda798f05e59333132e8a3c82cb78ca65cb0298ae5b74f9be3fdc6dbc6",
            ),
        ),
        "diagnostic_sensing_costly": VariationCase(
            "616bb9f42f1a1e3cf7d518e5a6a48451a1114717985003f903bb1fa8709fb5f7",
            (
                "05a5592d4c74c9bd7d095f9550525171619653be284adfa18d5bb839f545df7b",
                "bb65b7032274146e5f0c0eb21cc4a352aa58dda19f526b564663a73655189428",
                "39864d8c9775e4cdd518cf2456b3340a5c50724928cb4abea71745b551d76df0",
            ),
        ),
        "diagnostic_sensing_transparent": VariationCase(
            "58c163fc1ceb6aed5d17bd9bd2ffcd4eff831284c085ba30876660f48f8f003a",
            (
                "433ae0f345704c22b1429fc85afff2ae8ad04d5aca1f8b984ff6f176add4d7ea",
                "737aba90a8bd58409027933f0426fb1c129d2414f73f79a3a30e2b171a1a9eb7",
                "df58c4a21bcd87ba89f91b34843f486d0fc78f54c09e568d11411fc54199950f",
            ),
        ),
        "diagnostic_sensing_redundant": VariationCase(
            "02ebc94c6563a0b6d9c166d9edd108520944a8ccf37cb34d864fee4940f6cb62",
            (
                "eaa8c8b58159263270d47745f15e118e0f1768c91106b1b2a159b424b77cda61",
                "27e7c7d33b7b61263b3897f612feff369329d30045f8c016d0362028d639f270",
                "2993b8bc63e614e22c8f83eee53d2f8975af8811e51f6e55d67c3ec5e89bf109",
            ),
        ),
    }
)
_EVENTS: Final = "fbad07b633330d4d2b1a1f0dce735800792fc603c149da634c3e13ee38fc6982"
_SEED_REGISTRY: Final = "b0fcdad5ae664958afddb79f950d4a812d7dc066a218bee3245444e83d57c312"
_SEED: Final = 424242


def _members(commit: str) -> tuple[ComparisonInputs, ...]:
    return tuple(
        ComparisonInputs(
            scenario=name,
            condition=filename.removesuffix(".yaml") + "_v1",
            code_commit=commit,
            config_sha256=digest,
            events_sha256=_EVENTS,
            seed_registry_sha256=_SEED_REGISTRY,
        )
        for name, case in VARIATION_CASES.items()
        for filename, digest in zip(VARIATION_BASELINE_FILES, case.config_sha256, strict=True)
    )


def variation_plan(commit: str, invocation_ids: Sequence[str]) -> ComparisonPlan:
    """Enroll all four scripts and all three roles before observing any of them."""
    return ComparisonPlan(
        format="pacd-development-comparison-plan-v3",
        evidence_label=EVIDENCE_LABEL,
        failure_audit="raw_prefix_v1",
        attempts=tuple(
            PlannedAttempt(
                attempt_id=f"variation-{i}",
                cell_id=f"variation-{i}",
                invocation_id=key,
                seed=_SEED,
                comparison_mode="controlled",
                expected=inputs,
            )
            for i, (inputs, key) in enumerate(zip(_members(commit), invocation_ids, strict=True), 1)
        ),
    )


def check_variation_plan(
    plan: ComparisonPlan | None, selected: PlannedAttempt | None, scenario: str
) -> bool:
    """Require the whole grid for its members. Leave older standalone choices independent."""
    if scenario not in VARIATION_CASES:
        return False
    if f"{scenario}.yaml" not in WEAK_NEED_FILES and (
        plan is None
        or not any(f"{row.expected.scenario}.yaml" in WEAK_NEED_FILES for row in plan.attempts)
    ):
        return False
    if plan is None or selected is None or plan.failure_audit != "raw_prefix_v1":
        raise ValueError("Variation controls require a pinned v3 raw_prefix_v1 plan")
    rows = [a for a in plan.attempts if a.expected.scenario in VARIATION_CASES]
    expected = _members(selected.expected.code_commit)
    if (
        plan.format != "pacd-development-comparison-plan-v3"
        or len(rows) != len(expected)
        or any(a.comparison_mode != "controlled" or a.seed != _SEED for a in rows)
        or {a.expected for a in rows} != set(expected)
    ):
        raise ValueError("Variation controls require all three roles on all four scripts")
    return True
