"""台北時鐘。需要可測試的元件接受 `clock` 參數（回傳帶時區的 datetime），預設用系統時間。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
Clock = Callable[[], datetime]


def now_taipei(clock: Clock | None = None) -> datetime:
    """目前時間（Asia/Taipei）。`clock` 回傳 naive datetime 時拒絕，避免時區猜測。"""
    now = datetime.now(TAIPEI) if clock is None else clock()
    if now.utcoffset() is None:
        raise ValueError("時鐘必須回傳帶時區的 datetime")
    return now.astimezone(TAIPEI)


def isoformat_ms(value: datetime) -> str:
    """契約用的時間字串：ISO 8601、台北時區、毫秒。"""
    return now_taipei(lambda: value).isoformat(timespec="milliseconds")
