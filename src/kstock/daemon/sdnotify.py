"""systemd 的 sd_notify 協定（標準庫 socket 實作）。沒有 `NOTIFY_SOCKET` 時什麼都不做。"""

from __future__ import annotations

import os
import socket

from kstock.obs import get_logger, log_event

_LOG = get_logger("scheduler", "sdnotify")


class Notifier:
    def __init__(self, address: str | None = None) -> None:
        """`address` 省略時讀環境變數 `NOTIFY_SOCKET`；`@` 開頭是 abstract socket。"""
        if address is None:
            address = os.environ.get("NOTIFY_SOCKET", "")
        self.address = "\0" + address[1:] if address.startswith("@") else address

    def send(self, message: str) -> bool:
        """送出一則 datagram；停用或失敗回 False（通知失敗不得影響主流程）。"""
        if not self.address:
            return False
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
                sock.setblocking(False)
                sock.sendto(message.encode("utf-8"), self.address)
        except OSError as exc:
            log_event(_LOG, "WARNING", "notify_failed", f"{type(exc).__name__}: {exc}", error_type="bug")
            return False
        return True

    def ready(self) -> bool:
        return self.send("READY=1")

    def watchdog(self) -> bool:
        return self.send("WATCHDOG=1")

    def stopping(self) -> bool:
        return self.send("STOPPING=1")

    def status(self, text: str) -> bool:
        return self.send(f"STATUS={text}")
