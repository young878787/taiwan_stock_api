"""每日台股新聞日報：公開 RSS 抓取、產業分類、Markdown 日報產生。

入口：``python -m kstock.news --date YYYY-MM-DD``；細節見
``docs/guides/news-daily.md``。
"""

from kstock.news.classify import Category, classify_item
from kstock.news.fetch import fetch_all, parse_feed
from kstock.news.report import render_daily_report, write_daily_report
from kstock.news.sources import DEFAULT_SOURCES, NewsItem, NewsSource, select_sources

__all__ = [
    "DEFAULT_SOURCES",
    "Category",
    "NewsItem",
    "NewsSource",
    "classify_item",
    "fetch_all",
    "parse_feed",
    "render_daily_report",
    "select_sources",
    "write_daily_report",
]
