"""Independent ordered-pair counts for POL-002 and exact restoration attribution."""

import pytest

from pacd_sim.metrics import class_coverage

from .test_class_coverage import row


@pytest.mark.parametrize(
    ("types", "different_pairs", "pairs"),
    [(("a", "b"), 2, 4), (("a", "a", "a", "b"), 6, 16), (("a", "b", "a", "b"), 8, 16)],
)
def test_diversity_uses_action_types_within_a_class(
    types: tuple[str, ...], different_pairs: int, pairs: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Distinct test types share one class. The governed runtime still admits sensing only.
    monkeypatch.setattr(class_coverage, "_ACTION_CLASSES", {"a": "sensing", "b": "sensing"})
    rows = []
    for i, kind in enumerate(types):
        request = f"r{i}"
        rows.append(
            row("pending", request, binding={"action": {"action_type": kind, "id": "action"}})
        )
        rows.append(
            row("verified", request, verification={"action_id": "action", "execution_id": f"e{i}"})
        )
    for request, action, execution in (
        ("r1", "action", "e0"),
        ("r0", "other", "e0"),
        ("r0", "action", "e0"),
        ("r0", "action", "e0"),
    ):
        rows.append(
            row("rolled_back", request, rollback={"action_id": action, "execution_id": execution})
        )
    prior = class_coverage.polymorphism_class_coverage(iter(rows))
    both = class_coverage.polymorphism_action_metrics(
        iter(rows), include_class_coverage=True, include_action_diversity=True
    )
    assert both["polymorphism_class_coverage"] == prior
    view = both["action_diversity"]
    assert view["verified_executions_by_action_type"] == {
        kind: types.count(kind) for kind in set(types)
    }
    assert view["gini_simpson"] == dict(
        numerator=different_pairs,
        denominator=pairs,
        value=different_pairs / pairs,
        unit="different_type_ordered_pair_fraction",
    )
    assert view["churn"] == dict(
        verified_executions=len(types),
        repeat_executions_by_type=len(types) - 2,
        verified_restorations=1,
        state_transitions=len(types) + 1,
    )


def test_repeated_noops_and_unverified_switches_have_no_diversity_sample() -> None:
    rows = []
    for kind in ("noop", "noop", "switch_sensing_profile"):
        rows.append(row("pending", kind, binding={"action": {"action_type": kind, "id": kind}}))
        if kind == "noop":
            rows.append(
                row("verified", kind, verification={"action_id": kind, "execution_id": kind})
            )
        else:
            rows.append(row("verification_failed", kind))
    projections = class_coverage.polymorphism_action_metrics(
        rows, include_class_coverage=False, include_action_diversity=True
    )
    assert set(projections) == {"action_diversity"}
    view = projections["action_diversity"]
    assert view["verified_executions_by_action_type"] == {}
    assert view["gini_simpson"] == dict(
        numerator=0, denominator=0, value=None, unit="different_type_ordered_pair_fraction"
    )
    assert view["churn"] == dict(
        verified_executions=0,
        repeat_executions_by_type=0,
        verified_restorations=0,
        state_transitions=0,
    )
