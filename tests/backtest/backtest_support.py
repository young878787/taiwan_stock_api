"""tests/backtest 共用：以合成資料種正本（daily／instrument／adj_event／index_daily）。"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import polars as pl

from kstock.config.settings import Settings
from kstock.models.schema import TABLE_DTYPES
from kstock.storage.market import MarketStore
from kstock.userstate import StrategySpec

REPO = Path(__file__).resolve().parents[2]


def make_settings(tmp_path: Path, **changes) -> Settings:
    return Settings(project_root=REPO, data_dir=tmp_path / "data", **changes)


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    day = start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def seed_daily(
    settings: Settings, symbol: str, days: list[date], close: list[float | None], *, source: str = "twse"
) -> None:
    frame = pl.DataFrame(
        {
            "symbol": [symbol] * len(days),
            "market": ["TSE"] * len(days),
            "date": days,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume_shares": [1000] * len(days),
            "turnover_twd": [1.0e6] * len(days),
            "trade_count": [1] * len(days),
            "source": [source] * len(days),
        },
        schema=TABLE_DTYPES["daily"],
    )
    MarketStore(settings_=settings).write_normalized("daily", frame)


def seed_instrument(settings: Settings, symbol: str, industry: str | None) -> None:
    frame = pl.DataFrame(
        [{"symbol": symbol, "name": "測試", "market": "TSE", "industry": industry, "status": "active"}],
        schema=TABLE_DTYPES["instrument"],
    )
    MarketStore(settings_=settings).write_reference_table("instrument", frame, ["symbol"])


def seed_events(settings: Settings, symbol: str, events: list[tuple[date, float, float]]) -> None:
    """events：(ex_date, prev_close, ref_price)。"""
    frame = pl.DataFrame(
        [
            {
                "symbol": symbol,
                "ex_date": ex_date,
                "prev_close": prev_close,
                "ref_price": ref_price,
                "kind": "cash_dividend",
                "source": "twse",
            }
            for ex_date, prev_close, ref_price in events
        ],
        schema=TABLE_DTYPES["adj_event"],
    )
    MarketStore(settings_=settings).write_normalized("adj_event", frame)


def seed_index(settings: Settings, values: dict[date, float], index_id: str = "TAIEX_TRI") -> None:
    frame = pl.DataFrame(
        [{"index_id": index_id, "date": day, "close": close, "source": "twse"} for day, close in values.items()],
        schema=TABLE_DTYPES["index_daily"],
    )
    MarketStore(settings_=settings).write_normalized("index_daily", frame)


def spec_of(template: str, params: dict, days: list[date], symbol: str = "2330", **changes) -> StrategySpec:
    return StrategySpec.model_validate(
        {
            "schema_version": 1,
            "template": template,
            "params": params,
            "symbol": symbol,
            "start": days[0].isoformat(),
            "end": days[-1].isoformat(),
            **changes,
        }
    )


def wave(count: int, base: float = 100.0) -> list[float]:
    """固定的鋸齒價格：讓各模板都有多筆進出（不用亂數，結果可重現）。"""
    steps = [3, 4, 2, -1, -5, -4, -3, 1, 2, 6, 5, -2, -6, -3, 4, 7, -1, -4, -2, 3]
    price, out = base, []
    for i in range(count):
        price += steps[i % len(steps)] * 0.5
        out.append(round(price, 2))
    return out
