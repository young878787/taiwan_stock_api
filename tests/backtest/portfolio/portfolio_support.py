"""投組回測測試共用：把黃金樣本或合成行情寫進正本，並接上參考實作。"""

from __future__ import annotations

import json
import sys
from datetime import date
from functools import cache
from pathlib import Path

import polars as pl

from kstock.config.settings import Settings
from kstock.models.schema import TABLE_DTYPES
from kstock.storage.market import MarketStore

REPO = Path(__file__).resolve().parents[3]
CONTRACTS = REPO / "contracts"
sys.path.insert(0, str(CONTRACTS / "tools"))  # 參考實作只給測試用（HB-14）

INDUSTRY = {"stock": "半導體業", "etf": "ETF", "bond_etf": "ETF", "etn": "ETN"}


def make_settings(tmp_path: Path, **changes) -> Settings:
    return Settings(project_root=REPO, data_dir=tmp_path / "data", **changes)


@cache
def golden() -> dict[str, dict]:
    files = sorted((CONTRACTS / "fixtures" / "backtest").glob("*.json"))
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in files}


def _frame(rows: list[dict], table: str) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=TABLE_DTYPES[table])


def seed_market(settings: Settings, market: dict, *, volume: int = 1_000_000) -> None:
    """`market` 與黃金樣本同格式：sessions、symbols（rows、events、category）。基準指數每天都有值。"""
    daily, events, instruments = [], [], []
    for item in market["symbols"]:
        symbol = item["symbol"]
        instruments.append(
            {"symbol": symbol, "name": f"公司{symbol}", "market": "TSE", "industry": INDUSTRY[item["category"]], "status": "active"}
        )
        for day, opened, high, low, close, source in item["rows"]:
            daily.append(
                {"symbol": symbol, "market": "TSE", "date": date.fromisoformat(day), "open": opened, "high": high, "low": low,
                 "close": close, "volume_shares": volume if close else 0, "turnover_twd": (close or 0.0) * volume,
                 "trade_count": 1, "source": source}
            )
        for event in item["events"]:
            events.append(
                {"symbol": symbol, "ex_date": date.fromisoformat(event["ex_date"]), "prev_close": event["prev_close"],
                 "ref_price": event["ref_price"], "kind": event.get("kind", "cash_dividend"), "source": "twse"}
            )
    store = MarketStore(settings_=settings)
    store.write_normalized("daily", _frame(daily, "daily"))
    store.write_reference_table("instrument", _frame(instruments, "instrument"), ["symbol"])
    if events:
        store.write_normalized("adj_event", _frame(events, "adj_event"))
    seed_index(settings, {date.fromisoformat(day): 10_000.0 + i for i, day in enumerate(market["sessions"])})


def seed_index(settings: Settings, values: dict[date, float]) -> None:
    rows = [{"index_id": "TAIEX_TRI", "date": day, "close": close, "source": "twse"} for day, close in values.items()]
    MarketStore(settings_=settings).write_normalized("index_daily", _frame(rows, "index_daily"))


def seed_table(settings: Settings, table: str, rows: list[dict]) -> None:
    MarketStore(settings_=settings).write_normalized(table, _frame(rows, table))
