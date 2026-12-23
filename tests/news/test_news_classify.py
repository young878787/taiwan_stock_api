from datetime import datetime
from zoneinfo import ZoneInfo

from kstock.news.classify import Category, classify_item
from kstock.news.sources import NewsItem

TAIPEI = ZoneInfo("Asia/Taipei")


def _item(title: str, summary: str = "") -> NewsItem:
    return NewsItem(
        title=title,
        url="https://example.com/news/1",
        source_id="yahoo",
        source_name="Yahoo股市",
        published=datetime(2026, 12, 23, 9, 0, tzinfo=TAIPEI),
        summary=summary,
    )


def test_classify_finance_by_bank_keyword():
    assert classify_item(_item("華南銀行調升存款利率")) is Category.FINANCE


def test_classify_technology_by_semiconductor_keyword():
    assert classify_item(_item("台積電 CoWoS 產能持續擴大")) is Category.TECHNOLOGY


def test_classify_essentials_by_retail_and_food_keywords():
    assert classify_item(_item("統一超與全聯爭食零售商機")) is Category.ESSENTIALS
    assert classify_item(_item("食品廠調漲飲料價格")) is Category.ESSENTIALS


def test_classify_uncategorized_when_no_keyword_hit():
    # 總經／國際新聞不應被強行歸入任何產業
    assert classify_item(_item("加權指數收盤上漲，美股漲跌互見")) is Category.UNCATEGORIZED


def test_classify_uncategorized_on_tie():
    # 同時命中金融與科技各一詞，無法判定主產業 → 未分類
    assert classify_item(_item("銀行股與半導體股輪動")) is Category.UNCATEGORIZED


def test_classify_no_false_positive_from_generic_words():
    # 「電子盤」是交易盤面、「食品藥物管理局」是藥證機關，都不是產業
    assert classify_item(_item("兩大期油亞洲盤初漲跌互見", summary="亞洲電子盤初漲跌互見")) is Category.UNCATEGORIZED
    assert classify_item(_item("抗癌新藥拿下美國藥證", summary="取得美國食品藥物管理局核准")) is Category.UNCATEGORIZED


def test_classify_uses_summary_and_majority_wins():
    item = _item("權值股走勢", summary="台積電與聯電領漲，半導體族群走強")
    assert classify_item(item) is Category.TECHNOLOGY
