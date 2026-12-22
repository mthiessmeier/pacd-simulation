"""Matched, twice-repeated diagnostic controls for the fixed synthetic playbook."""

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from types import MappingProxyType
from typing import Final, NamedTuple

from pacd_sim.actions.models import DefensiveAction
from pacd_sim.comparison import ComparisonInputs, ComparisonPlan, PlannedAttempt
from pacd_sim.constants import EVIDENCE_LABEL, PLAYBOOK_BASELINE_FILE
from pacd_sim.defenders.baselines.playbook import PLAYBOOK_VERSION, FixedPlaybook
from pacd_sim.defenders.baselines.static import STATIC_REVIEW_VERSION, propose_review
from pacd_sim.defenders.observations import BaselineObservation, ReviewProposal
from pacd_sim.harness.static_review import review_action
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256


class PlaybookCase(NamedTuple):
    scenario_sha256: str
    events_sha256: str
    static_sha256: str
    playbook_sha256: str


# Pin all inputs, including the mission, review response, detector and action contract.
PLAYBOOK_CASES: Final = MappingProxyType(
    {
        "diagnostic_playbook_trigger": PlaybookCase(
            "21894f3afaf4c03ec820e10400511f9b5b3bbef5d8b85a33c0c2b47af365e383",
            "fa9c01239871fe0326fd8eb50a6d40b14e8016171dfeb9ef02585cfd4f397fbc",
            "8add242723f468a36a4623a70dff771c95a2703d84559014b56f1da138822a87",
            "dea406c62f466b50a2d068c6990ef1bf03a6a412817c562d1070f5a300a1ec24",
        ),
        "diagnostic_playbook_gap": PlaybookCase(
            "d007f52958a31cbeb5808e75d6c9ffac47c88a630adc2d688edcefaf8448ed10",
            "36d0cb245005744d6c1c5ac801ae871969d8fb2c6df4f5a0a70e46fa828ba543",
            "1a15f293b3a912aaa2186159f0c993a479cc7cc2bd88dc1a0e549be0f5aa3249",
            "65d4d8a2569206b5138cce7902b2f54c8928cfae065a9376868ea629fa9b1f02",
        ),
        "diagnostic_playbook_denied": PlaybookCase(
            "f716ee69966257815b6f196fadff1aac0731909c67a0ea1eaca914c108a814f2",
            "fa9c01239871fe0326fd8eb50a6d40b14e8016171dfeb9ef02585cfd4f397fbc",
            "0e4987364e739efd3dcdf0186702e6cf59a87485539961c69b4268373bf39037",
            "08d24fd472a420d71311afcf9ef0f1497c6f746c119b0c886a3d72b9f707353c",
        ),
    }
)
PLAYBOOK_ROLES: Final = MappingProxyType(
    {"static_review.yaml": STATIC_REVIEW_VERSION, PLAYBOOK_BASELINE_FILE: PLAYBOOK_VERSION}
)
# This older script is also available for standalone condition definition checks.
_GUARDED_BENIGN_SHA256: Final = "944b9e08e7355dac07ce3d79f88267bdd59273531c807407876036d55e54ede2"
PLAYBOOK_POLICY_SHA256: Final = "1b3ecad6e27427cb29bbb5e47951e279b78182adbe84e1fb77c0704e9d606543"
_SEED_REGISTRY: Final = "b0fcdad5ae664958afddb79f950d4a812d7dc066a218bee3245444e83d57c312"
_SEED: Final = 424242


def playbook_script_matches(scenario: Mapping[str, object], condition: object) -> bool:
    """Apply the same script and role pins to checkout inputs and raw-only replay."""
    name = scenario.get("name")
    if name == "diagnostic_guarded_benign":
        return (
            condition == PLAYBOOK_VERSION and canonical_sha256(scenario) == _GUARDED_BENIGN_SHA256
        )
    return (
        isinstance(name, str)
        and name in PLAYBOOK_CASES
        and condition in PLAYBOOK_ROLES.values()
        and canonical_sha256(scenario) == PLAYBOOK_CASES[name].scenario_sha256
    )


