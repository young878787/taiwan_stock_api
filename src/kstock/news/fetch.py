"""公開 RSS 抓取與解析：RSS 2.0 與 Atom，僅用標準庫 XML 解析。

設計原則：

- HTTP 一律經注入的 ``httpx.Client``（呼叫端負責帶 ``timeout=``），測試以
  ``httpx.MockTransport`` 完全離線。
- 單一來源失敗只記錄錯誤、其他來源照常；不靜默吞例外，錯誤以 dict 回傳給
  CLI 與日報的「來源狀況」。
- 只收錄發佈日期（轉 Asia/Taipei 後）等於目標日的項目；無發佈時間的項目
  無法確認日期，一律排除，不臆測。
- 以原文連結去重（去掉 fragment），排序固定：發佈時間新→舊、同時間以來源
  id、標題排序，保證重跑結果一致。
"""

from __future__ import annotations

import html
import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import httpx

from kstock.news.sources import NewsItem, NewsSource

TAIPEI = ZoneInfo("Asia/Taipei")
USER_AGENT = "kstock-news-daily/0.1 (+https://github.com/young878787/taiwan_stock_api)"
_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


def parse_feed(content: bytes, source: NewsSource) -> list[NewsItem]:
    """解析 RSS 2.0 或 Atom feed；格式不符時拋 ValueError（由呼叫端記錄）。"""
    root = ET.fromstring(content)
    if _local_name(root.tag) == "feed":
        return [_parse_atom_entry(entry, source) for entry in root.findall("*") if _local_name(entry.tag) == "entry"]
    channel = root.find("channel")
    if channel is None:
        raise ValueError(f"{source.name} 回應不是 RSS 2.0 或 Atom feed")
    items = []
    for node in channel.findall("item"):
        item = _parse_rss_item(node, source)
        if item is not None:
            items.append(item)
    return items


def fetch_source(client: httpx.Client, source: NewsSource, target_date: date) -> list[NewsItem]:
    """抓取單一來源並只保留目標日項目；HTTP 或解析錯誤往上拋。"""
    response = client.get(source.url, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    items = parse_feed(response.content, source)
    return [item for item in items if item.published is not None and item.published.date() == target_date]


def fetch_all(
    client: httpx.Client,
    sources: tuple[NewsSource, ...],
    target_date: date,
    *,
    max_items: int | None = None,
) -> tuple[list[NewsItem], dict[str, str]]:
    """抓取全部來源：回傳（去重排序後的項目、來源 id → 錯誤訊息）。

    個別來源失敗不影響其他來源；只有全部來源都失敗時呼叫端才應視為失敗。
    """
    collected: list[NewsItem] = []
    errors: dict[str, str] = {}
    for source in sources:
        try:
            collected.extend(fetch_source(client, source, target_date))
        except (httpx.HTTPError, ValueError, ET.ParseError) as exc:
            errors[source.id] = f"{type(exc).__name__}: {exc}"
    deduped = _dedupe(collected)
    deduped.sort(key=lambda item: (item.published, item.source_id, item.title), reverse=True)
    if max_items is not None:
        deduped = deduped[:max_items]
    return deduped, errors


def _dedupe(items: list[NewsItem]) -> list[NewsItem]:
    seen: set[str] = set()
    unique = []
    for item in items:
        key = urlsplit(item.url)._replace(fragment="").geturl()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _parse_rss_item(node: ET.Element, source: NewsSource) -> NewsItem | None:
    title = _clean(_child_text(node, "title"))
    url = _clean(_child_text(node, "link"))
    if not title or not url:
        return None
    return NewsItem(
        title=title,
        url=url,
        source_id=source.id,
        source_name=source.name,
        published=_parse_rfc822(_child_text(node, "pubDate")),
        summary=_clean(_child_text(node, "description")),
    )


def _parse_atom_entry(node: ET.Element, source: NewsSource) -> NewsItem | None:
    title = _clean(_child_text(node, "title"))
    url = ""
    for link in node.findall("*"):
        if _local_name(link.tag) == "link" and link.get("href"):
            url = link.get("href", "")
            break
    if not title or not url:
        return None
    summary = _child_text(node, "summary") or _child_text(node, "content")
    published = _parse_iso8601(_child_text(node, "published") or _child_text(node, "updated"))
    return NewsItem(
        title=title,
        url=url,
        source_id=source.id,
        source_name=source.name,
        published=published,
        summary=_clean(summary),
    )


def _child_text(node: ET.Element, name: str) -> str:
    for child in node:
        if _local_name(child.tag) == name:
            return "".join(child.itertext())
    return ""


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _clean(text: str) -> str:
    """去除 HTML 標籤、還原實體並壓縮空白；摘要只取來源原文，不改寫內容。"""
    return _WHITESPACE_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", text))).strip()


def _parse_rfc822(value: str) -> datetime | None:
    value = value.strip()
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return _to_taipei(parsed)


def _parse_iso8601(value: str) -> datetime | None:
    value = value.strip()
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _to_taipei(parsed)


def _to_taipei(parsed: datetime) -> datetime:
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TAIPEI)
    return parsed.astimezone(TAIPEI)
