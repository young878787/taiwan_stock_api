"""訂閱的更新與到期、焦點與自選的合併、超額時的輪替。"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

import pytest
from live_support import at

from kstock.live.demand import FOCUS_TTL, Demand, Planner, Rotation, Subscription, Subscriptions

NOW = at("10:00:00")
CODES = [f"{1000 + i}" for i in range(300)]
LISTED = dict.fromkeys(CODES, "TSE") | {"8299": "OTC"}


def _plan(planner: Planner, focus: dict, lists: dict | None = None) -> list[str]:
    members = {(user, "w"): symbols for user, symbols in (lists or {}).items()}
    return [symbol for symbol, _ in planner.next_batch(Demand(focus, frozenset(members)), members)]


def test_pages_are_independent_and_replace_their_own_demand():
    pages = Subscriptions()
    assert pages.active(NOW) is None
    pages.renew("a", "1", Subscription("2330", "x"), NOW)
    pages.renew("a", "2", Subscription("2317", None), NOW)
    pages.renew("b", "1", Subscription("2330", "y"), NOW)  # 同一個 client_id、不同帳號
    demand = pages.active(NOW)
    assert demand.focus == {"a": ["2330", "2317"], "b": ["2330"]} and demand.lists == {("a", "x"), ("b", "y")}
    pages.renew("a", "1", Subscription("1101", None), NOW)
    demand = pages.active(NOW)
    assert demand.focus["a"] == ["1101", "2317"] and demand.lists == {("b", "y")}


def test_a_page_expires_ninety_seconds_after_its_last_report():
    pages = Subscriptions()
    pages.renew("a", "1", Subscription("2330", None), NOW)
    assert not pages.renew("a", "1", Subscription("2330", None), NOW + timedelta(seconds=30))
    assert pages.active(NOW + timedelta(seconds=30) + FOCUS_TTL - timedelta(seconds=1)) is not None
    assert pages.active(NOW + timedelta(seconds=30) + FOCUS_TTL) is None
    assert pages.renew("a", "1", Subscription("2330", None), NOW + timedelta(seconds=200))


def test_three_focused_then_twenty_one_watched_take_turns():
    """計畫 §1.2：每批 10 檔、3 檔焦點、21 檔去重後的自選，三輪輪完一次。"""
    planner = Planner(LISTED, limit=100, batch=10)
    focus = {"a": [CODES[0]], "b": [CODES[1], CODES[0]], "c": [CODES[2]]}
    lists = {"a": CODES[:12], "b": [CODES[5]], "c": CODES[8:24]}  # 長短不一、彼此重疊、含焦點
    for _ in range(2):
        rounds = [_plan(planner, focus, lists) for _ in range(3)]
        assert all(len(batch) == 10 and set(batch[:3]) == set(CODES[:3]) for batch in rounds)
        assert Counter(s for batch in rounds for s in batch[3:]) == dict.fromkeys(CODES[3:24], 1)


def test_a_short_watchlist_is_asked_every_round():
    planner = Planner(LISTED, limit=100, batch=10)
    assert {tuple(_plan(planner, {"a": ["8299"]}, {"a": CODES[:4]})) for _ in range(3)} == {("8299", *CODES[:4])}


def test_unlisted_symbols_are_ignored():
    planner = Planner(LISTED, limit=100, batch=10)
    assert _plan(planner, {"a": ["9999"]}, {"a": ["9998"]}) == []
    assert planner.next_batch(Demand({"a": ["8299", "9999"]}, frozenset()), {}) == [("8299", "OTC")]


def test_watched_symbols_wait_while_focus_fills_the_batch():
    planner = Planner(LISTED, limit=100, batch=10)
    focus = {f"u{i}": [CODES[i]] for i in range(12)}
    rounds = [_plan(planner, focus, {"u0": CODES[50:60]}) for _ in range(6)]
    counts = Counter(s for batch in rounds for s in batch)
    assert set(counts) == set(CODES[:12]) and max(counts.values()) - min(counts.values()) <= 1
    assert CODES[50] in _plan(planner, {"u0": [CODES[0]]}, {"u0": CODES[50:60]})


def test_more_than_the_limit_rotates_instead_of_truncating():
    """300 檔自選：一個週期最多 100 檔，三個週期全部輪到。"""
    rotation = Rotation()
    seen: list[str] = []
    for cycle in range(3):
        asked = [s for _ in range(2) for s in rotation.pick({"a": CODES}, LISTED, 100, 50)]
        assert len(set(asked)) == 100, cycle
        seen += asked
    assert Counter(seen) == dict.fromkeys(CODES, 1)


def test_focus_and_watched_share_the_limit():
    planner = Planner(LISTED, limit=20, batch=10)
    focus = {f"u{i}": [CODES[i]] for i in range(5)}
    rounds = [_plan(planner, focus, {"u0": CODES[100:200]}) for _ in range(6)]
    cycles = [{*rounds[i][5:], *rounds[i + 1][5:], *rounds[i + 2][5:]} for i in (0, 3)]
    assert [len(c) for c in cycles] == [15, 15] and not cycles[0] & cycles[1]


@pytest.mark.parametrize("batch", [10, 50])
def test_accounts_share_the_room_whatever_their_length(batch):
    rotation = Rotation()
    lists = {"long": CODES[:200], "short": CODES[200:205], "middle": CODES[205:240]}
    first = [s for _ in range(100 // batch) for s in rotation.pick(lists, LISTED, 100, batch)]
    own = {name: len(set(first) & set(symbols)) for name, symbols in lists.items()}
    assert own == {"long": 60, "short": 5, "middle": 35}


def test_more_accounts_than_room_also_take_turns():
    rotation = Rotation()
    lists = {f"u{i}": CODES[2 * i : 2 * i + 2] for i in range(30)}
    batches = [rotation.pick(lists, LISTED, 10, 10) for _ in range(6)]
    assert Counter(s for batch in batches for s in batch) == dict.fromkeys(CODES[:60], 1)
    assert all(len({s for s in batch if s in own}) <= 1 for batch in batches for own in lists.values())


def test_a_changed_list_does_not_leave_the_old_members():
    rotation = Rotation()
    rotation.pick({"a": CODES[:80]}, LISTED, 100, 50)
    assert rotation.pick({"a": CODES[200:210]}, LISTED, 100, 50) == CODES[200:210]
