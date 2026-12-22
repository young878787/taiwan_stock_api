"""市值排名：快照日同日的收盤 × 發行股數、普通股篩選、行情覆蓋檢查、無前視。"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from kstock.models.schema import TABLE_DTYPES
from kstock.storage.parquet import ParquetStore
from kstock.universe.market_cap import NoUsableSnapshot, membership, rank_market_cap

JAN, FEB, MAR = date(2026, 1, 30), date(2026, 2, 26), date(2026, 3, 31)
TSE = tuple(f"{code}" for code in range(2301, 2321))  # 20 檔上市普通股
OTC = tuple(f"{code}" for code in range(6101, 6121))  # 20 檔上櫃普通股


class Market:
    def __init__(self, store: ParquetStore) -> None:
        self.store = store

    def shares(self, day: date, values: dict[str, int], market: str = "TSE") -> None:
        source = "twse" if market == "TSE" else "tpex"
        rows = [{"symbol": s, "market": market, "date": day, "shares_issued": n, "source": source}
                for s, n in values.items()]
        self.store.write_normalized("issued_shares", pl.DataFrame(rows, schema=TABLE_DTYPES["issued_shares"]))

    def prices(self, day: date, values: dict[str, float | None], market: str = "TSE") -> None:
        rows = [{"symbol": s, "market": market, "date": day, "open": c, "high": c, "low": c, "close": c,
                 "volume_shares": 0 if c is None else 1000, "turnover_twd": 0.0, "trade_count": 0,
                 "source": "twse" if market == "TSE" else "tpex"} for s, c in values.items()]
        self.store.write_normalized("daily", pl.DataFrame(rows, schema=TABLE_DTYPES["daily"]))

    def instruments(self, values: dict[str, str]) -> None:
        rows = [{"symbol": s, "name": f"公司{s}", "market": "TSE", "industry": industry, "list_date": None,
                 "delist_date": None, "status": "active", "snapshot_date": date(2026, 3, 1)}
                for s, industry in values.items()]
        frame = pl.DataFrame(rows, schema=TABLE_DTYPES["instrument"])
        self.store.write_reference_table("instrument", frame, ["symbol"])

    def snapshot(self, day: date, price: float = 10.0) -> None:
        """兩市場各 20 檔：股數依代碼遞增（上櫃較小），股價同一個。"""
        self.shares(day, {s: (100 + i) * 1_000_000 for i, s in enumerate(TSE)})
        self.shares(day, {s: (50 + i) * 1_000_000 for i, s in enumerate(OTC)}, "OTC")
        self.prices(day, dict.fromkeys(TSE, price))
        self.prices(day, dict.fromkeys(OTC, price), "OTC")


@pytest.fixture
def market(test_settings) -> Market:
    return Market(ParquetStore(settings_=test_settings))


def _symbols(ranking) -> list[str]:
    return ranking.items["symbol"].to_list()


def test_ranks_by_close_times_shares_with_symbol_as_tie_breaker(market):
    market.snapshot(JAN)
    market.prices(JAN, {"2301": 1000.0})
    market.shares(JAN, {"2318": 119_000_000, "2302": 119_000_000})
    ranking = rank_market_cap(market.store, limit=4)
    assert ranking.as_of == JAN and ranking.eligible_count == 40
    assert _symbols(ranking) == ["2301", "2302", "2318", "2320"]  # 後三檔同市值 → 代碼升冪
    top = ranking.items.row(0, named=True)
    assert (top["rank"], top["close"], top["shares_issued"], top["price_date"]) == (1, 1000.0, 100_000_000, JAN)
    assert top["market_cap_twd"] == 1000.0 * 100_000_000 and top["market"] == "TSE"


def test_split_month_uses_price_and_shares_of_the_same_day(market):
    """2301 一拆十：2 月快照股數 ×10、股價 ÷10，市值不變；不得拿舊股數乘新價或反過來。"""
    market.snapshot(JAN)
    market.prices(JAN, {"2301": 1000.0})
    market.snapshot(FEB)
    market.shares(FEB, {"2301": 1_000_000_000})
    market.prices(FEB, {"2301": 100.0})
    for as_of in (JAN, FEB):
        top = rank_market_cap(market.store, as_of, limit=1).items.row(0, named=True)
        assert (top["symbol"], top["market_cap_twd"]) == ("2301", 100_000_000_000.0)


def test_later_data_never_changes_an_earlier_ranking(market):
    market.snapshot(JAN)
    before = rank_market_cap(market.store, date(2026, 2, 10), limit=40)
    market.snapshot(FEB, price=999.0)
    market.shares(FEB, {"2301": 9_000_000_000})
    market.prices(date(2026, 2, 9), {"2302": 5000.0})  # 快照日之後的價格
    after = rank_market_cap(market.store, date(2026, 2, 10), limit=40)
    assert after.as_of == before.as_of == JAN and after.items.equals(before.items)
    assert rank_market_cap(market.store, date(2026, 1, 30), limit=40).items.equals(before.items)


def test_missing_price_falls_back_within_thirty_calendar_days_only(market):
    market.snapshot(FEB)
    market.prices(date(2026, 1, 27), {"2320": 500.0})  # 快照日前 30 天
    market.prices(date(2026, 1, 26), {"2319": 500.0})  # 31 天
    market.prices(FEB, {"2320": None, "2319": None})  # 當天有行情列但無成交價
    ranking = rank_market_cap(market.store, limit=40)
    assert _symbols(ranking)[0] == "2320" and "2319" not in _symbols(ranking)
    assert ranking.items.row(0, named=True)["price_date"] == date(2026, 1, 27)
    assert ranking.eligible_count == 39


def test_low_quote_coverage_skips_to_the_previous_snapshot_and_membership_logs_it(market, caplog):
    market.snapshot(JAN)
    market.shares(FEB, {s: 100_000_000 for s in TSE})
    market.shares(FEB, {s: 50_000_000 for s in OTC}, "OTC")
    market.prices(FEB, dict.fromkeys(TSE, 10.0))
    market.prices(FEB, dict.fromkeys(OTC[:18], 10.0), "OTC")  # 上櫃 90%；30 天內雖有舊價也不算
    ranking = rank_market_cap(market.store)
    assert ranking.as_of == JAN and ranking.skipped == (FEB,)
    assert rank_market_cap(market.store, market="TSE").as_of == JAN  # 任一市場不足，整個快照不用
    with caplog.at_level("WARNING"):
        members = membership(market.store, JAN, date(2026, 3, 31))
    assert members["snapshot_date"].unique().to_list() == [JAN]
    assert any(FEB.isoformat() in r.getMessage() for r in caplog.records)
    market.prices(FEB, {OTC[18]: 10.0}, "OTC")  # 19/20 = 95% → 可用
    assert rank_market_cap(market.store).as_of == FEB


def test_snapshot_needs_shares_from_both_markets(market):
    market.snapshot(JAN)
    market.shares(FEB, {s: 1_000_000 for s in TSE})
    market.prices(FEB, dict.fromkeys(TSE, 10.0))
    assert rank_market_cap(market.store).as_of == JAN


def test_no_usable_snapshot_raises_and_reports_the_first_usable_one(market):
    with pytest.raises(NoUsableSnapshot) as empty:
        rank_market_cap(market.store)
    assert empty.value.first_available is None
    market.shares(JAN, {s: 1_000_000 for s in TSE})
    market.shares(JAN, {s: 1_000_000 for s in OTC}, "OTC")  # 有股數、沒行情
    with pytest.raises(NoUsableSnapshot):
        rank_market_cap(market.store)
    with pytest.raises(NoUsableSnapshot):
        membership(market.store, JAN, FEB)
    market.snapshot(FEB)
    with pytest.raises(NoUsableSnapshot) as early:
        rank_market_cap(market.store, date(2026, 2, 1))
    assert early.value.first_available == FEB


def test_only_common_stocks_are_ranked(market):
    market.snapshot(JAN)
    excluded = {"0050": "ETF", "00878": "ETF", "0015": "其他", "2881A": "金融保險", "9103": "存託憑證",
                "9110": "其他", "910322": "存託憑證", "01001T": "受益證券", "020000": "ETN", "1234": "受益證券",
                "1235": "存託憑證", "1236": "上櫃ETF", "1237": "指數投資證券(ETN)"}
    market.instruments({**excluded, "2301": "半導體業", "2302": "創新板股票"})
    market.shares(JAN, dict.fromkeys(excluded, 10**12))
    market.prices(JAN, dict.fromkeys(excluded, 1000.0))
    ranking = rank_market_cap(market.store, limit=500)
    assert set(_symbols(ranking)) == set(TSE) | set(OTC)
    row = ranking.items.filter(pl.col("symbol") == "2301").row(0, named=True)
    assert (row["name"], row["industry"]) == ("公司2301", "半導體業")
    unknown = ranking.items.filter(pl.col("symbol") == "2303").row(0, named=True)
    assert (unknown["name"], unknown["industry"]) == ("2303", None)


def test_delisted_stock_without_industry_stays_in_historical_snapshot(market):
    market.instruments({s: "半導體業" for s in TSE})
    market.snapshot(JAN)
    market.shares(JAN, {"1505": 10**12})
    market.prices(JAN, {"1505": 10.0})
    market.snapshot(FEB)
    assert _symbols(rank_market_cap(market.store, JAN, limit=1)) == ["1505"]
    assert "1505" not in _symbols(rank_market_cap(market.store, FEB, limit=500))


def test_market_filter_uses_the_market_on_the_snapshot_day(market):
    market.snapshot(JAN)
    market.snapshot(FEB)
    market.shares(FEB, {"6120": 10**12})  # 轉上市
    market.prices(FEB, {"6120": 10.0})
    old = rank_market_cap(market.store, JAN, limit=500, market="OTC")
    new = rank_market_cap(market.store, FEB, limit=500, market="TSE")
    assert "6120" in _symbols(old) and _symbols(new)[0] == "6120"
    assert new.items["rank"][0] == 1 and new.eligible_count == 21
    assert rank_market_cap(market.store, FEB, market="OTC").eligible_count == 19
    with pytest.raises(ValueError):
        rank_market_cap(market.store, market="EMG")


def test_membership_includes_the_latest_snapshot_before_start(market):
    for day in (JAN, FEB, MAR):
        market.snapshot(day)
    members = membership(market.store, date(2026, 2, 27), date(2026, 3, 31), top_n=3)
    assert members.columns == ["snapshot_date", "rank", "symbol", "market", "close", "shares_issued", "market_cap_twd"]
    assert dict(members.schema) == {
        "snapshot_date": pl.Date, "rank": pl.Int64, "symbol": pl.Utf8, "market": pl.Utf8, "close": pl.Float64,
        "shares_issued": pl.Int64, "market_cap_twd": pl.Float64,
    }
    assert members["snapshot_date"].unique(maintain_order=True).to_list() == [FEB, MAR]
    assert members["rank"].to_list() == [1, 2, 3] * 2
    assert members.filter(pl.col("snapshot_date") == MAR)["symbol"].to_list() == ["2320", "2319", "2318"]
    early = membership(market.store, date(2026, 1, 1), date(2026, 1, 31), top_n=1)
    assert early["snapshot_date"].to_list() == [JAN]  # start 之前沒有快照
    only_prior = membership(market.store, date(2026, 4, 1), date(2026, 4, 30), top_n=1)
    assert only_prior["snapshot_date"].to_list() == [MAR]
