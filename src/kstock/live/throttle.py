"""輪詢節流（純狀態機，時間由呼叫端給）。規則出處：計畫 2026-12-23「輪詢節流」。

- 失敗：間隔加倍，直到上限；連續 6 次成功才調快一級。不重試，等下一輪。
- 連續失敗 10 次：暫停 5 分鐘。
- 連續 3 次拿到同一份快照：間隔至少 10 秒，有新快照就恢復。
- 任何情況下，每 5 秒最多 2 次請求。
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta

FILL_INTERVAL_S = 30.0  # 補滿的市值前段
IDLE_INTERVAL_S = 15.0  # 沒有人開著看盤頁
SAME_INTERVAL_S = 10.0
SAME_LIMIT = 3
SPEED_UP_AFTER = 6
PAUSE_AFTER = 10
PAUSE = timedelta(minutes=5)
BURST = 2
BURST_WINDOW = timedelta(seconds=5)


class Throttle:
    def __init__(self, base_s: float, max_s: float) -> None:
        self._base_s = base_s
        self._max_s = max_s
        self._source_s = 0.0
        self._level = 0
        self._failures = 0
        self._successes = 0
        self._same = 0
        self._recent: deque[datetime] = deque(maxlen=BURST)
        self.paused_until: datetime | None = None

    def interval(self, *, watching: bool = True, fill: bool = False) -> float:
        """同一組兩次請求的間隔（秒）。"""
        seconds = FILL_INTERVAL_S if fill else self._base_s if watching else max(self._base_s, IDLE_INTERVAL_S)
        seconds = max(seconds, self._source_s, SAME_INTERVAL_S if self._same >= SAME_LIMIT else 0)
        return min(max(self._max_s, self._source_s), seconds * 2**self._level)

    def ready_at(self, due: datetime) -> datetime:
        """`due` 的請求實際可以送出的時刻（暫停與每 5 秒 2 次的上限）。"""
        if self.paused_until is not None:
            due = max(due, self.paused_until)
        if len(self._recent) == BURST:
            due = max(due, self._recent[0] + BURST_WINDOW)
        return due

    def sent(self, now: datetime) -> None:
        self._recent.append(now)
        if self.paused_until is not None and now >= self.paused_until:
            self.paused_until = None

    def succeeded(self, *, fresh: bool, source_interval_s: float = 0.0) -> None:
        self._source_s = source_interval_s
        self._failures = 0
        self._same = 0 if fresh else self._same + 1
        self._successes += 1
        if self._level and self._successes >= SPEED_UP_AFTER:
            self._level -= 1
            self._successes = 0

    def failed(self, now: datetime) -> bool:
        """回傳是否因此暫停。"""
        self._successes = 0
        self._failures += 1
        if self._base_s * 2**self._level < self._max_s:
            self._level += 1
        if self._failures < PAUSE_AFTER:
            return False
        self._failures = 0
        self.paused_until = now + PAUSE
        return True
