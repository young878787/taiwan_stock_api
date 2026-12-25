"""登入狀態巡查：SSE 連線開著的期間不會再經過 `Guard`，由這裡定期確認還有效。

本程序的登出與改密碼會直接斷線；這裡處理另一個程序（`kstock.ops user disable`）造成的失效與到期。
"""

from __future__ import annotations

import threading

from kstock.db import DatabaseUnavailable
from kstock.obs import classify, get_logger, log_event
from kstock.server.routers.user.events import EventHub
from kstock.userstate import Accounts

INTERVAL_S = 3.0
_log = get_logger("api", "auth")


class SessionWatch:
    def __init__(self, accounts: Accounts, hub: EventHub, interval_s: float = INTERVAL_S) -> None:
        self._accounts = accounts
        self._hub = hub
        self._interval_s = interval_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="kstock-session-watch", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(5.0)

    def _run(self) -> None:
        while not self._stop.wait(self._interval_s):
            try:
                self.check()
            except DatabaseUnavailable:
                continue  # 無法確認時保留連線：期間也沒有新的個人資料可送
            except Exception as exc:  # 巡查執行緒不得因單次錯誤消失
                log_event(_log, "ERROR", "session_watch_failed", f"{type(exc).__name__}: {exc}",
                          error_type=classify(exc), exc_info=exc)

    def check(self) -> None:
        if open_sessions := self._hub.sessions():
            self._hub.drop(open_sessions - self._accounts.live_sessions(open_sessions))
