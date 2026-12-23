"""每日台股新聞日報的來源定義與新聞項目型別。

只登記實測過的公開 RSS 端點（見 ``docs/guides/news-daily.md`` 的實測紀錄）：
不寫死未驗證的網址、不繞過付費牆。摘要一律取來源 RSS 原文，不改寫、不推論。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class NewsSource:
    """一個公開 RSS 來源。"""

    id: str  # CLI 的 --source 值，例如 "yahoo"
    name: str  # 日報顯示名稱，例如 "Yahoo股市"
    url: str  # RSS feed 網址（僅公開、免登入）


@dataclass(frozen=True)
class NewsItem:
    """一則已正規化新聞：標題、原文連結、來源與發佈時間。"""

    title: str
    url: str
    source_id: str
    source_name: str
    published: datetime | None  # 帶時區；轉成 Asia/Taipei 後比較日期
    summary: str  # 來源 RSS 提供的摘要原文（已去除 HTML 標籤）；空字串表示來源未提供


# 2026-12-23 實測：Yahoo股市 RSS 有實際新聞項目；經濟日報 RSS 結構有效但當下
# 回傳 0 則項目（仍保留，抓到 0 則不視為錯誤）。中央社、MoneyDJ、鉅亨網常見
# RSS 路徑當天回 404，故不登記，待確認公開端點後再加。
DEFAULT_SOURCES: tuple[NewsSource, ...] = (
    NewsSource("yahoo", "Yahoo股市", "https://tw.stock.yahoo.com/rss"),
    NewsSource("udn", "經濟日報", "https://money.udn.com/rssfeed/news/1"),
)


def select_sources(ids: list[str] | None) -> tuple[NewsSource, ...]:
    """依 id 挑來源；未指定回傳全部預設來源，含未知 id 時拋 ValueError。"""
    if not ids:
        return DEFAULT_SOURCES
    by_id = {source.id: source for source in DEFAULT_SOURCES}
    unknown = [source_id for source_id in ids if source_id not in by_id]
    if unknown:
        raise ValueError(f"未知新聞來源：{', '.join(unknown)}（可用：{', '.join(by_id)}）")
    return tuple(by_id[source_id] for source_id in dict.fromkeys(ids))
