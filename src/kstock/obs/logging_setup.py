"""日誌設定入口（HB-07：handler／formatter 只在這裡）。

- 檔案：`<log_dir>/<category>/<category>-YYYY-MM-DD.jsonl`，依台北日期切檔；以 O_APPEND
  一行一次寫入，多執行緒與多程序可同寫。
- 主控台（預設 stdout）：只收 WARNING 以上。
- 等級：`Settings.log_level`，`log_levels` 可分類覆寫；`audit`／`alert` 一律至少收 INFO（永久紀錄）。
- 未呼叫 `setup_logging` 時不寫檔；WARNING 以上在沒有其他 handler 時遮罩後印到 stderr。
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import TextIO

from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings
from kstock.obs.clock import Clock, now_taipei
from kstock.obs.formatter import (
    CATEGORIES,
    SEGMENT_RE,
    ConsoleFormatter,
    Masker,
    build_event,
    to_json_line,
)

_ALWAYS_INFO = ("audit", "alert")
_LEVELS = {name: getattr(logging, name) for name in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")}


class _Stamp(logging.Filter):
    """每筆紀錄只取一次時間，讓檔名日期、檔案與主控台的 `ts` 一致。"""

    def __init__(self, clock: Clock | None) -> None:
        super().__init__()
        self.clock = clock

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "kstock_ts"):
            record.kstock_ts = now_taipei(self.clock)
        return True


def _report_failure(record: logging.LogRecord, masker: Masker) -> None:
    """取代 logging 預設的 handleError：它會把未遮罩的訊息與參數印出來。"""
    exc = sys.exc_info()[1]
    detail = masker.text(f"{type(exc).__name__}: {exc}")
    sys.stderr.write(f"kstock.obs 日誌寫入失敗（{record.name}）：{detail}\n")


class _CategoryFileHandler(logging.Handler):
    """依分類與日期分檔。`Handler.handle` 持鎖呼叫 `emit`，本類別不需另外上鎖。"""

    def __init__(self, log_dir: Path, masker: Masker) -> None:
        super().__init__()
        self.log_dir = log_dir
        self.masker = masker
        self._files: dict[str, tuple[str, int]] = {}

    def emit(self, record: logging.LogRecord) -> None:
        try:
            event = build_event(record, self.masker)
            data = (to_json_line(event) + "\n").encode("utf-8", "backslashreplace")
            fd = self._fd(event["category"], event["ts"][:10])
            while data:
                data = data[os.write(fd, data) :]
        except Exception:
            self.handleError(record)

    def _fd(self, category: str, day: str) -> int:
        current = self._files.get(category)
        if current and current[0] == day:
            return current[1]
        folder = self.log_dir / category
        folder.mkdir(parents=True, exist_ok=True)
        fd = os.open(folder / f"{category}-{day}.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
        if current:
            os.close(current[1])
        self._files[category] = (day, fd)
        return fd

    def handleError(self, record: logging.LogRecord) -> None:
        _report_failure(record, self.masker)

    def close(self) -> None:
        with self.lock:
            for _, fd in self._files.values():
                os.close(fd)
            self._files.clear()
        super().close()


class _ConsoleHandler(logging.StreamHandler):
    def __init__(self, stream: TextIO, masker: Masker) -> None:
        super().__init__(stream)
        self.masker = masker
        self.setLevel(logging.WARNING)
        self.setFormatter(ConsoleFormatter(masker))

    def handleError(self, record: logging.LogRecord) -> None:
        _report_failure(record, self.masker)


class _FallbackHandler(logging.Handler):
    """尚未設定時的保底：行為同 logging 的 lastResort，但經過遮罩。"""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)

    def emit(self, record: logging.LogRecord) -> None:
        if logging.getLogger().handlers:
            return
        masker = Masker.from_settings(default_settings)
        try:
            sys.stderr.write(ConsoleFormatter(masker).format(record) + "\n")
        except Exception:
            _report_failure(record, masker)


_ROOT = logging.getLogger("kstock")
_FALLBACK = _FallbackHandler()
_installed: list[logging.Handler] = []
_ROOT.addHandler(_FALLBACK)


def _level(name: str) -> int:
    try:
        return _LEVELS[name.strip().upper()]
    except KeyError:
        raise ValueError(f"未知的日誌等級：{name!r}") from None


def _overrides(spec: str) -> dict[str, int]:
    result = {}
    for item in filter(None, (part.strip() for part in spec.split(","))):
        category, sep, level = item.partition(":")
        if not sep or category.strip() not in CATEGORIES:
            raise ValueError(f"日誌等級覆寫格式為 <分類>:<等級>：{item!r}")
        result[category.strip()] = _level(level)
    return result


def setup_logging(
    settings: Settings | None = None, clock: Clock | None = None, stream: TextIO | None = None
) -> None:
    """入口程式呼叫一次；重複呼叫會先移除前一次的 handler。設定值不合法時 raise ValueError。"""
    settings = settings or default_settings
    default, overrides = _level(settings.log_level), _overrides(settings.log_levels)
    shutdown_logging()
    masker = Masker.from_settings(settings)
    _ROOT.removeHandler(_FALLBACK)
    _ROOT.setLevel(default)
    _ROOT.propagate = False  # 避免 root 的其他 handler 印出未遮罩內容
    for category in CATEGORIES:
        level = overrides.get(category)
        if category in _ALWAYS_INFO:
            level = min(level or default, logging.INFO)
        if level:
            logging.getLogger(f"kstock.{category}").setLevel(level)
    stamp = _Stamp(clock)
    for handler in (_CategoryFileHandler(settings.log_dir, masker), _ConsoleHandler(stream or sys.stdout, masker)):
        handler.addFilter(stamp)
        _ROOT.addHandler(handler)
        _installed.append(handler)


def shutdown_logging() -> None:
    """移除本模組裝上的 handler 並關檔（停機與測試用）。"""
    while _installed:
        handler = _installed.pop()
        _ROOT.removeHandler(handler)
        handler.close()
    _ROOT.setLevel(logging.NOTSET)
    _ROOT.propagate = True
    for category in CATEGORIES:
        logging.getLogger(f"kstock.{category}").setLevel(logging.NOTSET)
    _ROOT.addHandler(_FALLBACK)


def get_logger(category: str, module: str | None = None) -> logging.Logger:
    """`kstock.<category>[.<module>]`；分類決定寫到哪個檔。"""
    if category not in CATEGORIES:
        raise ValueError(f"未知的日誌分類：{category!r}（可用：{', '.join(CATEGORIES)}）")
    if module is not None and not all(SEGMENT_RE.fullmatch(p) for p in module.split(".")):
        raise ValueError(f"module 只能用小寫英數與底線（以 . 分段）：{module!r}")
    return logging.getLogger(f"kstock.{category}" + (f".{module}" if module else ""))


def log_event(
    logger: logging.Logger,
    level: int | str,
    event: str,
    /,
    msg: str = "",
    *,
    exc_info=None,
    **fields,
) -> None:
    """記一筆事件。契約欄位（source、rows、symbol…）照名稱給；其他欄位自動放進 `extra`。"""
    levelno = _level(level) if isinstance(level, str) else level
    logger.log(levelno, msg, exc_info=exc_info, extra={"kstock_fields": {**fields, "event": event}}, stacklevel=2)
