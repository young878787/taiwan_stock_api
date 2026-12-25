"""登入防猜：同一個帳號在 `WINDOW_S` 內錯 `LIMIT` 次就暫停登入。

只記在記憶體（API 只有一個程序）；帳號存不存在都一樣計數，不洩漏哪些帳號存在。
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable

LIMIT = 5
WINDOW_S = 15 * 60.0


class LoginThrottle:
    def __init__(self, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._attempts: dict[str, list[float]] = {}

    def admit(self, key: str) -> int | None:
        """可以嘗試時先記一次並回 None（同時送多個請求也不會超過上限）；否則回還要等幾秒。"""
        now = self._monotonic()
        with self._lock:
            recent = {k: kept for k, times in self._attempts.items() if (kept := [t for t in times if now - t < WINDOW_S])}
            self._attempts = recent
            times = recent.setdefault(key, [])
            if len(times) >= LIMIT:
                return max(1, math.ceil(WINDOW_S - (now - times[0])))
            times.append(now)
            return None

    def clear(self, key: str) -> None:
        """密碼正確：從頭計數。"""
        with self._lock:
            self._attempts.pop(key, None)
