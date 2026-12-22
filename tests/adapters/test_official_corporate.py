"""除權息／減資／分割解析器：以 WP-A0 錄製樣本的真實列驗證欄位、kind 與宇宙篩選。"""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import pytest

from kstock.adapters.official_corporate import ENDPOINTS, parse_roc_date
from kstock.obs import UpstreamSchemaChanged

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "http"


def load(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def rows_of(payload: dict) -> tuple[list[str], list[list]]:
    table = payload if "fields" in payload else next(t for t in payload["tables"] if t.get("fields"))
    return table["fields"], table["data"]


def event(name: str, path: str, symbol: str, ex_date: date | None = None) -> dict:
    found = [
        e for e in ENDPOINTS[name].parse(load(path)).events
        if e["symbol"] == symbol and ex_date in (None, e["ex_date"])
    ]
    assert len(found) == 1, f"{path} {symbol}: {found}"
    return found[0]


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


def test_reduction_with_cash_increase_uses_ex_right_reference():
    """減資併現金增資：官方公式的「除權參考價」已含減資與認股，以它為參考價（樣本無實例，改自真實列）。"""
    payload = load("twse/twtauu/2026.json")
    row = copy.deepcopy(payload["data"][0])
    row[payload["fields"].index("除權參考價")] = "17.00"
    payload["data"] = [row]
    assert ENDPOINTS["TWTAUU"].parse(payload).events[0]["ref_price"] == 17.0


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
