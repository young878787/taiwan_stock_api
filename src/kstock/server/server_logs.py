"""把 uvicorn／asyncio 的紀錄改走 `kstock.obs`（分類 JSONL＋金鑰遮罩）。

它們原本不在 `kstock` logger 底下，例外會以未遮罩的原文印到 stderr。這裡以 logger filter
轉送後丟棄原紀錄；handler 與 formatter 仍只在 obs 設定（HB-07）。
"""

from __future__ import annotations

import logging

from kstock.obs import get_logger, log_event

SOURCES = ("uvicorn", "uvicorn.error", "uvicorn.asgi", "asyncio")
_log = get_logger("api", "server")


def _forward(record: logging.LogRecord) -> bool:
    log_event(
        _log,
        record.levelno,
        "server_log",
        record.getMessage(),
        exc_info=record.exc_info,
        source_logger=record.name,
    )
    return False


def capture() -> None:
    for name in SOURCES:
        logging.getLogger(name).addFilter(_forward)


def release() -> None:
    for name in SOURCES:
        logging.getLogger(name).removeFilter(_forward)
