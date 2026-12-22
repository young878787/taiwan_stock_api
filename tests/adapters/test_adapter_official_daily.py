"""官方價量與指數解析（MI_INDEX、dailyQuotes、指數月表、休市日、鉅額交易），以錄製樣本驅動。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from kstock.adapters import tpex, twse
from kstock.adapters.official import parse_date, parse_number
from kstock.obs import UpstreamSchemaChanged

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http"
DAY = date(2026, 12, 21)


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _row(frame, symbol: str) -> dict:
    found = [r for r in frame.to_dicts() if r["symbol"] == symbol]
    assert len(found) == 1, found
    return found[0]


def test_parse_number_and_date():
    assert parse_number("1,234.50") == 1234.5
    assert parse_number(12) == 12.0
    assert [parse_number(v) for v in ("--", "---", " ---", "", None)] == [None] * 5
    with pytest.raises(UpstreamSchemaChanged):
        parse_number("除權息")
    for text in ("115/12/21", "115年12月21日", "2026/12/21", "2026-12-21", " 115/12/21 "):
        assert parse_date(text) == DAY


def test_mi_index_quotes():
    frame = twse.parse_mi_index_quotes(_load("twse/mi_index/20261221.json"), DAY)
    assert _row(frame, "2330") == {
        "symbol": "2330", "market": "TSE", "date": DAY, "open": 2160.0, "high": 2200.0, "low": 2145.0,
        "close": 2195.0, "volume_shares": 28_841_692, "turnover_twd": 62_875_317_915.0,
        "trade_count": 84_807, "source": "twse",
    }
    # 有量無價（只有零股成交）：價 null、量照實保留
    odd = _row(frame, "1312A")
    assert (odd["open"], odd["high"], odd["low"], odd["close"], odd["volume_shares"]) == (None, None, None, None, 611)
    # 整日無成交仍列出
    idle = _row(frame, "00625K")
    assert idle["close"] is None and idle["volume_shares"] == 0
    symbols = set(frame["symbol"])
    assert {"00878", "00400A", "006208", "2881A", "910322", "01001T", "02001L"} <= symbols


def test_quote_table_empty_and_renamed():
    assert twse.parse_mi_index_quotes(_load("twse/mi_index/20260101.json"), date(2026, 1, 1)) is None
    payload = _load("twse/mi_index/20261221.json")
    for table in payload["tables"]:
        table["fields"] = ["成交量" if f == "成交股數" else f for f in table.get("fields") or []]
    with pytest.raises(UpstreamSchemaChanged):
        twse.parse_mi_index_quotes(payload, DAY)


def test_response_date_must_match_request():
    with pytest.raises(UpstreamSchemaChanged):
        twse.parse_mi_index_quotes(_load("twse/mi_index/20261221.json"), date(2026, 12, 22))
    with pytest.raises(UpstreamSchemaChanged):
        tpex.parse_daily_quotes(_load("tpex/daily_quotes/20261221.json"), date(2026, 12, 22))


def test_tpex_quotes_19_columns_excludes_warrants():
    frame = tpex.parse_daily_quotes(_load("tpex/daily_quotes/20261221.json"), DAY)
    row = _row(frame, "6488")
    assert (row["market"], row["source"], row["close"], row["volume_shares"]) == ("OTC", "tpex", 569.0, 8_899_754)
    assert row["turnover_twd"] == 4_903_883_266.0
    symbols = set(frame["symbol"])
    assert {"00679B", "006201", "8349A"} <= symbols
    assert not {"700019", "72572U"} & symbols


def test_tpex_quotes_17_columns_and_zero_price():
    day = date(2007, 4, 23)
    frame = tpex.parse_daily_quotes(_load("tpex/daily_quotes/20070423.json"), day)
    idle = _row(frame, "5011")  # 0.00、量 0
    assert (idle["open"], idle["high"], idle["low"], idle["close"], idle["volume_shares"]) == (None, None, None, None, 0)
    odd = _row(frame, "4113")  # 0.00 但有零股量
    assert odd["close"] is None and odd["volume_shares"] == 560
    assert not any(v == 0.0 for v in frame["close"].drop_nulls())


def test_tpex_quotes_empty():
    assert tpex.parse_daily_quotes(_load("tpex/daily_quotes/20260101.json"), date(2026, 1, 1)) is None


def test_index_rows():
    close_only = twse.parse_mi_index_indices(_load("twse/mi_index/20261221.json"), DAY)
    assert {(r["index_id"], r["close"], r["open"]) for r in close_only.to_dicts()} == {
        ("TAIEX", 39520.69, None), ("TAIEX_TRI", 91527.63, None)}
    ohlc = twse.parse_taiex_history(_load("twse/mi_5mins_hist/202612.json"), DAY).to_dicts()
    assert ohlc == [{"index_id": "TAIEX", "date": DAY, "open": 38879.71, "high": 39621.2, "low": 38759.42,
                     "close": 39520.69, "source": "twse"}]
    otc = tpex.parse_index_history(_load("tpex/index_inx/202612.json"), DAY).to_dicts()
    assert otc == [{"index_id": "TPEX", "date": DAY, "open": 301.45, "high": 305.23, "low": 301.37,
                    "close": 304.8, "source": "tpex"}]
    assert twse.parse_taiex_history(_load("twse/mi_5mins_hist/202612.json"), date(2026, 12, 23)).height == 0


def test_holidays_exclude_trading_days_in_the_list():
    holidays = twse.parse_holidays(_load("twse/holiday_schedule/rwd_2026.json"), 2026)
    assert date(2026, 1, 1) in holidays and date(2026, 2, 12) in holidays  # 僅結算交割日也休市
    assert not {date(2026, 1, 2), date(2026, 2, 11), date(2026, 2, 23)} & set(holidays)
    # 不帶 date 會回次一年度：年份不符視為未取得
    assert twse.parse_holidays(_load("twse/holiday_schedule/rwd_default_returns_2027.json"), 2026) is None


def test_block_trade_rows():
    assert twse.parse_bfiauu_rows(_load("twse/bfiauu/20261221.json"), DAY) > 1
    assert twse.parse_bfiauu_rows(_load("twse/bfiauu/20261222.json"), date(2026, 12, 22)) == 0


def test_tri_history_month_table():
    frame = twse.parse_tri_history(_load("twse/mfi94u/202612.json"))
    assert set(frame["index_id"]) == {"TAIEX_TRI"}
    row = frame.filter(frame["date"] == DAY).to_dicts()[0]
    assert (row["close"], row["open"], row["source"]) == (91527.63, None, "twse")
    assert twse.parse_tri_history({"stat": "很抱歉，沒有符合條件的資料!"}).height == 0


def test_tpex_delisted_both_response_shapes():
    """不帶分頁參數是 `tables[]`，帶了之後是頂層 `{data, totalCount}`。"""
    tables = _load("tpex/delisted/2008.json")
    rows = tpex.parse_delisted({"data": tables["tables"][0]["data"][:2], "totalCount": 2, "stat": "ok"})
    assert rows[0] == {"symbol": "6108", "name": "競國實業股份有限公司", "delist_date": date(2008, 12, 30)}
    whole = {**tables, "tables": [{**tables["tables"][0], "totalCount": len(tables["tables"][0]["data"])}]}
    assert tpex.parse_delisted(whole)[:2] == rows


def test_tpex_delisted_truncated_page_is_rejected():
    page = {"data": [["6108", "競國", "97-12-30"]], "totalCount": 34, "stat": "ok"}
    with pytest.raises(UpstreamSchemaChanged, match="34"):
        tpex.parse_delisted(page)
