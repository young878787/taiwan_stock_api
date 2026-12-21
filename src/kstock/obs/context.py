"""執行脈絡：以 contextvars 帶 `run_id`／`job`／`request_id`／`trade_date`，formatter 自動寫進事件。

`asyncio` task 與 `asyncio.to_thread` 會沿用脈絡；自行開 `Thread`／`ThreadPoolExecutor.submit`
時要用 `contextvars.copy_context().run`。子程序不會沿用，要把 `current_context()` 傳過去重建。
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime

from kstock.obs.clock import now_taipei

_VARS: dict[str, ContextVar] = {
    name: ContextVar(f"kstock_{name}", default=None) for name in ("run_id", "job", "request_id", "trade_date")
}


def current_context() -> dict:
    """目前脈絡中有值的欄位。"""
    return {name: var.get() for name, var in _VARS.items() if var.get() is not None}


def new_run_id(job: str | None = None, now: datetime | None = None) -> str:
    """`r-YYYYMMDD[-job]-<8 hex>`；可直接當資料夾名稱（payloads/<run_id>/）。"""
    stamp = now_taipei() if now is None else now_taipei(lambda: now)
    parts = ["r", f"{stamp:%Y%m%d}", job, secrets.token_hex(4)]
    return "-".join(p for p in parts if p)


@contextmanager
def _bind(**values) -> Iterator[None]:
    """只覆寫有給值的欄位，離開時還原。"""
    tokens = [(_VARS[name], _VARS[name].set(value)) for name, value in values.items() if value is not None]
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


@contextmanager
def run_context(
    job: str | None = None,
    run_id: str | None = None,
    trade_date: date | None = None,
    request_id: str | None = None,
) -> Iterator[str]:
    """一次工作執行的脈絡，回傳 `run_id`（未給就新產生）。未給的其他欄位沿用外層。"""
    run_id = run_id or new_run_id(job)
    with _bind(job=job, run_id=run_id, trade_date=trade_date, request_id=request_id):
        yield run_id


@contextmanager
def request_context(request_id: str | None = None) -> Iterator[str]:
    """一個 API 請求的脈絡，回傳 `request_id`（未給就新產生）。"""
    request_id = request_id or secrets.token_hex(16)
    with _bind(request_id=request_id):
        yield request_id
