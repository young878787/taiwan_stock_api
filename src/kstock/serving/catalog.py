"""標的基本資料：以 daily 有資料的標的為主，向 instrument 與下市 manifest 補欄位。

名稱優先序：instrument → 下市清單 → 存在區間清單 → 代碼。代碼會被重用，這些名稱都是
「此代碼現在對應的公司」（AGENTS「已知限制與陷阱」）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

from kstock.obs import get_logger, log_event
from kstock.serving.category import classify, tick_rule
from kstock.storage.parquet import ParquetStore

# 契約 common.schema.json#/$defs/symbol 與 market
SYMBOL_PATTERN = re.compile(r"[0-9]{4}[0-9A-Z]{0,2}")
_MARKETS = ("TSE", "OTC", "EMG")
# 抽樣法的下市候選沒有官方日期：資料停在全市場最後日的這麼多天以前才採信
_SAMPLED_STALE_DAYS = 90

_log = get_logger("serving", "catalog")


@dataclass(frozen=True)
class SymbolInfo:
    symbol: str
    name: str
    market: str
    category: str
    tick_rule: str
    industry: str | None
    list_date: str | None
    delist_date: str | None
    status: str

    def listing(self) -> dict:
        """symbols.json 的一筆（`tick_rule` 只放 meta）。"""
        keys = ("symbol", "name", "market", "category", "industry", "list_date", "delist_date", "status")
        return {key: getattr(self, key) for key in keys}


def _latest_manifest(folder: Path, pattern: str, date_column: str) -> list[dict]:
    """檔名帶日期，取最後一份；`date_column` 轉成 date，其餘當字串讀。

    這份清單只補名稱與下市日：讀不了、缺欄或日期格式不對時記警告並整份不採用，不中止建置。
    """
    files = sorted(folder.glob(pattern))
    if not files:
        return []
    try:
        frame = pl.read_csv(files[-1], infer_schema=False)
        return (
            frame.select("symbol", "name", date_column, *(c for c in ("source",) if c in frame.columns))
            .with_columns(pl.col(date_column).str.to_date("%Y-%m-%d"))
            .to_dicts()
        )
    except (OSError, pl.exceptions.PolarsError) as exc:
        log_event(_log, "WARNING", "manifest_unreadable", f"{files[-1].name}：{exc}", error_type="bug")
        return []


def load_catalog(store: ParquetStore, summary: pl.DataFrame) -> tuple[dict[str, SymbolInfo], list[str]]:
    """`summary`（symbol、market、last_date，每檔一列）→（代碼 → 基本資料, 不符契約而排除的代碼）。"""
    instruments = {row["symbol"]: row for row in store.read_normalized("instrument").to_dicts()}
    folder = store.root / "universe" / "manifests"
    delisted: dict[str, list[dict]] = {}
    for row in _latest_manifest(folder, "delisted_tw_[0-9]*.csv", "delist_date"):
        delisted.setdefault(row["symbol"], []).append(row)
    seen = sorted(_latest_manifest(folder, "tw_seen_[0-9]*.csv", "last_seen"), key=lambda r: r["last_seen"] or date.min)
    seen_names = {row["symbol"]: row["name"] for row in seen}

    overall_last: date | None = summary["last_date"].max()
    catalog: dict[str, SymbolInfo] = {}
    excluded: list[str] = []
    for symbol, bar_market, last_date in summary.select("symbol", "market", "last_date").iter_rows():
        inst = instruments.get(symbol, {})
        market = next((m for m in (inst.get("market"), bar_market) if m in _MARKETS), None)
        if market is None or not SYMBOL_PATTERN.fullmatch(symbol):
            excluded.append(symbol)
            continue
        rows = delisted.get(symbol, [])
        dates = [r["delist_date"] for r in rows if r["delist_date"]]
        if inst.get("delist_date"):
            dates.append(inst["delist_date"])
        # 早於資料最後日的下市事件屬於同代碼的前一家公司（或轉板前），不採用
        delist_date = min((d for d in dates if d >= last_date), default=None)
        status = "delisted" if delist_date else inst.get("status") or "active"
        if (
            delist_date is None
            and any(r.get("source") == "mi_index_sampling" for r in rows)
            and (overall_last - last_date).days > _SAMPLED_STALE_DAYS
        ):
            status = "delisted"
        industry = inst.get("industry") or None
        listed = inst.get("list_date")
        names = [inst.get("name"), *(r.get("name") for r in reversed(rows)), seen_names.get(symbol)]
        catalog[symbol] = SymbolInfo(
            symbol=symbol,
            name=next((n for n in names if n), symbol),
            market=market,
            category=classify(symbol, industry),
            tick_rule=tick_rule(symbol, industry),
            industry=industry,
            list_date=listed.isoformat() if listed else None,
            delist_date=delist_date.isoformat() if delist_date else None,
            status=status if status in ("active", "delisted", "suspended") else "active",
        )
    return catalog, excluded
