"""盤中名單的順序與分批、補滿的來源、昨收只取前一個交易日。"""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest
from live_support import DAY

from conftest import make_daily_bars

from kstock.live import universe
from kstock.models.schema import TABLE_DTYPES
from kstock.serving.layout import dumps, symbols_path, write_atomic

LISTED = {f"{1000 + i}": "TSE" for i in range(150)} | {"8299": "OTC"}
CODES = list(LISTED)
OTC = ("8299",)


def test_focus_then_watchlist_then_seen_then_ranked():
    plan = universe.make_plan(LISTED, ["8299"], [["1003", "8299", "9999"]], ["1005"], ["1000", "1003", "1001"], 5)
    assert plan.priority == (("8299", "OTC"), ("1003", "TSE"))  # 9999 沒有掛牌
    assert plan.fill == ((("1005", "TSE"), ("1000", "TSE"), ("1001", "TSE")),)


def test_watchlists_take_turns_so_a_long_one_cannot_fill_the_quota():
    long, short = CODES[:80], ["1002", "1100", "9999", "1101"]
    plan = universe.make_plan(LISTED, ["8299"], [long, [], short], [], CODES, 100)
    assert [s for s, _ in plan.priority][:8] == ["8299", "1000", "1002", "1001", "1100", "1003", "1101", "1004"]
    assert len(plan.priority) == 50


def test_batches_hold_at_most_fifty_and_the_total_is_capped():
    plan = universe.make_plan(LISTED, [], [CODES[:60]], [], CODES, 100)
    assert len(plan.priority) == 50 and [len(b) for b in plan.fill] == [50]
    small = universe.make_plan(LISTED, [], [CODES[:3]], [], CODES, 100)
    assert len(small.priority) == 3 and [len(b) for b in small.fill] == [50, 47]
    assert sum(len(b) for b in small.fill) + 3 == 100


def _daily(store, day: date, turnover: dict[str, float]) -> None:
    frames = [
        make_daily_bars(symbol, [day.isoformat()], [100.0], "OTC" if symbol in OTC else "TSE").with_columns(pl.lit(value).alias("turnover_twd"))
        for symbol, value in turnover.items()
    ]
    store.write_normalized("daily", pl.concat(frames))


def test_fill_falls_back_to_turnover_without_a_usable_snapshot(test_settings, store):
    _daily(store, DAY - timedelta(days=2), {"1101": 9e9})
    _daily(store, DAY - timedelta(days=1), {"2330": 5e9, "2317": 7e9, "0050": 9e9})
    assert universe.ranked_symbols(test_settings, DAY, 100) == ["2317", "2330"]  # 只取普通股


def test_fill_is_empty_without_recent_prices(test_settings, store):
    _daily(store, date(2026, 1, 5), {"2330": 5e9})
    assert universe.ranked_symbols(test_settings, DAY, 100) == []


@pytest.mark.parametrize(("age", "expected"), [(1, ["2317", "2330"]), (90, ["2330", "2317"])])
def test_market_cap_is_used_only_when_recent(test_settings, store, age, expected):
    snapshot = DAY - timedelta(days=age)
    _daily(store, snapshot, {"2330": 1.0, "2317": 2.0, "8299": 1.0})
    _daily(store, DAY - timedelta(days=1), {"2330": 9e9, "2317": 1e9})
    shares = [("2317", 9_000_000), ("2330", 5_000_000), ("8299", 1)]  # 排名需要兩市場同日的股數
    store.write_normalized(
        "issued_shares",
        pl.DataFrame(
            [{"symbol": s, "market": "OTC" if s in OTC else "TSE", "date": snapshot, "shares_issued": n,
              "source": "tpex" if s in OTC else "twse"} for s, n in shares],
            schema=TABLE_DTYPES["issued_shares"],
        ),
    )
    instruments = [
        {"symbol": s, "name": s, "market": "OTC" if s in OTC else "TSE", "industry": "半導體業", "list_date": None, "delist_date": None,
         "status": "active", "snapshot_date": DAY}
        for s, _ in shares
    ]
    store.write_reference_table("instrument", pl.DataFrame(instruments, schema=TABLE_DTYPES["instrument"]), ["symbol"])
    assert universe.ranked_symbols(test_settings, DAY, 2) == expected


def test_previous_close_only_from_the_previous_trading_day(test_settings, store):
    monday = date(2026, 12, 21)
    _daily(store, date(2026, 12, 18), {"2330": 1.0})  # 星期五
    _daily(store, date(2026, 12, 17), {"2317": 1.0})
    assert universe.previous_closes(test_settings, monday) == {"2330": 100.0}
    assert universe.previous_closes(test_settings, DAY) == {}


def test_markets_skip_delisted_and_emerging(test_settings):
    rows = [("2330", "TSE", "active"), ("8299", "OTC", "active"), ("2311", "TSE", "delisted"), ("7777", "EMG", "active")]
    document = {"symbols": [{"symbol": s, "market": m, "status": st} for s, m, st in rows]}
    assert universe.markets(test_settings) == {}
    write_atomic(symbols_path(test_settings.serve_dir), dumps(document))
    assert universe.markets(test_settings) == {"2330": "TSE", "8299": "OTC"}
