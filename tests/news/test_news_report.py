from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from kstock.news.report import render_daily_report, write_daily_report
from kstock.news.sources import NewsItem, NewsSource

TAIPEI = ZoneInfo("Asia/Taipei")
YAHOO = NewsSource("yahoo", "Yahoo股市", "https://tw.stock.yahoo.com/rss")


def _item(title: str, url: str, summary: str = "來源摘要") -> NewsItem:
    return NewsItem(
        title=title,
        url=url,
        source_id="yahoo",
        source_name="Yahoo股市",
        published=datetime(2026, 12, 23, 9, 30, tzinfo=TAIPEI),
        summary=summary,
    )


def test_render_groups_by_category_in_fixed_order():
    items = [
        _item("統一超公告股東會", "https://example.com/retail"),
        _item("台積電法說", "https://example.com/tsmc"),
        _item("華南銀行調升利率", "https://example.com/bank"),
        _item("加權指數收紅", "https://example.com/index"),
    ]
    text = render_daily_report(date(2026, 12, 23), items, queried_sources=(YAHOO,))
    assert text.index("## 當日總覽") < text.index("## 金融業")
    assert text.index("## 金融業") < text.index("## 科技業")
    assert text.index("## 科技業") < text.index("## 基礎民生業")
    assert text.index("## 基礎民生業") < text.index("## 未分類")
    assert text.index("## 未分類") < text.index("## 參考／查詢文章")
    # 總覽只列分布，不下投資結論；每則新聞都有超連結、來源與引用編號
    assert "收錄 4 則新聞：金融業 1 則、科技業 1 則、基礎民生業 1 則、未分類 1 則。" in text
    assert "### [台積電法說](https://example.com/tsmc)" in text
    assert "- 來源：Yahoo股市 · 發佈時間：2026-12-23 09:30（Asia/Taipei） · 引用：[2]" in text


def test_render_reference_list_numbered_and_matches_in_text_citations():
    items = [_item("台積電法說", "https://example.com/tsmc")]
    text = render_daily_report(date(2026, 12, 23), items, queried_sources=(YAHOO,))
    refs = text.split("## 參考／查詢文章", 1)[1]
    assert "1. [台積電法說](https://example.com/tsmc) — 來源：Yahoo股市 · 發佈時間：2026-12-23 09:30（Asia/Taipei）" in refs
    assert "引用：[1]" in text
    # 內文連結數與文末參考筆數相等
    assert text.count("### [") == len([line for line in refs.splitlines() if line[:2].rstrip(".").isdigit()]) == 1


def test_render_empty_category_still_shown():
    text = render_daily_report(date(2026, 12, 23), [_item("台積電法說", "https://example.com/tsmc")])
    for heading in ("## 金融業", "## 科技業", "## 基礎民生業", "## 未分類"):
        assert heading in text
    assert text.count("當日無收錄新聞。") == 3  # 其餘三個空分類


def test_render_missing_summary_is_explicit_not_invented():
    text = render_daily_report(
        date(2026, 12, 23), [_item("台積電法說", "https://example.com/tsmc", summary="")]
    )
    assert "- 摘要：來源未提供摘要。" in text


def test_render_empty_day_and_source_error():
    text = render_daily_report(
        date(2026, 12, 23),
        [],
        source_errors={"udn": "HTTPStatusError: 500"},
        queried_sources=(YAHOO,),
    )
    assert "收錄 0 則新聞" in text
    assert "當日無收錄新聞" in text
    assert "udn" in text


def test_write_is_idempotent_overwrite(tmp_path: Path):
    path = tmp_path / "日報" / "2026-12-23.md"
    write_daily_report(path, "# v1\n")
    write_daily_report(path, "# v2\n")
    assert path.read_text(encoding="utf-8") == "# v2\n"
    assert list(path.parent.glob(".*.tmp")) == []
