"""ISIN 一覽表解析：以 2026-12-25 錄製的三個市場樣本驗證；版面改變一律拒收。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from kstock.adapters import isin
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import RateLimited, UpstreamSchemaChanged
from kstock.serving.category import classify, tick_rule

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http" / "twse"
DAY = date(2026, 12, 25)


def _page(market: str) -> bytes:
    return (FIXTURES / "isin" / f"{isin.MODES[market]}.html").read_bytes()


def _parse(market: str, *replacements: tuple[str, str]) -> dict[str, dict]:
    text = _page(market).decode("cp950")
    for old, new in replacements:
        assert old in text, old
        text = text.replace(old, new)
    return {row["symbol"]: row for row in isin.parse(text.encode("cp950"), market, DAY).to_dicts()}


@pytest.fixture(scope="module")
def rows() -> dict[str, dict]:
    return {symbol: row for market in isin.MODES for symbol, row in _parse(market).items()}


def test_isin_row_has_the_instrument_schema():
    frame = isin.parse(_page("TSE"), "TSE", DAY)
    assert dict(frame.schema) == TABLE_DTYPES["instrument"]
    assert frame.row(by_predicate=pl.col("symbol") == "2330", named=True) == {
        "symbol": "2330", "name": "台積電", "market": "TSE", "industry": "半導體業", "list_date": date(1994, 9, 5),
        "delist_date": None, "status": "active", "snapshot_date": DAY,
    }


def test_isin_keeps_every_segment_but_warrants():
    kept = {market: set(_parse(market)) for market in isin.MODES}
    assert kept == {
        "TSE": {"1101", "2330", "1101B", "1312A", "2881A", "2237", "2254", "0050", "00878", "00710B", "020000",
                "02001L", "9103", "910322", "01001T", "01002T"},
        "OTC": {"006201", "00679B", "00687C", "020001", "020025", "6488", "8069", "8349A", "01113S", "01114S"},
        "EMG": {"1260", "1269", "9957"},
    }


@pytest.mark.parametrize(("symbol", "market", "industry"), [
    ("1101", "TSE", "水泥工業"),
    ("2237", "TSE", "汽車工業"),  # 創新板：市場別是「上市臺灣創新板」
    ("1312A", "TSE", "塑膠工業"),
    ("1101B", "TSE", ""),  # 特別股原本就空白，照實保留
    ("8349A", "OTC", ""),
    ("9103", "TSE", "存託憑證"),
    ("01113S", "OTC", "受益證券"),
    ("1260", "EMG", "食品工業"),
])
def test_isin_industry(rows, symbol, market, industry):
    assert (rows[symbol]["market"], rows[symbol]["industry"]) == (market, industry)


@pytest.mark.parametrize(("symbol", "category", "tick"), [
    ("2330", "stock", "stock"),
    ("1101B", "stock", "stock"),  # 尾碼 B 的特別股不是債券 ETF
    ("0050", "etf", "etf"),
    ("006201", "etf", "etf"),
    ("00710B", "bond_etf", "etf"),
    ("00679B", "bond_etf", "etf"),
    ("020000", "etn", "etf"),
    ("020001", "etn", "etf"),
    ("910322", "stock", "stock"),  # 存託憑證
    ("01001T", "stock", "etf"),  # REITs：成本歸股票、升降單位同 ETF
    ("01113S", "stock", "etf"),
])
def test_isin_cost_category_and_tick_rule(rows, symbol, category, tick):
    industry = rows[symbol]["industry"]
    assert (classify(symbol, industry), tick_rule(symbol, industry)) == (category, tick)


def test_isin_block_page_is_rate_limited():
    with pytest.raises(RateLimited):
        isin.parse((FIXTURES / "blocked" / "security_page_synthetic.html").read_bytes(), "TSE", DAY)


@pytest.mark.parametrize(("old", "new", "message"), [
    ("產業別", "產業類別", "欄名不符"),
    ("<B> ETN <B>", "<B> 期貨 <B>", "沒看過的分段「期貨」"),
    ("<B> 股票 <B>", "", "沒看過的分段「」"),
    ("1101\u3000台泥", "1101 台泥", "無法解析"),
    ("1994/09/05", "", "無法解析日期"),
    ("ESVUFR</td><td bgcolor=#FAFAD2></td></tr>", "ESVUFR</td></tr>", "不符合版面"),
])
def test_isin_layout_change_is_rejected(old, new, message):
    with pytest.raises(UpstreamSchemaChanged, match=message):
        _parse("TSE", (old, new))


def test_isin_page_of_another_market_is_rejected():
    with pytest.raises(UpstreamSchemaChanged, match="無法解析"):
        isin.parse(_page("OTC"), "TSE", DAY)


def test_isin_page_without_securities_is_rejected():
    text = _page("EMG").decode("cp950")
    header_only = text[: text.index("</tr>") + len("</tr>")] + "</table>"
    with pytest.raises(UpstreamSchemaChanged, match="沒有任何證券"):
        isin.parse(header_only.encode("cp950"), "EMG", DAY)
