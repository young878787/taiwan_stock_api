"""誰正在看什麼：各分頁的訂閱，與每輪要查哪些標的。

- 訂閱以（帳號, client_id）區分，90 秒沒有重報就失效；全部失效時沒有任何標的要查。
- P0 是各頁的焦點，P1 是使用中自選清單的成員；同一檔同時出現時算 P0。全站合併去重，人數不影響請求數。
- 每輪先排 P0，剩餘名額給 P1。排不下時按帳號輪流取用、一輪一輪換，不固定截掉後面的標的。
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from kstock.live.universe import take_turns

FOCUS_TTL = timedelta(seconds=90)

Target = tuple[str, str]  # (代碼, 市場)
ListKey = tuple[str, str]  # (帳號, 清單)
Members = Callable[[Collection[ListKey]], Mapping[ListKey, Sequence[str]]]


@dataclass(frozen=True, slots=True)
class Subscription:
    symbol: str
    watchlist_id: str | None


@dataclass(frozen=True)
class Demand:
    """目前有效的需求；清單只有識別碼，成員到要排程時才查。"""

    focus: Mapping[str, Sequence[str]]  # 帳號 → 各頁的焦點
    lists: frozenset[ListKey]

    @property
    def focused(self) -> frozenset[str]:
        """正在看的代碼，不分帳號。"""
        return frozenset(s for own in self.focus.values() for s in own)


class Subscriptions:
    """不含鎖：由 `LiveService` 在鎖內使用。"""

    def __init__(self) -> None:
        self._pages: dict[tuple[str, str], tuple[Subscription, datetime]] = {}
        self._asked: dict[str, datetime] = {}  # 剛有人開始看、還沒查到的代碼 → 回報時刻

    def renew(self, user_id: str, client_id: str, wanted: Subscription, now: datetime) -> bool:
        """整份取代這一頁的需求；回傳需求是否改變（單純續期為 False）。"""
        key = (user_id, client_id)
        previous = self._pages.get(key)
        self._pages[key] = (wanted, now + FOCUS_TTL)
        fresh = previous is None or previous[1] <= now
        if fresh or previous[0].symbol != wanted.symbol:
            self._asked.setdefault(wanted.symbol, now)
        return fresh or previous[0] != wanted

    def answered(self, symbols: Iterable[str]) -> list[datetime]:
        """這些代碼查到了；回傳其中新焦點當初的回報時刻（每個焦點只算一次）。"""
        return [self._asked.pop(s) for s in symbols if s in self._asked]

    def active(self, now: datetime) -> Demand | None:
        """清掉過期的；沒有任何有效訂閱時為 None。"""
        self._pages = {key: page for key, page in self._pages.items() if page[1] > now}
        watched = {wanted.symbol for wanted, _ in self._pages.values()}
        self._asked = {s: at for s, at in self._asked.items() if s in watched}
        if not self._pages:
            return None
        focus: dict[str, list[str]] = {}
        for (user_id, _), (wanted, _) in self._pages.items():
            focus.setdefault(user_id, []).append(wanted.symbol)
        lists = {(user_id, page.watchlist_id) for (user_id, _), (page, _) in self._pages.items() if page.watchlist_id}
        return Demand(focus, frozenset(lists))


class Rotation:
    """一組標的的輪替：一個週期內每檔查一次，查完才開始下一個週期。

    一個週期最多 `limit` 檔。排不下時，下一個週期從最久沒查到的開始，所以超出上限的標的也輪得到。
    """

    def __init__(self) -> None:
        self._cycle = 0
        self._done: set[str] = set()  # 這個週期查過的
        self._last: dict[str, int] = {}  # 代碼 → 最近一次查到的週期

    def pick(self, wanted: Mapping[str, Sequence[str]], listed: Mapping[str, str], limit: int, slots: int) -> list[str]:
        """`wanted` 是帳號 → 代碼。回傳這一輪要查的，不超過 `slots`。"""
        everything = {s for symbols in wanted.values() for s in symbols if s in listed}
        slots = min(slots, limit, len(everything))
        self._done &= everything
        taken: dict[str, None] = {}
        while len(taken) < slots:
            room = min(slots - len(taken), limit - len(self._done))
            fresh = [s for s in self._ordered(wanted, listed) if s not in self._done and s not in taken][: max(room, 0)]
            taken.update(dict.fromkeys(fresh))
            self._done.update(fresh)
            if len(taken) < slots:
                self._next_cycle()
        return list(taken)

    def _ordered(self, wanted: Mapping[str, Sequence[str]], listed: Mapping[str, str]) -> list[str]:
        """每個帳號輪流取一檔；帳號之間與帳號之內都從最久沒查到的開始，同樣久的維持原順序。"""

        def age(symbol: str) -> int:
            return self._last.get(symbol, -1)

        queues = [sorted((s for s in symbols if s in listed), key=age) for symbols in wanted.values()]
        return take_turns(sorted((q for q in queues if q), key=lambda q: age(q[0])), listed)

    def _next_cycle(self) -> None:
        self._last.update(dict.fromkeys(self._done, self._cycle))
        self._cycle += 1
        self._done = set()


class Planner:
    """把有效需求排成一批請求；每個交易日重新開始。"""

    def __init__(self, listed: Mapping[str, str], *, limit: int, batch: int) -> None:
        self._listed = listed
        self._limit = limit
        self._batch = batch
        self._focus = Rotation()
        self._watched = Rotation()

    def next_batch(self, demand: Demand, members: Mapping[ListKey, Sequence[str]]) -> list[Target]:
        focused = demand.focused & self._listed.keys()
        first = self._focus.pick(demand.focus, self._listed, self._limit, self._batch)
        watched: dict[str, list[str]] = {}
        for (user_id, _), symbols in sorted(members.items()):
            watched.setdefault(user_id, []).extend(s for s in symbols if s not in focused)
        rest = self._watched.pick(
            watched, self._listed, max(self._limit - len(focused), 0), self._batch - len(first)
        )
        return [(symbol, self._listed[symbol]) for symbol in [*first, *rest]]
