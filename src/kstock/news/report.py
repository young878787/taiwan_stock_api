"""每日新聞日報的 Markdown 產生與冪等寫入（角色規範見 docs/guides/news-daily-role.md）。

結構固定：標題（含日期）→ 當日總覽（只列收錄數、分類分布與來源狀況，
不下投資結論）→ 金融業、科技業、基礎民生業、未分類四節（空分類也顯示
「當日無收錄新聞。」）→ 文末最後一節「參考／查詢文章」。內文每則以
「引用：[n]」與文末編號參考清單一一對應，參考清單含標題、來源、
發布時間與 URL。

- 摘要直接取來源 RSS 原文（已去 HTML），本專案不改寫、不評論、不推論；
  來源未提供摘要時明寫「來源未提供摘要」，不補寫。
- 寫入以同目錄暫存檔 + ``os.replace`` 覆寫，同一日期重跑只留下一個檔案、
  內容相同（日報不含產生時間等揮發欄位）。
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path

from kstock.news.classify import CATEGORY_ORDER, Category, classify_item
from kstock.news.fetch import TAIPEI
from kstock.news.sources import NewsItem, NewsSource


def report_path(output_dir: Path, target_date: date) -> Path:
    return output_dir / f"{target_date.isoformat()}.md"


def render_daily_report(
    target_date: date,
    items: Iterable[NewsItem],
    *,
    source_errors: Mapping[str, str] | None = None,
    queried_sources: Iterable[NewsSource] = (),
) -> str:
    """依角色規範組裝日報；項目順序維持呼叫端給定的（通常為發佈時間新→舊）。

    引用編號依「分類順序 → 呼叫端順序」對去重後的項目編號，內文與文末
    參考清單共用同一份編號表，保證筆數與對應一致。
    """
    grouped: dict[Category, list[NewsItem]] = {category: [] for category in CATEGORY_ORDER}
    for item in items:
        grouped[classify_item(item)].append(item)

    numbered: list[NewsItem] = []
    index_by_url: dict[str, int] = {}
    for category in CATEGORY_ORDER:
        for item in grouped[category]:
            if item.url in index_by_url:
                continue
            index_by_url[item.url] = len(numbered) + 1
            numbered.append(item)

    errors = dict(source_errors or {})
    lines = [
        f"# 台股新聞日報 — {target_date.isoformat()}",
        "",
        "> 本日報彙整公開 RSS 來源的標題與摘要原文，不構成投資建議；"
        "摘要未經本專案改寫或推論，產業分類為關鍵字規則判定，"
        "無法判定的項目歸入「未分類」。請以原文連結查核最新資訊。",
        "",
        "## 當日總覽",
        "",
        f"收錄 {len(numbered)} 則新聞："
        + "、".join(f"{category.value} {len(grouped[category])} 則" for category in CATEGORY_ORDER)
        + "。",
        "本總覽只彙整來源可佐證的事實脈絡，不含投資結論或漲跌預測。",
    ]
    sources = list(queried_sources)
    if sources or errors:
        lines.append("")
        lines.append("來源狀況：")
        for source in sources:
            status = f"失敗（{errors[source.id]}）" if source.id in errors else "已查詢"
            lines.append(f"- {source.name}（{source.url}）：{status}")
        for source_id, message in errors.items():
            if source_id not in {source.id for source in sources}:
                lines.append(f"- {source_id}：失敗（{message}）")
    lines.append("")

    for category in CATEGORY_ORDER:
        lines.append(f"## {category.value}")
        lines.append("")
        if not grouped[category]:
            lines.append("當日無收錄新聞。")
            lines.append("")
            continue
        for item in grouped[category]:
            lines.append(f"### [{_escape_link_text(item.title)}]({item.url})")
            lines.append("")
            lines.append(
                f"- 來源：{item.source_name} · 發佈時間：{_format_published(item)} · 引用：[{index_by_url[item.url]}]"
            )
            lines.append(f"- 摘要：{item.summary or '來源未提供摘要。'}")
            lines.append("")

    lines.append("## 參考／查詢文章")
    lines.append("")
    if not numbered:
        lines.append("當日無收錄新聞；查詢來源見上「當日總覽」。")
    else:
        for number, item in enumerate(numbered, start=1):
            lines.append(
                f"{number}. [{_escape_link_text(item.title)}]({item.url})"
                f" — 來源：{item.source_name} · 發佈時間：{_format_published(item)}"
            )
    return "\n".join(lines).rstrip() + "\n"


def write_daily_report(path: Path, content: str) -> Path:
    """原子覆寫寫入：同日重跑覆寫同一檔案，不產生重複或暫存殘檔。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.tmp"
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)
    return path


def _format_published(item: NewsItem) -> str:
    if item.published is None:
        return "未確認"
    return f"{item.published.astimezone(TAIPEI):%Y-%m-%d %H:%M}（Asia/Taipei）"


def _escape_link_text(text: str) -> str:
    return text.replace("[", "\\[").replace("]", "\\]").replace("\n", " ")
