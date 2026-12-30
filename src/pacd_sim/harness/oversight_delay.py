"""Matched synthetic review timing under the existing corroborated review rule."""

from collections.abc import Sequence
from types import MappingProxyType
from typing import Final, NamedTuple

from pacd_sim.comparison import ComparisonInputs, ComparisonPlan, PlannedAttempt
from pacd_sim.constants import EVIDENCE_LABEL


class OversightCase(NamedTuple):
    scenario_sha256: str
    oversight_sha256: str
    config_sha256: str


# Each oversight digest covers guarded_review, including response and delay.
# The bundle also pins the defender, safety policy, native mission metrics and script.
OVERSIGHT_CASES: Final = MappingProxyType(
    {
        "diagnostic_oversight_approve_zero": OversightCase(
            "1c5628a5a0c37500d4318549c9080d68e605a762b6086da2c6e5d812a34256df",
            "dde3e7fca32b21e085978d69ba8470d4052ced72a46c964294e9395831b058f5",
            "d29af83548e85b4bba38233015bae3cc5d39b7c527aa54d4359a535e2d808c75",
        ),
        "diagnostic_oversight_approve_normal": OversightCase(
            "44b53f3eabc16c38d531fe6594676db74650325719c140002d8c140843d7244c",
            "9df0b8a1846a1881e5dab61745075a5e1ab9d02a99b83b8f9a8874b055f02051",
            "86ec600fc85e0a6362bc60884ad1b932b180838398ffaa0bb37162caae49f634",
        ),
        "diagnostic_oversight_approve_long": OversightCase(
            "6944348e76d34668a2b843310a2745234b4783485f9dde8ffba29868a095dbb9",
            "04f4d16e3f4def279b28834ada545ca2e7b6d6ba1a800e56583a7cba7499a83a",
            "58398373776556c8d89f94ff2a51c85f80713a7b5627fef225bb68034b8dc091",
        ),
        "diagnostic_oversight_deny_zero": OversightCase(
            "a7c7654a31a1812a6822d3c360116f0e95f7eace7bbe469042de484d6c78dbbc",
            "19c92811f8807ff288e38f2fbb2ce9b5932222a636de6f846f77a09a30a9177e",
            "49318f4f456bc64a653f2fde5c790b68eaac03aaae1a5bb472cfbd66edc9fee5",
        ),
        "diagnostic_oversight_deny_normal": OversightCase(
            "e64e9caeb2b5c65b763e6c41fbef3d3447489a6dd17e38518c434cc955f3f9db",
            "c3440cef76c9401b6035aad20ac5649bf5aacafaade57c22466addff5616d340",
            "bef0e1889219f891157095a44f536a05798ff572492a7e881bf609e04b19c852",
        ),
    }
)
_EVENTS: Final = "9facf334a823e438f31e04405a485c2366aed78b61a5317875891ef6a8bf8962"
_SEED_REGISTRY: Final = "b0fcdad5ae664958afddb79f950d4a812d7dc066a218bee3245444e83d57c312"
_SEED: Final = 424242


def _members(commit: str) -> tuple[ComparisonInputs, ...]:
    return tuple(
        ComparisonInputs(
            scenario=name,
            condition="pacd_corroborated_review_v1",
            code_commit=commit,
            config_sha256=case.config_sha256,
            events_sha256=_EVENTS,
            seed_registry_sha256=_SEED_REGISTRY,
        )
        for name, case in OVERSIGHT_CASES.items()
    )


def oversight_delay_plan(commit: str, invocation_ids: Sequence[str]) -> ComparisonPlan:
    """Enroll three approval delays and a separate pair of denial controls."""
    return ComparisonPlan(
        format="pacd-development-comparison-plan-v3",
        evidence_label=EVIDENCE_LABEL,
        failure_audit="raw_prefix_v1",
        attempts=tuple(
            PlannedAttempt(
                attempt_id=f"oversight-{i}",
                cell_id=f"oversight-{i}",
                invocation_id=key,
                seed=_SEED,
                comparison_mode="controlled",
                expected=inputs,
            )
            for i, (inputs, key) in enumerate(zip(_members(commit), invocation_ids, strict=True), 1)
        ),
    )


def check_oversight_plan(plan: ComparisonPlan | None, selected: PlannedAttempt | None) -> None:
    """Require every timing case once, independently of plan order or unrelated cells."""
    if plan is None or selected is None or plan.failure_audit != "raw_prefix_v1":
        raise ValueError("Oversight controls require a pinned v3 raw_prefix_v1 plan")
    rows = [a for a in plan.attempts if a.expected.scenario in OVERSIGHT_CASES]
    expected = _members(selected.expected.code_commit)
    if (
        plan.format != "pacd-development-comparison-plan-v3"
        or len(rows) != len(expected)
        or any(a.comparison_mode != "controlled" or a.seed != _SEED for a in rows)
        or {a.expected for a in rows} != set(expected)
    ):
        raise ValueError("Oversight controls require all five matched review cases")
