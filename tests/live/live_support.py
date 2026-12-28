"""tests/live 共用：錄製的 MIS 回應、合成快照、假時鐘與假來源。"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from kstock.adapters.intraday.mis import MisReply, Snapshot

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http" / "mis"
TAIPEI = ZoneInfo("Asia/Taipei")
DAY = date(2026, 12, 23)  # 星期三


def recorded(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def at(clock: str, day: date = DAY) -> datetime:
    return datetime.combine(day, datetime.strptime(clock, "%H:%M:%S").time())


def snap(
    clock: str,
    price: float | None,
    volume: int,
    *,
    symbol: str = "2330",
    traded: str | None = None,
    open: float | None = 100.0,
    high: float | None = 100.0,
    low: float | None = 100.0,
    base: float | None = 99.0,
) -> Snapshot:
    """`volume` 是累計股數；`traded` 省略＝成交時刻等於快照時刻。"""
    traded_at = None if price is None else at(traded or clock)
    return Snapshot(symbol, at(clock), price, traded_at, open, high, low, base, volume)


class FakeClock:
    def __init__(self, clock: str, day: date = DAY) -> None:
        self.now = at(clock, day).replace(tzinfo=TAIPEI)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakeSource:
    """`reply(targets, now)` 回傳快照清單，或丟出例外；`generated` 是來源產生內容的時刻。"""

    def __init__(self, reply: Callable[[list[str], datetime], list[Snapshot]]) -> None:
        self.reply = reply
        self.generated: Callable[[datetime], datetime | None] = lambda now: None
        self.calls: list[tuple[datetime, list[str]]] = []
        self.closed = False

    def fetch(self, targets, at: datetime) -> MisReply:
        symbols = [symbol for symbol, _ in targets]
        self.calls.append((at, symbols))
        return MisReply(tuple(self.reply(symbols, at)), 5.0, self.generated(at))

    def close(self) -> None:
        self.closed = True
