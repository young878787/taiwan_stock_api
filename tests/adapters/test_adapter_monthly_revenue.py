"""月營收彙總報表：2012 年以前的 HTML、2013 年起的 CSV；重複列、負數、缺值、尚無資料、改版與封鎖頁。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import polars as pl
import pytest

from kstock.adapters import monthly_revenue as report
from kstock.adapters.official import OfficialClient
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import RateLimited, UpstreamSchemaChanged

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http" / "mops" / "t21sc03"
JAN_2008, DEC_2012, JAN_2013, NOV_2026, JAN_2027 = (
    date(2008, 1, 1), date(2012, 12, 1), date(2013, 1, 1), date(2026, 11, 1), date(2027, 1, 1)
)


def body(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def row(frame: pl.DataFrame, symbol: str) -> dict:
    [found] = frame.filter(pl.col("symbol") == symbol).to_dicts()
    return found


def test_revenue_html_converts_thousands_and_keeps_schema():
    frame = report.parse(body("sii_97_1.html"), JAN_2008, "TSE")
    assert dict(frame.schema) == TABLE_DTYPES["monthly_revenue"]
    assert row(frame, "1101") == {
        "symbol": "1101", "market": "TSE", "date": JAN_2008, "revenue_twd": 2_254_808_000, "last_month_twd": 2_217_534_000,
        "last_year_twd": 2_302_575_000, "industry": "水泥工業", "first_seen": None, "source": "twse_mops",
    }


def test_revenue_html_electronics_listed_twice_keeps_the_fine_class():
    text = body("sii_97_1.html").decode("cp950")
    assert text.count(">2330<") == 2 and text.count(">1704<") >= 1
    frame = report.parse(body("sii_97_1.html"), JAN_2008, "TSE")
    assert frame["symbol"].is_unique().all()
    assert row(frame, "2330")["industry"] == "半導體業"
    assert not set(frame["industry"]) & {"電子工業", "化學生技醫療"}


def test_revenue_html_listed_twice_with_different_numbers_is_rejected():
    text = body("sii_97_1.html").decode("cp950")
    head, _, tail = text.rpartition(">2330<")
    amount = tail.split("<td nowrap>")[1].split("<")[0]
    broken = head + ">2330<" + tail.replace(amount, "  1", 1)
    with pytest.raises(UpstreamSchemaChanged, match="2330 列了兩次且數字不同"):
        report.parse(broken.encode("cp950"), JAN_2008, "TSE")


def test_revenue_html_rows_without_closing_tag_are_not_lost():
    """官方有幾列漏了 </tr>（2547 後面直接接 2548）。"""
    frame = report.parse(body("sii_97_1.html"), JAN_2008, "TSE")
    assert row(frame, "2547")["last_month_twd"] == 5_865_000 and row(frame, "2548")["revenue_twd"] == 836_433_000
    assert {"3611", "5371"} <= set(report.parse(body("otc_101_12.html"), DEC_2012, "OTC")["symbol"])


def test_revenue_negative_and_long_industry_name():
    assert row(report.parse(body("sii_97_1.html"), JAN_2008, "TSE"), "2883")["revenue_twd"] == -631_689_000
    late = row(report.parse(body("sii_101_12.html"), DEC_2012, "TSE"), "2888")
    assert (late["revenue_twd"], late["industry"]) == (-313_191_000, "金融保險業")
    assert row(report.parse(body("otc_115_11.csv"), NOV_2026, "OTC"), "5864")["revenue_twd"] == -1_999_731_000


def test_revenue_csv_values_and_zero_last_month_kept_as_reported():
    frame = report.parse(body("sii_102_1.csv"), JAN_2013, "TSE")
    assert row(frame, "1101")["last_month_twd"] == 10_225_206_000
    assert row(frame, "1102")["last_month_twd"] == 0  # 首次採用 IFRSs 沒有上月數字；算月增率的一方要排除
    assert row(report.parse(body("sii_115_11.csv"), NOV_2026, "TSE"), "9946")["revenue_twd"] == 37_966_000


def test_revenue_not_applicable_becomes_null():
    text = body("sii_102_1.csv").decode()
    changed = text.replace('"6018213","0","3880184"', '"6018213","不適用","不適用"', 1)
    assert changed != text
    found = row(report.parse(changed.encode(), JAN_2013, "TSE"), "1102")
    assert (found["revenue_twd"], found["last_month_twd"], found["last_year_twd"]) == (6_018_213_000, None, None)


def test_revenue_month_without_data_is_none():
    assert report.parse(body("sii_116_1.csv"), JAN_2027, "TSE") is None
    empty = "<h3>上市公司100年1月份(累計與當月)營業收入統計表</h3><h3 align=center>查無資料</h3>".encode("cp950")
    assert report.parse(empty, date(2011, 1, 1), "TSE") is None


@pytest.mark.parametrize(("name", "month", "old", "new"), [
    ("sii_102_1.csv", JAN_2013, "營業收入-去年當月營收", "去年營收"),
    ("sii_102_1.csv", JAN_2013, '"102/1"', '"102/2"'),
    ("sii_102_1.csv", JAN_2013, '"9134465"', '"9134465.5"'),
    ("sii_102_1.csv", JAN_2013, '"台泥",', ""),
    ("sii_97_1.html", JAN_2008, "去年當月營收", "去年營收"),
    ("sii_97_1.html", JAN_2008, "單位：千元", "單位：元"),
    ("sii_97_1.html", JAN_2008, "97年1月份", "97年2月份"),
    ("sii_97_1.html", JAN_2008, "產業別：", "類別："),
    ("sii_97_1.html", JAN_2008, "<td align=left>台泥</td>", ""),
])
def test_revenue_layout_change_raises(name, month, old, new):
    encoding = "utf-8" if name.endswith("csv") else "cp950"
    text = body(name).decode(encoding)
    assert old in text
    with pytest.raises(UpstreamSchemaChanged):
        report.parse(text.replace(old, new).encode(encoding), month, "TSE")


@pytest.mark.parametrize("page", ["<html>因為安全性考量，您所執行的頁面無法呈現</html>".encode(), (FIXTURES.parent / "blocked" / "query_overrun.html").read_bytes()])
@pytest.mark.parametrize("month", [JAN_2008, NOV_2026])
def test_revenue_blocked_page_is_rate_limited(month, page):
    """第二種是 2026-12-26 回補時錄到的：HTTP 200、開頭帶 BOM。"""
    with pytest.raises(RateLimited):
        report.parse(page, month, "TSE")


def test_revenue_fetch_picks_the_format_by_month():
    seen: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return httpx.Response(200, content=b"x")

    client = OfficialClient(httpx.Client(transport=httpx.MockTransport(handler), timeout=5), min_interval_s=0)
    report.fetch(client, DEC_2012, "OTC")
    report.fetch(client, JAN_2013, "TSE")
    assert str(seen[0]) == "https://mopsov.twse.com.tw/nas/t21/otc/t21sc03_101_12.html"
    assert seen[1].path == "/server-java/FileDownLoad"
    assert dict(seen[1].params) == {
        "step": "9", "functionName": "show_file2", "filePath": "/t21/sii/", "fileName": "t21sc03_102_1.csv"
    }
