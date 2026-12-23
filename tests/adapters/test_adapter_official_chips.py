"""官方三大法人與融資融券解析：各版式、自我檢查、張→股換算。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from kstock.adapters import tpex, twse
from kstock.obs import UpstreamSchemaChanged

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http"
DAY = date(2026, 12, 21)
_INSTI = ("foreign_buy", "foreign_sell", "investment_trust_buy", "investment_trust_sell", "dealer_buy", "dealer_sell")


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _row(frame, symbol: str) -> dict:
    found = [r for r in frame.to_dicts() if r["symbol"] == symbol]
    assert len(found) == 1, found
    return found[0]


def _day(name: str) -> date:
    stem = name.rsplit("/", 1)[1][:8]
    return date(int(stem[:4]), int(stem[4:6]), int(stem[6:]))


def test_t86_values():
    row = _row(twse.parse_t86(_load("twse/t86/20261221.json"), DAY), "2330")
    assert [row[c] for c in _INSTI] == [20_843_500, 14_454_754, 586_025, 2_660,
                                        1_142_500 + 902_610, 56_000 + 16_739]
    assert row["source"] == "twse"


@pytest.mark.parametrize("name", [
    "twse/t86/20120502.json", "twse/t86/20141128.json", "twse/t86/20141201.json", "twse/t86/20171215.json",
    "twse/t86/20171218.json", "twse/t86/20261217.json",
])
def test_t86_every_layout(name):
    frame = twse.parse_t86(_load(name), _day(name))
    assert frame.height > 0 and frame["dealer_buy"].null_count() == 0


def test_t86_12_column_dealer_is_the_total():
    row = _row(twse.parse_t86(_load("twse/t86/20120502.json"), date(2012, 5, 2)), "2303")
    assert (row["foreign_buy"], row["dealer_buy"], row["dealer_sell"]) == (46_911_000, 648_000, 2_000)


def test_t86_empty_and_broken_identity():
    assert twse.parse_t86(_load("twse/t86/20261222.json"), date(2026, 12, 22)) is None
    payload = _load("twse/t86/20261221.json")
    col = payload["fields"].index("投信買進股數")
    row = next(r for r in payload["data"] if r[0].strip() == "2330")
    row[col] = "1"
    with pytest.raises(UpstreamSchemaChanged):
        twse.parse_t86(payload, DAY)


def test_split_tables_before_2012():
    day = date(2008, 1, 2)
    frame = twse.parse_institutional_split(
        _load("twse/twt38u/20080102.json"), _load("twse/twt44u/20080102.json"), _load("twse/twt43u/20080102.json"), day
    )
    row = _row(frame, "2887")
    assert (row["foreign_buy"], row["foreign_sell"]) == (10_497_000, 4_516_000)
    assert "07648" not in set(frame["symbol"])  # 自營商表含權證
    assert _row(frame, "2379")["investment_trust_buy"] == 4_476_000
    assert frame.null_count().sum_horizontal().item() == 0  # 缺席的法人補 0


@pytest.mark.parametrize("name", [
    "tpex/insti_daily/20141201.json", "tpex/insti_daily/20180112.json", "tpex/insti_daily/20180115.json",
    "tpex/insti_daily/20261221.json",
])
def test_tpex_insti_every_layout(name):
    frame = tpex.parse_insti(_load(name), _day(name))
    assert frame.height > 0 and set(frame["source"]) == {"tpex"}


def test_tpex_insti_values_and_empty():
    row = _row(tpex.parse_insti(_load("tpex/insti_daily/20261221.json"), DAY), "6488")
    assert [row[c] for c in _INSTI] == [3_886_435, 3_763_724, 4_452, 0, 302_133, 254_655]
    assert tpex.parse_insti(_load("tpex/insti_daily/20141128.json"), date(2014, 11, 28)) is None


def test_tpex_insti_shifted_columns_raise():
    payload = _load("tpex/insti_daily/20261221.json")
    table = next(t for t in payload["tables"] if t.get("fields"))
    table["data"][0][20] = "1"
    with pytest.raises(UpstreamSchemaChanged):
        tpex.parse_insti(payload, DAY)


def test_mi_margn_lots_to_shares():
    row = _row(twse.parse_mi_margn(_load("twse/mi_margn/20261221.json"), DAY), "2330")
    assert row == {"symbol": "2330", "date": DAY, "margin_balance": 27_413_000.0, "margin_buy": 659_000.0,
                   "margin_sell": 1_202_000.0, "short_balance": 26_000.0, "short_sell": 12_000.0,
                   "short_cover": 4_000.0, "source": "twse"}


def test_tpex_margin_lots_to_shares():
    row = _row(tpex.parse_margin(_load("tpex/margin_balance/20261221.json"), DAY), "6488")
    assert (row["margin_balance"], row["margin_buy"], row["margin_sell"]) == (8_052_000.0, 547_000.0, 317_000.0)
    assert (row["short_balance"], row["short_sell"], row["short_cover"]) == (42_000.0, 8_000.0, 14_000.0)


def test_foreign_currency_etf_lot_is_100():
    """第六碼 K、C 的 ETF 一交易單位 100 受益權（櫃買 dailyQuotes notes）。樣本沒有這類融資券列，用改代號模擬。"""
    payload = _load("tpex/margin_balance/20261221.json")
    table = payload["tables"][0]
    table["data"][0][0] = "00687C"
    lots = float(table["data"][0][table["fields"].index("資餘額")].replace(",", ""))
    row = _row(tpex.parse_margin(payload, DAY), "00687C")
    assert row["margin_balance"] == lots * 100


@pytest.mark.parametrize(("name", "parser", "col"), [
    ("twse/mi_margn/20261221.json", twse.parse_mi_margn, 6),
    ("tpex/margin_balance/20261221.json", tpex.parse_margin, 6),
])
def test_margin_balance_identity(name, parser, col):
    payload = _load(name)
    table = next(t for t in payload["tables"] if (t.get("fields") or [None])[0] == "代號")
    table["data"][0][col] = "999,999"
    with pytest.raises(UpstreamSchemaChanged):
        parser(payload, DAY)


def test_margin_empty():
    assert twse.parse_mi_margn(_load("twse/mi_margn/20261222.json"), date(2026, 12, 22)) is None
    assert tpex.parse_margin(_load("tpex/margin_balance/20261222.json"), date(2026, 12, 22)) is None
