"""Elapsed queue depth and censored request duration edge cases."""

from pacd_sim.metrics.review_routing import _approval_queue_distribution, _Escalation


def request(name: str, start: int, end: int | None) -> _Escalation:
    return _Escalation(name, name, name, name, name, start, request_digest=name, terminal_tick=end)


def test_skewed_waits_and_pending_lower_bound() -> None:
    rows = [request("a", 0, 1), request("b", 1, 2), request("c", 2, 10), request("d", 0, None)]
    result = _approval_queue_distribution(rows, 10)
    assert result["occupancy_histogram"] == [{"open_requests": 2, "ticks": 10}]
    assert result["observed_request_ticks"] == 20
    assert result["mean_resolved_wait_ticks_exact"] == "10/3"
    assert result["median_resolved_wait_ticks_exact"] == "1"
    assert result["maximum_resolved_wait_ticks"] == 8
    assert result["longest_resolved_request_digests"] == ["c"]
    assert result["maximum_wait_lower_bound_ticks"] == 10
    assert result["maximum_wait_exact_ticks"] is None


def test_zero_length_window_and_instant_resolution_are_distinct() -> None:
    result = _approval_queue_distribution(
        [request("on-time", 0, 0), request("pending", 0, None)], 0
    )
    assert result["requests"] == 2
    assert result["occupancy_histogram"] == []
    assert result["peak_open_over_positive_time"] is result["mean_open_requests_exact"] is None
    assert result["resolved_wait_histogram"] == [{"ticks": 0, "requests": 1}]
    assert result["pending_at_horizon"] == [{"request_digest": "pending", "lower_bound_ticks": 0}]
    assert result["maximum_wait_lower_bound_ticks"] == 0
    assert result["maximum_wait_exact_ticks"] is None