def playbook_candidate(
    reading: BaselineObservation, ordinal: int, protocol: str, playbook: FixedPlaybook | None
) -> tuple[DefensiveAction | None, str, dict[str, object]]:
    """Give either rule the same projection and accept only the observed subject's referral."""
    detail: dict[str, object] = {}
    if playbook is None:
        proposal = propose_review(reading.model_copy())
        outcome = "abstained" if proposal is None else "proposed"
        action_id = f"action-static-review-{ordinal}"
    else:
        step = playbook.observe(reading.model_copy())
        proposal, outcome = step.proposal, step.outcome
        detail["consecutive_ticks"] = step.consecutive_ticks
        action_id = f"action-playbook-review-{ordinal}"
    if proposal is None:
        return None, outcome, detail
    if type(proposal) is not ReviewProposal or reading.subject_id is None:
        raise ValueError("Expected a review proposal for the observed subject")
    expected = ReviewProposal(target_id=reading.subject_id)
    if canonical_json_bytes(vars(proposal)) != canonical_json_bytes(expected):
        raise ValueError("Proposal differs from the observed subject's review action")
    return review_action(reading, expected, action_id, protocol), outcome, detail


def playbook_members() -> Iterator[tuple[str, str, str]]:
    """Yield each scenario, role file and pinned configuration digest once."""
    for name, case in PLAYBOOK_CASES.items():
        yield name, "static_review.yaml", case.static_sha256
        yield name, PLAYBOOK_BASELINE_FILE, case.playbook_sha256


def _inputs(commit: str) -> tuple[ComparisonInputs, ...]:
    return tuple(
        ComparisonInputs(
            scenario=name,
            condition=PLAYBOOK_ROLES[role],
            code_commit=commit,
            config_sha256=digest,
            events_sha256=PLAYBOOK_CASES[name].events_sha256,
            seed_registry_sha256=_SEED_REGISTRY,
        )
        for name, role, digest in playbook_members()
    )


def playbook_plan(commit: str, invocation_ids: Sequence[str]) -> ComparisonPlan:
    """Repeat the same six controlled cells with fresh attempt and invocation identities."""
    cells = tuple(enumerate(_inputs(commit), 1))
    return ComparisonPlan(
        format="pacd-development-comparison-plan-v3",
        evidence_label=EVIDENCE_LABEL,
        failure_audit="raw_prefix_v1",
        attempts=tuple(
            PlannedAttempt(
                attempt_id=f"playbook-{index}",
                cell_id=f"playbook-cell-{cell}",
                invocation_id=key,
                seed=_SEED,
                comparison_mode="controlled",
                expected=inputs,
            )
            for index, ((cell, inputs), key) in enumerate(
                zip(cells * 2, invocation_ids, strict=True), 1
            )
        ),
    )


def check_playbook_plan(plan: ComparisonPlan | None, selected: PlannedAttempt | None) -> None:
    """Keep repetitions separate from retries and reject substitutions before allocation."""
    if plan is None or selected is None or plan.failure_audit != "raw_prefix_v1":
        raise ValueError("Playbook controls require a pinned v3 raw_prefix_v1 plan")
    rows = [a for a in plan.attempts if a.expected.scenario in PLAYBOOK_CASES]
    expected = _inputs(selected.expected.code_commit)
    if (
        plan.format != "pacd-development-comparison-plan-v3"
        or len({a.cell_id for a in rows}) != len(expected)
        or Counter(a.expected for a in rows) != Counter(expected * 2)
        or any(
            a.comparison_mode != "controlled" or a.seed != _SEED or a.retry_of is not None
            for a in rows
        )
    ):
        raise ValueError("Playbook controls require two distinct attempts in each matched cell")
