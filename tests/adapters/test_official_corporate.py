"""除權息／減資／分割解析器：以 WP-A0 錄製樣本的真實列驗證欄位、kind 與宇宙篩選。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from kstock.adapters import resume_base
from kstock.adapters.official_corporate import ENDPOINTS, parse_roc_date
from kstock.obs import UpstreamSchemaChanged

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "http"


def load(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def rows_of(payload: dict) -> tuple[list[str], list[list]]:
    table = payload if "fields" in payload else next(t for t in payload["tables"] if t.get("fields"))
    return table["fields"], table["data"]


def event_of(parsed, symbol: str, ex_date: date | None = None) -> dict:
    found = [e for e in parsed.events if e["symbol"] == symbol and ex_date in (None, e["ex_date"])]
    assert len(found) == 1, f"{symbol}: {found}"
    return found[0]


def event(name: str, path: str, symbol: str, ex_date: date | None = None) -> dict:
    return event_of(ENDPOINTS[name].parse(load(path)), symbol, ex_date)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("97年02月19日", date(2008, 2, 19)),
        ("115年12月18日", date(2026, 12, 18)),
        ("114/01/02", date(2025, 1, 2)),
        ("97/01/10", date(2008, 1, 10)),
        (" 92/01/02", date(2003, 1, 2)),
        ("1150112", date(2026, 1, 12)),
    ],
)
def test_parse_roc_date(text, expected):
    assert parse_roc_date(text) == expected


@pytest.mark.parametrize("text", ["", "--", "2026-01-02", "115/13/01"])
def test_parse_roc_date_rejects(text):
    with pytest.raises(ValueError):
        parse_roc_date(text)


@pytest.mark.parametrize(
    ("name", "path", "symbol", "ex_date", "prev_close", "ref_price", "kind", "source"),
    [
        # 現金股利：聯發科 2025-01-02（千分位價格）
        ("TWT49U", "twse/twt49u/2025.json", "2454", date(2025, 1, 2), 1415.0, 1386.0, "cash_dividend", "twse"),
        # 股票股利：信驊 2026-07-07 每仟股配 100 股（上櫃）
        ("exDailyQ", "tpex/ex_daily_q/2026.json", "5274", date(2026, 7, 7), 16270.0, 14790.91, "stock_dividend", "tpex"),
        # 現金加股票：台積電 2008-07-16；聯亞 2026-07-15
        ("TWT49U", "twse/twt49u/2008.json", "2330", date(2008, 7, 16), 57.60, 53.62, "cash_and_stock", "twse"),
        ("exDailyQ", "tpex/ex_daily_q/2026.json", "3081", date(2026, 7, 15), 1925.0, 1747.27, "cash_and_stock", "tpex"),
        # 減資：恢復買賣日為 ex_date、停牌前收盤與恢復買賣參考價
        ("TWTAUU", "twse/twtauu/2026.json", "6141", date(2026, 12, 21), 26.75, 33.69, "capital_reduction", "twse"),
        ("revivt", "tpex/revivt/2026.json", "8093", date(2026, 1, 12), 13.0, 21.67, "capital_reduction", "tpex"),
        # 面額變更與 ETF 分割／反分割
        ("TWTB8U", "twse/twtb8u/2026.json", "7780", date(2026, 1, 19), 185.0, 18.5, "split", "twse"),
        ("pvChgRslt", "tpex/pv_chg_rslt/2026.json", "8932", date(2026, 3, 9), 199.5, 99.75, "split", "tpex"),
        ("TWTCAU", "twse/twtcau/2026.json", "0053", date(2026, 12, 8), 214.75, 26.84, "split", "twse"),
        ("TWTCAU", "twse/twtcau/2026.json", "00674R", date(2026, 4, 22), 5.18, 25.90, "split", "twse"),
    ],
)
def test_real_cases(name, path, symbol, ex_date, prev_close, ref_price, kind, source):
    assert event(name, path, symbol, ex_date) == {
        "symbol": symbol,
        "ex_date": ex_date,
        "prev_close": prev_close,
        "ref_price": ref_price,
        "kind": kind,
        "source": source,
    }


def test_tpex_paid_rights_without_free_shares_is_other():
    """現金增資（有償）除權：上櫃有「無償配股」欄可辨，不得標成股票股利。"""
    assert event("exDailyQ", "tpex/ex_daily_q/2026.json", "5704")["kind"] == "other"  # 除權、純現增
    assert event("exDailyQ", "tpex/ex_daily_q/2026.json", "8074")["kind"] == "other"  # 除權息、現增＋現金、無配股


def test_twse_paid_rights_without_free_shares_is_other():
    """上市沒有配股欄，但官方公式下「減除股利參考價＝前收」就代表沒有現金股利也沒有無償配股。"""
    assert event("TWT49U", "twse/twt49u/2008.json", "2888", date(2008, 2, 19))["kind"] == "other"
    fields, data = rows_of(load("twse/twt49u/2008.json"))
    row = list(next(r for r in data if r[fields.index("股票代號")] == "2888"))
    row[fields.index("減除股利參考價")] = "22.40"  # 低於前收 → 有無償配股
    assert ENDPOINTS["TWT49U"].parse({"stat": "OK", "fields": fields, "data": [row]}).events[0]["kind"] == "stock_dividend"


def test_universe_excludes_non_members_and_keeps_etf_preferred():
    fields, data = rows_of(load("twse/twt49u/2026.json"))
    template = data[0]
    codes = ["2881A", "006208", "00679B", "020000", "01001T", "910322", "072572", "70128", "12345", "0015"]
    rows = [[template[0], code, *template[2:]] for code in codes]
    parsed = ENDPOINTS["TWT49U"].parse({"stat": "OK", "fields": fields, "data": rows})
    assert [e["symbol"] for e in parsed.events] == ["2881A", "006208", "00679B", "020000", "01001T", "910322"]
    assert parsed.excluded == 4


def test_rows_without_reference_price_are_skipped_not_guessed():
    payload = load("twse/twtauu/2026.json")
    ref = payload["fields"].index("恢復買賣參考價")
    payload["data"][0][ref] = "--"
    payload["data"][1][ref] = "0.00"
    parsed = ENDPOINTS["TWTAUU"].parse(payload)
    assert len(parsed.events) == len(payload["data"]) - 2
    assert parsed.skipped == [("1414", date(2026, 1, 12)), ("2380", date(2026, 6, 29))]


@pytest.mark.parametrize(
    ("symbol", "ex_date", "prev_close", "ref_price"),
    [
        ("3312", date(2018, 4, 10), 6.54, 8.34),  # 恢復買賣參考價 8.48、除權參考價 8.34
        ("3536", date(2015, 3, 20), 6.58, 13.06),  # 同一事件列三次：13.33（早期公告無除權參考價）與 13.06
        ("2408", date(2014, 9, 9), 8.10, 80.93),  # 完全相同的列重複（改名前後各一）
    ],
)
def test_reduction_listed_once_and_cash_increase_uses_ex_right_reference(symbol, ex_date, prev_close, ref_price):
    """減資併現金增資：跌停價依「除權參考價」、漲停依「恢復買賣參考價」，恢復買賣日即除權日。"""
    found = event("TWTAUU", "twse/twtauu/2011_2024.json", symbol, ex_date)
    assert (found["prev_close"], found["ref_price"]) == (prev_close, ref_price)


def test_duplicate_listing_is_reported_only_when_values_differ():
    payload = load("twse/twtauu/2011_2024.json")
    assert ENDPOINTS["TWTAUU"].parse(payload).revised == [("3536", date(2015, 3, 20))]
    payload["data"].reverse()  # 沒有除權參考價的早期公告排在最後，仍以有值的列為準
    assert event_of(ENDPOINTS["TWTAUU"].parse(payload), "3536", date(2015, 3, 20))["ref_price"] == 13.06


def test_later_listing_replaces_earlier_one():
    payload = load("twse/twtauu/2026.json")
    first = payload["data"][0]
    revised = list(first)
    revised[payload["fields"].index("恢復買賣參考價")] = "18.30"
    payload["data"] = [first, revised]
    parsed = ENDPOINTS["TWTAUU"].parse(payload)
    assert [e["ref_price"] for e in parsed.events] == [18.30]
    assert parsed.revised == [("1414", date(2026, 1, 12))]


def test_tpex_row_of_transferred_stock_without_price_is_skipped():
    """3454 於 2011-07-27：上市表有正常列；上櫃表同日殘列（前收 0、參考價為負）不得收。"""
    twse = event("TWT49U", "twse/twt49u/2011.json", "3454", date(2011, 7, 27))
    assert (twse["prev_close"], twse["ref_price"]) == (84.20, 79.07)
    parsed = ENDPOINTS["exDailyQ"].parse(load("tpex/ex_daily_q/2011.json"))
    assert (parsed.events, parsed.skipped) == ([], [("3454", date(2011, 7, 27))])


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        ("TWT49U", {"stat": "很抱歉，沒有符合條件的資料!"}),
        ("exDailyQ", {"stat": "ok", "tables": [{}, {"fields": ["除權息日期", "代號", "除權息前收盤價", "除權息參考價", "權/息", "每仟股無償配股", "現金增資股數"], "data": []}]}),
    ],
)
def test_no_events(name, payload):
    assert ENDPOINTS[name].parse(payload).events == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(stat="查詢日期錯誤"),
        lambda p: p["fields"].__setitem__(p["fields"].index("除權息參考價"), "參考價"),
        lambda p: p["data"][0].__setitem__(p["fields"].index("權/息"), "減"),
        lambda p: p["data"][0].__setitem__(0, "2026-01-02"),
        lambda p: p["data"][0].__setitem__(p["fields"].index("除權息參考價"), "約十元"),
        lambda p: p["data"].__setitem__(0, p["data"][0][:3]),
    ],
    ids=["stat", "column", "kind", "date", "price", "short_row"],
)
def test_format_changes_raise(mutate):
    payload = load("twse/twt49u/2026.json")
    mutate(payload)
    with pytest.raises(UpstreamSchemaChanged):
        ENDPOINTS["TWT49U"].parse(payload)


@pytest.mark.parametrize("payload", [[], {"stat": "ok", "tables": [{}]}, {"tables": []}])
def test_tpex_without_table_raises(payload):
    with pytest.raises(UpstreamSchemaChanged):
        ENDPOINTS["exDailyQ"].parse(payload)


def test_request_params_date_format():
    start, end = date(2026, 1, 1), date(2026, 12, 31)
    assert ENDPOINTS["TWT49U"].params(start, end) == {"startDate": "20260101", "endDate": "20261231", "response": "json"}
    assert ENDPOINTS["revivt"].params(start, end) == {"startDate": "2026/01/01", "endDate": "2026/12/31", "response": "json"}


# ---------------------------------------------------------------- 恢復交易日的官方基準價（resume_base）


def test_resume_base_of_a_listed_stock_is_the_adjusted_reference():
    bases = resume_base.parse(load("twse/twt84u/20100624.json"), "TSE", date(2010, 6, 24))
    assert bases["2357"] == 225.0  # 停牌前收盤 50.40；減資後的官方平盤基準


def test_resume_base_reads_the_later_twse_layout():
    bases = resume_base.parse(load("twse/twt84u/20161223.json"), "TSE", date(2016, 12, 23))
    assert (bases["3701"], bases["2330"]) == (5.37, 179.0)  # 「開盤競價基準」的本日欄；前日欄的 3701 是 --


def test_resume_base_of_an_otc_stock_is_close_minus_change():
    bases = resume_base.parse(load("tpex/daily_quotes/20080328.json"), "OTC", date(2008, 3, 28))
    assert bases["4506"] == 15.05  # 15.95 − 0.90


@pytest.mark.parametrize(
    ("market", "path", "day"),
    [("TSE", "twse/twt84u/20100624.json", date(2010, 6, 25)), ("OTC", "tpex/daily_quotes/20080328.json", date(2008, 3, 31))],
)
def test_resume_base_rejects_another_day(market, path, day):
    with pytest.raises(UpstreamSchemaChanged):
        resume_base.parse(load(path), market, day)


def test_resume_base_rejects_a_changed_layout():
    payload = load("twse/twt84u/20100624.json")
    payload["fields"][3] = "昨收"
    with pytest.raises(UpstreamSchemaChanged):
        resume_base.parse(payload, "TSE", date(2010, 6, 24))
    with pytest.raises(UpstreamSchemaChanged):
        resume_base.parse({"stat": "查詢日期錯誤"}, "TSE", date(2010, 6, 24))
