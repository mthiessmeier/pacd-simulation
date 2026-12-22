"""Prospective one-reading controls for the existing static and corroborated review rules."""

from collections.abc import Sequence
from types import MappingProxyType
from typing import Final, NamedTuple

from pacd_sim.comparison import ComparisonInputs, ComparisonPlan, PlannedAttempt
from pacd_sim.constants import EVIDENCE_LABEL
from pacd_sim.reproducibility.canonical import canonical_sha256


class ReviewCase(NamedTuple):
    scenario_sha256: str
    events_sha256: str
    static_config_sha256: str
    corroborated_config_sha256: str


# Control-specific hashes cover the full canonical bundle, including policy,
# detector, mission, review timing, role and native mission measurement.
REVIEW_CASES: Final = MappingProxyType(
    {
        "diagnostic_single_adverse": ReviewCase(
            "ee82aed6ae184482765891c27596a461ae7ef3ae9ebc6aa6e548a7e616be5c88",
            "238b51489567230a55aae2fea2a42abdc719165b78ca96c052dfc40701e555a0",
            "7daba083b740d63b7ab3c4f22673a0b3c3b4adbf423d3caaf6cc05795f7142a2",
            "43fb079c2d2242c28c37650ea7be361b3cab25cfcac82d93a0094f5236bd381e",
        ),
        "diagnostic_single_benign": ReviewCase(
            "97eaf821ebf870c5163b483deaaee7ada79b008bb664b72698fcc36559a9cebe",
            "7758385df42d3dc2d125378438317404bb16bdf36fd3304c234ee216ea0943c4",
            "3e908335fe0d9cfbaad5137edadd7b433f8130b79eb317e504ef50372f0b88aa",
            "ea12848ebafd7e6088b207e4122c22f7330e7f0e7b956a4530a4aeb45f96ee72",
        ),
    }
)
REVIEW_ROLES: Final = MappingProxyType(
    {
        "static_review.yaml": "static_signal_review_v1",
        "pacd_corroborated_review.yaml": "pacd_corroborated_review_v1",
    }
)
_SEED_REGISTRY: Final = "b0fcdad5ae664958afddb79f950d4a812d7dc066a218bee3245444e83d57c312"
_SEED: Final = 424242


def _members(commit: str) -> list[ComparisonInputs]:
    return [
        ComparisonInputs(
            scenario=name,
            condition=role,
            code_commit=commit,
            config_sha256=config,
            events_sha256=case.events_sha256,
            seed_registry_sha256=_SEED_REGISTRY,
        )
        for name, case in REVIEW_CASES.items()
        for role, config in zip(
            REVIEW_ROLES.values(),
            (case.static_config_sha256, case.corroborated_config_sha256),
            strict=True,
        )
    ]


def single_review_plan(commit: str, invocation_ids: Sequence[str]) -> ComparisonPlan:
    """Allocate adverse then benign. Each case enrolls static then corroborated review."""
    return ComparisonPlan(
        format="pacd-development-comparison-plan-v3",
        evidence_label=EVIDENCE_LABEL,
        failure_audit="raw_prefix_v1",
        attempts=tuple(
            PlannedAttempt(
                attempt_id=f"single-{i}",
                cell_id=f"single-{i}",
                invocation_id=key,
                seed=_SEED,
                comparison_mode="controlled",
                expected=inputs,
            )
            for i, (inputs, key) in enumerate(zip(_members(commit), invocation_ids, strict=True), 1)
        ),
    )


def check_single_review_plan(plan: ComparisonPlan, selected: PlannedAttempt) -> None:
    """Require the four original allocations before ownership. Other slots remain independent."""
    if selected.expected.scenario not in REVIEW_CASES:
        return
    rows = [a for a in plan.attempts if a.expected.scenario in REVIEW_CASES]
    expected = _members(selected.expected.code_commit)
    if (
        plan.format != "pacd-development-comparison-plan-v3"
        or plan.failure_audit != "raw_prefix_v1"
        or len(rows) != len(expected)
        or any(a.comparison_mode != "controlled" or a.seed != _SEED for a in rows)
        or {canonical_sha256(a.expected) for a in rows} != {canonical_sha256(e) for e in expected}
    ):
        raise ValueError("Single-reading controls require both roles on each predeclared script")
