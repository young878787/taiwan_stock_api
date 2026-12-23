from datetime import date

import httpx
import pytest

from kstock.news.fetch import fetch_all, fetch_source, parse_feed
from kstock.news.sources import NewsSource

YAHOO = NewsSource("yahoo", "Yahoo股市", "https://tw.stock.yahoo.com/rss")
UDN = NewsSource("udn", "經濟日報", "https://money.udn.com/rssfeed/news/1")

RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>測試</title>
<item>
  <title><![CDATA[台積電法說重點整理]]></title>
  <link>https://example.com/news/1</link>
  <pubDate>Wed, 23 Dec 2026 01:30:00 GMT</pubDate>
  <description><![CDATA[<p>半導體龍頭台積電公布營收。</p>]]></description>
</item>
<item>
  <title>昨日新聞不應收錄</title>
  <link>https://example.com/news/old</link>
  <pubDate>Tue, 22 Dec 2026 15:00:00 GMT</pubDate>
  <description>舊聞</description>
</item>
<item>
  <title>無發佈時間不應收錄</title>
  <link>https://example.com/news/undated</link>
  <description>無法確認日期</description>
</item>
</channel></rss>
""".encode()

ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>銀行股盤前要聞</title>
<link href="https://example.com/atom/1" />
<published>2026-12-23T09:00:00+08:00</published>
<summary>金控股今早走強。</summary></entry>
</feed>
""".encode()


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), timeout=5.0)


def test_parse_rss_strips_html_and_converts_gmt_to_taipei():
    items = parse_feed(RSS, YAHOO)
    assert len(items) == 3
    assert items[0].title == "台積電法說重點整理"
    assert items[0].summary == "半導體龍頭台積電公布營收。"
    assert items[0].published is not None
    assert items[0].published.strftime("%Y-%m-%d %H:%M") == "2026-12-23 09:30"


def test_parse_atom_feed():
    items = parse_feed(ATOM, UDN)
    assert len(items) == 1
    assert items[0].url == "https://example.com/atom/1"
    assert items[0].summary == "金控股今早走強。"


def test_parse_feed_rejects_html_block_page():
    with pytest.raises(ValueError):
        parse_feed(b"<html><body>404</body></html>", YAHOO)


def test_fetch_source_filters_to_target_date_only():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=RSS)

    items = fetch_source(_client(handler), YAHOO, date(2026, 12, 23))
    assert [item.url for item in items] == ["https://example.com/news/1"]


def test_fetch_all_isolates_source_failure_and_dedupes():
    def handler(request: httpx.Request) -> httpx.Response:
        if "udn" in str(request.url):
            return httpx.Response(500)
        return httpx.Response(200, content=RSS)

    items, errors = fetch_all(_client(handler), (YAHOO, UDN), date(2026, 12, 23))
    assert len(items) == 1
    assert set(errors) == {"udn"}
