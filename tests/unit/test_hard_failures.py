"""Pure tie and incomplete-observation controls for the registered failure reader."""

from pacd_sim.metrics.hard_failures import _endpoint


def test_tied_counts_preserve_order_and_failed_zero_is_unknown() -> None:
    slots = [
        {"attempt_id": label, "counts": {"x": count}, "prefix_counts": {"x": prefix}}
        for label, count, prefix in (
            ("first", 2, None),
            ("none", 0, None),
            ("z", 3, None),
            ("a", 3, None),
            ("prefix", None, 1),
            ("early", None, 0),
            ("lost", None, None),
        )
    ]
    result = _endpoint(slots, "x")
    assert result["present_attempt_ids"] == ["first", "z", "a", "prefix"]
    assert result["absent_attempt_ids"] == ["none"]
    assert result["unknown_attempt_ids"] == ["early", "lost"]
    assert result["known_event_lower_bound"] == 9
    assert result["total_events"] is None
    episodes = result["whole_episodes"]
    assert isinstance(episodes, dict) and isinstance(result["verified_prefixes"], dict)
    assert episodes["maximum_attempt_ids"] == ["z", "a"]
    assert [row["attempts_at_or_above"] for row in episodes["tail"]] == [2, 3, 4]
    assert result["verified_prefixes"]["observed_attempts"] == 2
    assert _endpoint(slots[:4], "x")["total_events"] == 8
    assert _endpoint(slots[-1:], "x")["known_event_lower_bound"] is None
