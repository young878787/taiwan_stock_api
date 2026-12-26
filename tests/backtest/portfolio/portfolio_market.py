"""積木與完整回測測試用的合成市場：含停牌、下市、除息、分割、法人、融資與市值快照。固定種子。"""

from __future__ import annotations

import random
from datetime import date, timedelta

import polars as pl
from portfolio_support import seed_market, seed_table

from kstock.config.settings import Settings

START = date(2020, 1, 1)
DAYS = 260
SYMBOLS = [f"{1101 + i}" for i in range(12)] + ["0050"]


def sessions(count: int = DAYS) -> list[date]:
    days, day = [], START
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def _item(index: int, symbol: str, days: list[date], rng: random.Random) -> dict:
    price, rows, events = rng.uniform(20, 200), [], []
    for t, day in enumerate(days):
        if index == 3 and t > 150:  # 下市
            break
        if index == 4 and 80 <= t < 95:  # 停牌
            rows.append([day.isoformat(), None, None, None, None, "twse"])
            continue
        if t and rng.random() < 0.01:
            kind = "split" if index == 5 else "cash_dividend"
            reference = round(price / 4 if kind == "split" else price * 0.96, 2)
            events.append({"ex_date": day.isoformat(), "prev_close": round(price, 2), "ref_price": reference, "kind": kind})
            price = reference
        opened = price * (1 + rng.gauss(0.0004, 0.006))
        close = opened * (1 + rng.gauss(0.0006, 0.018))
        high, low = max(opened, close) * (1 + rng.random() * 0.01), min(opened, close) * (1 - rng.random() * 0.01)
        rows.append([day.isoformat(), *(round(v, 2) for v in (opened, high, low, close)), "twse"])
        price = rows[-1][4]
    return {"symbol": symbol, "category": "etf" if symbol == "0050" else "stock", "rows": rows, "events": events}


def _month(index: int) -> date:
    """2020-01 為 0。"""
    return date(2020 + index // 12, index % 12 + 1, 1)


def _revenue(days: list[date]) -> list[dict]:
    """2019-08 起每月一筆；最後一檔普通股完全沒有，另有遲交與負數。"""
    rows = []
    for i, symbol in enumerate(SYMBOLS[:11]):
        rng = random.Random(200 + i)
        for index in range(-5, 12):
            if (month := _month(index)) > days[-1]:
                break
            rows.append(
                {"symbol": symbol, "market": "TSE", "date": month, "revenue_twd": rng.randint(-50 if i == 2 else 50, 200) * 1_000_000,
                 "last_month_twd": rng.randint(0, 200) * 1_000_000, "last_year_twd": 100_000_000, "industry": "半導體業",
                 "first_seen": _month(index + 1) + timedelta(days=17) if (i + index) % 7 == 0 else None, "source": "twse_mops"}
            )
    return rows


def seed_everything(settings: Settings) -> list[date]:
    days = sessions()
    items = [_item(i, symbol, days, random.Random(i)) for i, symbol in enumerate(SYMBOLS)]
    seed_market(settings, {"sessions": [day.isoformat() for day in days], "symbols": items})
    chips, margin = [], []
    for i, symbol in enumerate(SYMBOLS):
        rng, balance = random.Random(100 + i), 500_000.0
        for day in days:
            flows = {f"{who}_{side}": float(rng.randint(0, 200_000)) for who in ("foreign", "investment_trust", "dealer") for side in ("buy", "sell")}
            chips.append({"symbol": symbol, "date": day, "source": "twse", **flows})
            balance = max(1000.0, balance * (1 + rng.gauss(0, 0.03)))
            margin.append({"symbol": symbol, "date": day, "margin_balance": balance, "short_balance": balance / 10, "source": "twse"})
    seed_table(settings, "institutional", chips)
    seed_table(settings, "margin", margin)
    shares = [
        {"symbol": symbol, "market": ("TSE", "OTC")[i % 2], "date": days[t], "shares_issued": 1_000_000 * (1 + (i * 7 + t) % 13), "source": "twse"}
        for t in range(0, DAYS, 60) for i, symbol in enumerate(SYMBOLS)
    ]
    seed_table(settings, "issued_shares", shares)
    seed_table(settings, "monthly_revenue", _revenue(days))
    return days


def copy_until(source: Settings, target: Settings, last: date) -> None:
    """複製快取檔，只留 `last` 以前的資料：模擬「當時只有這些資料」。"""
    for path in source.normalized_dir.rglob("*.parquet"):
        frame = pl.read_parquet(path, hive_partitioning=False)
        if path.parent.parent.name == "monthly_revenue":  # 次月 10 日以後才有
            frame = frame.filter(pl.col("date").dt.offset_by("1mo") + timedelta(days=9) <= last)
        for column in {"date", "ex_date"} & set(frame.columns):
            frame = frame.filter(pl.col(column) <= last)
        copied = target.normalized_dir / path.relative_to(source.normalized_dir)
        copied.parent.mkdir(parents=True, exist_ok=True)
        if frame.height:
            frame.write_parquet(copied)
