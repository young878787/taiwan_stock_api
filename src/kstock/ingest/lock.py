"""`<run_dir>/collector.lock`：寫入 Parquet 正本與 `data/serve` 的單一寫入者鎖（flock，設計文件 D10）。

daemon 啟動即持有到結束；手動寫入的程式（`kstock.ops rerun`、`kstock.backfill`）寫之前先拿同一把鎖::

    with collector_lock(settings):          # 預設等到拿到為止
        ...

鎖跟著檔案描述元：行程結束（含被 kill）核心自動釋放，鎖檔本身留著即可、不要刪。
放在 ingest 層是因為 `backfill` 不得 import 組裝層（HB-09）。僅支援 POSIX。
"""

from __future__ import annotations

import fcntl
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from kstock.config.settings import Settings
from kstock.obs import get_logger, log_event

LOCK_NAME = "collector.lock"
_LOG = get_logger("ingest", "lock")


class LockBusy(RuntimeError):
    """鎖被別人持有（不等待，或等到逾時）。"""


def lock_path(settings: Settings) -> Path:
    return Path(settings.run_dir) / LOCK_NAME


class FileLock:
    """flock 檔案鎖；同一台機器上只有一個行程能持有。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    def acquire(self) -> bool:
        """不阻塞；拿到（或已持有）回 True。"""
        if self._fd is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o640)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is None:
            return
        os.close(self._fd)  # 關閉即解鎖
        self._fd = None


class CollectorLock(FileLock):
    """需要自己控制生命週期時用（daemon 的非同步等待）；一般情況用 `collector_lock`。"""

    def __init__(self, settings: Settings) -> None:
        super().__init__(lock_path(settings))


def is_locked(settings: Settings) -> bool:
    """目前是否有人持有（瞬間值，只供顯示與測試）。"""
    lock = CollectorLock(settings)
    if lock.acquire():
        lock.release()
        return False
    return True


@contextmanager
def collector_lock(
    settings: Settings,
    *,
    wait: bool = True,
    timeout: float | None = None,
    poll_s: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> Iterator[Path]:
    """持有 collector 鎖的區段。`wait=False` 或等超過 `timeout` 秒時 raise `LockBusy`。"""
    lock = CollectorLock(settings)
    if not lock.acquire():
        if not wait:
            raise LockBusy(f"collector 鎖被占用：{lock.path}")
        log_event(_LOG, "INFO", "lock_waiting", "等待 collector 鎖")
        started = monotonic()
        while not lock.acquire():
            if timeout is not None and monotonic() - started >= timeout:
                raise LockBusy(f"等待 collector 鎖超過 {timeout:g} 秒：{lock.path}")
            sleep(poll_s)
        log_event(_LOG, "INFO", "lock_acquired", "已取得 collector 鎖")
    try:
        yield lock.path
    finally:
        lock.release()
