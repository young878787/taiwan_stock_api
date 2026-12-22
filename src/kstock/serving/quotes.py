"""多檔最後交易日行情（觀察清單用）：直接讀服務層的 meta 與分塊尾端，與圖表畫的是同一份資料。

規則與欄位見契約 `api/quotes.schema.json`；黃金樣本 `contracts/fixtures/quotes/` 與前端 `quoteOf` 共用。
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from functools import lru_cache
from math import floor
from pathlib import Path

import polars as pl

from kstock.obs import get_logger, log_event
from kstock.serving import layout
from kstock.serving.kbr import decode_kbr1

AVERAGE_ROWS = 30

_log = get_logger("serving", "quotes")


def quote_of(dates: list[date], closes: list[float | None], volumes: list[float | None], meta: dict) -> dict:
    """依日期升冪、至少一列；`meta` 用到 `adjust_events` 與 `provisional_volume_date`。"""
    day, close, volume = dates[-1], closes[-1], volumes[-1]
    previous = _previous_close(closes)
    base, ex_dividend = None, False
    if previous is not None:
        base = closes[previous]
        since, until = dates[previous].isoformat(), day.isoformat()
        # 上次收盤之後（含停牌期間）生效的最後一個事件
        crossed = [e for e in meta["adjust_events"] if since < e["ex_date"] <= until]
        if crossed:
            base, ex_dividend = max(crossed, key=lambda e: e["ex_date"])["ref_price"], True
    # 四捨五入方式同前端 Math.round
    change = None if close is None or base is None else floor((close - base) * 10_000 + 0.5) / 10_000
    window = volumes[-1 - AVERAGE_ROWS : -1]
    known = len(window) == AVERAGE_ROWS and None not in window
    return {
        "date": day.isoformat(),
        "close": close,
        "base": base,
        "change": change,
        "change_pct": None if change is None else change / base * 100,
        "volume_shares": None if volume is None else round(volume),
        "avg_volume_30d_shares": sum(window) / AVERAGE_ROWS if known else None,
        "ex_dividend": ex_dividend,
        "provisional": day.isoformat() == meta["provisional_volume_date"],
    }


def _previous_close(closes: list[float | None]) -> int | None:
    return next((i for i in range(len(closes) - 2, -1, -1) if closes[i] is not None), None)


def _read(serve_dir: Path, meta: dict) -> tuple[list, list, list]:
    """由新到舊讀分塊，列數夠算均量且找得到前一個收盤就停（多數標的只需 tail）。"""
    dates: list[date] = []
    closes: list[float | None] = []
    volumes: list[float | None] = []
    for chunk in sorted(meta["chunks"], key=lambda c: c["last_date"], reverse=True):
        raw, _ = layout.chunk_files(serve_dir, chunk["url"].rsplit("/", 1)[-1])
        bars = decode_kbr1(raw.read_bytes()).select("date", "close", "volume_shares")
        columns = [bars[name].to_list() for name in bars.columns]
        dates, closes, volumes = (new + old for new, old in zip(columns, (dates, closes, volumes), strict=True))
        if len(dates) > AVERAGE_ROWS and _previous_close(closes) is not None:
            break
    return dates, closes, volumes


@lru_cache(maxsize=4096)
def _load(serve_dir: Path, symbol: str, _version: tuple[int, int]) -> dict | None:
    """分塊檔名即內容雜湊、meta 整檔替換，所以 meta 檔沒換結果就不變；每檔省下約 0.7 ms 解碼。"""
    meta = layout.load_meta(serve_dir, symbol)
    dates, closes, volumes = _read(serve_dir, meta) if meta else ([], [], [])
    return quote_of(dates, closes, volumes, meta) if dates else None


def latest_quotes(serve_dir: Path, symbols: Iterable[str]) -> tuple[list[dict], list[str]]:
    """（依 `symbols` 順序的行情, 沒有行情的代碼）；單檔的檔案壞掉只影響它自己。"""
    quotes, missing = [], []
    for symbol in symbols:
        quote = None
        try:
            stat = layout.meta_path(serve_dir, symbol).stat()
            quote = _load(serve_dir, symbol, (stat.st_ino, stat.st_mtime_ns))
        except FileNotFoundError as exc:
            if exc.filename and not str(exc.filename).endswith(".json"):  # meta 在、分塊不在
                _log_unreadable(symbol, exc)
        except (OSError, ValueError, KeyError, pl.exceptions.PolarsError) as exc:
            _log_unreadable(symbol, exc)
        if quote is None:
            missing.append(symbol)
        else:
            quotes.append({"symbol": symbol, **quote})
    return quotes, missing


def _log_unreadable(symbol: str, exc: Exception) -> None:
    log_event(
        _log, "ERROR", "quote_unreadable", f"{symbol} 的服務層檔案無法讀取：{exc}", symbol=symbol, error_type="bug"
    )
