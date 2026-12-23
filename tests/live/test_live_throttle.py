"""輪詢節流：放慢、恢復、暫停、同一份快照與突發上限。"""

from __future__ import annotations

from datetime import timedelta

import pytest
from live_support import at

from kstock.live.throttle import Throttle

NOW = at("10:00:00")


def _fail(throttle: Throttle, times: int) -> list[bool]:
    return [throttle.failed(NOW) for _ in range(times)]


def test_base_intervals():
    t = Throttle(5, 60)
    assert (t.interval(), t.interval(watching=False), t.interval(fill=True)) == (5, 15, 30)
    t = Throttle(15, 60)
    assert (t.interval(), t.interval(watching=False), t.interval(fill=True)) == (15, 15, 30)


@pytest.mark.parametrize(("base", "expected"), [(5, [10, 20, 40, 60, 60]), (15, [30, 60, 60])])
def test_failures_double_up_to_the_cap(base, expected):
    t = Throttle(base, 60)
    steps = []
    for _ in expected:
        t.failed(NOW)
        steps.append(t.interval())
    assert steps == expected and t.interval(fill=True) == 60


def test_six_successes_speed_up_one_level():
    t = Throttle(5, 60)
    _fail(t, 2)
    for _ in range(5):
        t.succeeded(fresh=True)
    assert t.interval() == 20
    t.succeeded(fresh=True)
    assert t.interval() == 10
    for _ in range(5):
        t.succeeded(fresh=True)
    t.failed(NOW)  # 中斷連續成功
    for _ in range(5):
        t.succeeded(fresh=True)
    assert t.interval() == 20


def test_same_snapshot_slows_down_until_a_new_one():
    t = Throttle(5, 60)
    for _ in range(2):
        t.succeeded(fresh=False)
    assert t.interval() == 5
    t.succeeded(fresh=False)
    assert t.interval() == 10
    t.succeeded(fresh=True)
    assert t.interval() == 5


def test_source_declared_interval_is_a_floor():
    t = Throttle(5, 60)
    t.succeeded(fresh=True, source_interval_s=20)
    assert t.interval() == 20


def test_ten_failures_pause_for_five_minutes():
    t = Throttle(5, 60)
    assert _fail(t, 10) == [False] * 9 + [True]
    assert t.ready_at(NOW) == NOW + timedelta(minutes=5)
    t.sent(NOW + timedelta(minutes=5))
    assert t.paused_until is None
    assert _fail(t, 9) == [False] * 9  # 重新計數


def test_no_more_than_two_requests_in_five_seconds():
    t = Throttle(5, 60)
    t.sent(NOW)
    assert t.ready_at(NOW) == NOW
    t.sent(NOW + timedelta(seconds=1))
    assert t.ready_at(NOW + timedelta(seconds=2)) == NOW + timedelta(seconds=5)
