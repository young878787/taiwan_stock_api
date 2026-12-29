"""盤中時段與 15 分K 的切法（台北時間，一律 naive datetime）。"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

OPEN = time(9, 0)
CLOSE = time(13, 30)
# 輪詢時段：開盤前一分鐘到收盤後五分鐘（暫緩收盤的個股最晚 13:33 撮合）
POLL_FROM = time(8, 59)
POLL_UNTIL = time(13, 35)
# 收盤後補查到 `prices` 的截止時間（contracts/jobs.json），之後由官方日K 負責
CATCH_UP_UNTIL = time(16, 0)
STEP = timedelta(minutes=15)
BARS_PER_DAY = 18


def bar_start(moment: datetime) -> datetime | None:
    """所屬 K 棒的開始時刻；開盤前為 None。13:30 起的收盤撮合併入 13:15 那根。"""
    opened = datetime.combine(moment.date(), OPEN)
    if moment < opened:
        return None
    return opened + STEP * min((moment - opened) // STEP, BARS_PER_DAY - 1)


def bar_starts(day: date) -> list[datetime]:
    opened = datetime.combine(day, OPEN)
    return [opened + STEP * i for i in range(BARS_PER_DAY)]


def closing(day: date) -> datetime:
    return datetime.combine(day, CLOSE)
