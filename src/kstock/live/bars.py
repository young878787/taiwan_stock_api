"""快照 → 當日行情與 15 分K（記憶體，單一交易日）。

規則：

- 快照的時間或累計量倒退就整筆丟棄（來源的快取會送回較舊的內容）。
- 量＝累計量的差，歸到成交時刻所在的那根；`trade` 停在舊成交時歸到這一檔快照時刻那根。
  那根還沒有已知成交價時量先保留，併入下一筆有價格的更新，不編造價格。
- 日高低被刷新時，補進這次成交所在的那根。
- 來源的 `trade` 常落後累計量一兩分鐘（2026-12-23 實錄），所以根內的收盤是「已知的最近成交價」。
- 當日第一筆成交直接採用官方的開高低。
- 兩次快照相隔超過 `GAP` 且期間有成交：相關的 K 棒標 `complete=False`；跨棒時該段的量與高低
  無法歸屬，不分配。
- 沒有成交的時段沒有 K 棒。
- 收盤後補查的快照（`close`）只當報價，不組 K 棒，也不改變已組好的 K 棒與涵蓋範圍（ADR 0021）。

以相同順序重播同一批快照會得到相同結果：重啟接續與收盤入庫都靠這一點。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from kstock.adapters.intraday.mis import Snapshot
from kstock.live.session import OPEN, STEP, bar_start, closing

GAP = timedelta(minutes=3)


@dataclass(slots=True)
class Bar:
    time: datetime  # 開始時刻
    open: float
    high: float
    low: float
    close: float
    volume_shares: int = 0
    complete: bool = True

    def include(self, prices: Iterable[float]) -> None:
        for price in prices:
            self.high, self.low = max(self.high, price), min(self.low, price)


@dataclass(frozen=True, slots=True)
class Applied:
    changed: tuple[Snapshot, ...] = ()
    seen: tuple[str, ...] = ()  # 確認到 `covered` 為止沒有變動的代碼（被丟棄的舊快照不算）


@dataclass(slots=True)
class _Track:
    last: Snapshot
    covered: datetime  # 已知行情到這個時刻為止
    bars: dict[datetime, Bar] = field(default_factory=dict)
    broken: set[datetime] = field(default_factory=set)
    # 已知有成交、但所在的那根還沒有成交價可用
    pending_shares: int = 0
    pending_prices: list[float] = field(default_factory=list)
    price: float | None = None
    price_time: datetime | None = None


class DayBook:
    def __init__(self, day: date) -> None:
        self.day = day
        self.as_of: datetime | None = None
        self._tracks: dict[str, _Track] = {}
        self._closed: dict[str, tuple[Snapshot, datetime]] = {}  # 收盤後補查的報價與確認到的時刻

    @property
    def symbols(self) -> list[str]:
        return list(self._tracks)

    def apply(self, snapshots: Iterable[Snapshot], covered: datetime | None = None) -> Applied:
        """套用同一個回應的快照。

        `covered` 是這個回應涵蓋到的時刻；省略＝其中最新的快照時間（冷門股自己的時間會停在上一筆變動）。
        """
        today = [s for s in snapshots if s.time.date() == self.day]
        if covered is None:
            covered = max((s.time for s in today), default=None)
        if covered is None or covered.date() != self.day:
            return Applied()
        self.as_of = covered if self.as_of is None else max(self.as_of, covered)
        changed, seen = [], []
        for snapshot in today:
            outcome = self._apply_one(snapshot, covered)
            if outcome is not None:
                (changed if outcome else seen).append(snapshot)
        return Applied(tuple(changed), tuple(s.symbol for s in seen))

    def cover(self, symbols: Iterable[str], covered: datetime) -> None:
        """這些代碼到 `covered` 為止沒有變動（重播留檔用；留檔只記有變動的快照）。"""
        self.as_of = covered if self.as_of is None else max(self.as_of, covered)
        for symbol in symbols:
            if (track := self._tracks.get(symbol)) is not None:
                track.covered = max(track.covered, covered)

    def close(self, snapshots: Iterable[Snapshot], covered: datetime | None) -> Applied:
        """收盤後補查：只更新報價。`covered` 是這個回應涵蓋到的時刻。"""
        if covered is None or covered.date() != self.day:
            return Applied()
        self.as_of = covered if self.as_of is None else max(self.as_of, covered)
        changed, seen = [], []
        for now in snapshots:
            last = self.snapshot(now.symbol)
            if now.time.date() != self.day or (
                last is not None and (now.time < last.time or now.volume_shares < last.volume_shares)
            ):
                continue
            (seen if now == last else changed).append(now)
            self._closed[now.symbol] = (now, max(covered, self.covered(now.symbol) or covered))
        return Applied(tuple(changed), tuple(s.symbol for s in seen))

    def _apply_one(self, now: Snapshot, covered: datetime) -> bool | None:
        """有變動 True、沒變動 False、舊快照丟棄 None。"""
        track = self._tracks.get(now.symbol)
        if track is None:
            opened = datetime.combine(self.day, OPEN)
            # 第一根還沒走完：等同從開盤前就開始看
            from_open = covered < opened + STEP
            start = replace(now, volume_shares=0 if from_open else now.volume_shares)
            track = self._tracks[now.symbol] = _Track(last=start, covered=opened if from_open else covered)
            if not from_open and now.volume_shares > 0:
                track.broken.add(bar_start(covered))
            here = bar_start(covered)
        elif now.time < track.last.time or now.volume_shares < track.last.volume_shares:
            return None
        elif now == track.last:
            if covered <= track.covered:
                return None
            track.covered = covered
            return False
        else:
            # 同一份回應裡各檔的新舊不一：整體較舊、這一檔卻較新時照收，以它自己的時間為準
            here = bar_start(now.time)
        if here is not None:
            self._trade(track, now, here)
        track.last, track.covered = now, max(covered, track.covered)
        return True

    @staticmethod
    def _trade(track: _Track, now: Snapshot, here: datetime) -> None:
        last = track.last
        added = now.volume_shares - last.volume_shares
        first = last.volume_shares == 0 and added > 0
        previous = min(bar_start(track.covered) or here, here)
        lost = False  # 這段成交跨了好幾根，分不出各屬哪一根
        if added > 0 and now.time - track.covered > GAP and not (first and previous == here):
            track.broken.update(_span(previous, here))
            lost = previous != here
        if added > 0 and not lost:
            track.pending_shares += added
            track.pending_prices += _extremes(last, now, first)

        target = here
        if now.price is not None and (now.price, now.price_time) != (track.price, track.price_time) and (
            track.price_time is None or now.price_time >= track.price_time
        ):
            track.price, track.price_time = now.price, now.price_time
            at = bar_start(now.price_time)
            # 半途才開始看：更早的那根沒有觀察到，不補畫
            if at is not None and (added > 0 or at == here):
                target = at
                bar = track.bars.get(at)
                if bar is None:
                    opened = now.open if first and not lost and now.open is not None else now.price
                    bar = track.bars[at] = Bar(at, opened, opened, opened, opened)
                bar.close = now.price
                bar.include([now.price])
        bar = track.bars.get(target)
        if bar is not None:
            bar.volume_shares += track.pending_shares
            bar.include(track.pending_prices)
            track.pending_shares, track.pending_prices = 0, []

    # ---------------------------------------------------------------- 讀取

    def snapshot(self, symbol: str) -> Snapshot | None:
        if symbol in self._closed:
            return self._closed[symbol][0]
        track = self._tracks.get(symbol)
        return None if track is None else track.last

    def covered(self, symbol: str) -> datetime | None:
        """這一檔的行情已確認到哪個時刻。"""
        if symbol in self._closed:
            return self._closed[symbol][1]
        track = self._tracks.get(symbol)
        return None if track is None else track.covered

    def price(self, symbol: str) -> float | None:
        """最近一筆成交價（試撮期間維持上一筆）。"""
        if symbol in self._closed and (price := self._closed[symbol][0].price) is not None:
            return price
        track = self._tracks.get(symbol)
        return None if track is None else track.price

    def bars(self, symbol: str, *, final: bool = False) -> list[Bar]:
        """依時間升冪。`final`：當日已結束，行情沒有看到收盤的話，最後看到的那根起都不完整。"""
        track = self._tracks.get(symbol)
        if track is None:
            return []
        broken = set(track.broken)
        end = closing(self.day)
        if final and track.covered < end:
            broken.update(_span(bar_start(track.covered) or track.covered, bar_start(end)))
        return [
            replace(bar, complete=bar.time not in broken) for bar in sorted(track.bars.values(), key=lambda b: b.time)
        ]

    def whole_day(self, symbol: str) -> bool:
        """從開盤看到收盤，中間沒有缺漏。"""
        track = self._tracks.get(symbol)
        return track is not None and not track.broken and track.covered >= closing(self.day)


def _extremes(last: Snapshot, now: Snapshot, first: bool) -> list[float]:
    """這段期間確定出現過的價格：當日首筆用官方開高低，之後只取被刷新的日高、日低。"""
    if first:
        return [p for p in (now.open, now.high, now.low) if p is not None]
    prices = []
    if now.high is not None and (last.high is None or now.high > last.high):
        prices.append(now.high)
    if now.low is not None and (last.low is None or now.low < last.low):
        prices.append(now.low)
    return prices


def _span(first: datetime, last: datetime) -> list[datetime]:
    return [first + STEP * i for i in range((last - first) // STEP + 1)]
