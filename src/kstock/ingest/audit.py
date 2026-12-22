"""正本寫入的稽核：每次 `write_normalized` 記一筆 audit 事件，並提供寫入前的差異比對。

WP-A2／A3／A4 的寫入一律經 `write_audited`，不直接呼叫 `ParquetStore.write_normalized`。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import polars as pl

from kstock.ingest.job import JobContext
from kstock.models.schema import TABLE_DATE_COLUMN, TABLE_DTYPES, TABLE_KEYS
from kstock.obs import get_logger, log_event
from kstock.storage.parquet import ParquetStore
from kstock.storage.stats import WriteStats

_log = get_logger("audit", "ingest")


def write_audited(ctx_or_store: JobContext | ParquetStore, table: str, df: pl.DataFrame) -> WriteStats:
    """寫入正本並記 audit 事件（內容沒變也記）；空批次不寫也不記。"""
    store = getattr(ctx_or_store, "store", ctx_or_store)
    if df.height == 0:
        return WriteStats(table)
    stats = store.write_normalized(table, df)
    log_event(
        _log, "INFO", "normalized_written",
        f"{table} 寫入正本：新增 {stats.added}、更新 {stats.updated}、未變 {stats.unchanged}",
        source=next(iter(stats.sources)) if len(stats.sources) == 1 else None,
        rows=stats.added + stats.updated,
        trade_date=stats.date_min if stats.date_min == stats.date_max else None,
        table=table,
        date_min=stats.date_min,
        date_max=stats.date_max,
        added=stats.added,
        updated=stats.updated,
        unchanged=stats.unchanged,
        blocked=stats.blocked,
        overridden=stats.overridden,
        batch_duplicates=stats.batch_duplicates,
        files=[
            {"path": p.path, "sha256_before": p.sha256_before, "sha256_after": p.sha256_after, "written": p.written}
            for p in stats.partitions
        ],
    )
    return stats


def id_column(table: str) -> str:
    """鍵欄中日期以外的那一欄。"""
    return next(k for k in TABLE_KEYS[table] if k != TABLE_DATE_COLUMN[table])


def read_between(store: ParquetStore, table: str, start: date, end: date) -> pl.DataFrame:
    """正本中某段日期的列；只開相關年度的分割檔（daily 全史很大）。"""
    column = TABLE_DATE_COLUMN[table]
    frames = []
    for path in store.normalized_files(table):
        year = path.parent.name.removeprefix("year=")
        if year.isdigit() and not start.year <= int(year) <= end.year:
            continue
        lazy = pl.scan_parquet(path, hive_partitioning=False)
        frames.append(lazy.filter(pl.col(column).is_between(start, end)).collect())
    if not frames:
        return pl.DataFrame(schema=TABLE_DTYPES[table])
    return pl.concat(frames, how="diagonal_relaxed")


@dataclass(frozen=True)
class Diff:
    """一批資料相對於寫入前正本的差異。`conflicts` 是鍵已存在但值不同的列（`source` 不算值）。"""

    added: frozenset[str] = frozenset()
    conflicts: tuple[dict, ...] = ()  # {symbol, old_source, fields: {欄: {old, new}}}

    @property
    def changed_ids(self) -> frozenset[str]:
        return self.added | {c["symbol"] for c in self.conflicts}


def diff_rows(store: ParquetStore, table: str, frame: pl.DataFrame) -> Diff:
    """要在寫入前呼叫。"""
    if frame.height == 0:
        return Diff()
    key = id_column(table)
    existing = read_between(store, table, frame["date"].min(), frame["date"].max())
    old_rows = {(r[key], r["date"]): r for r in existing.to_dicts()}
    values = [c for c in frame.columns if c not in (key, "date", "source")]
    added, conflicts = set(), []
    for row in frame.to_dicts():
        old = old_rows.get((row[key], row["date"]))
        if old is None:
            added.add(row[key])
            continue
        fields = {c: {"old": old.get(c), "new": row[c]} for c in values if old.get(c) != row[c]}
        if fields:
            conflicts.append({"symbol": row[key], "old_source": old.get("source"), "fields": fields})
    return Diff(frozenset(added), tuple(conflicts))
