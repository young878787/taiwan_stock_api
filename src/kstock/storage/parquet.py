"""Parquet 分層儲存（raw / normalized）。"""

from __future__ import annotations

import io
import os
import re
from pathlib import Path

import polars as pl

from kstock.config.settings import Settings, settings
from kstock.models.schema import TABLE_DATE_COLUMN, TABLE_DTYPES, TABLE_KEYS, TABLES
from kstock.storage.merge import align, merge_partition
from kstock.storage.stats import PartitionStats, QuarantineBatch, WriteStats
from kstock.storage.version import data_version, file_sha256

_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _atomic_write_parquet(df: pl.DataFrame, target: Path) -> None:
    """先寫同目錄暫存檔再 os.replace，避免排程中斷/重疊時留下半截 parquet。"""
    tmp = target.with_name(f"{target.name}.tmp.{os.getpid()}")
    try:
        df.write_parquet(tmp, compression="zstd")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _read_files(table: str, files: list[Path]) -> pl.DataFrame:
    """讀多個分割檔；型別不一致時（舊檔的全空欄是 Null 型別）先依 schema 對齊再合併。"""
    frames = [pl.read_parquet(f, hive_partitioning=False) for f in files]
    if len({tuple(f.schema.items()) for f in frames}) > 1:
        frames = [align(f, table, fill_missing=True) for f in frames]
        return pl.concat(frames, how="diagonal")
    return pl.concat(frames)


class ParquetStore:
    def __init__(self, root: Path | None = None, settings_: Settings | None = None) -> None:
        s = settings_ or settings
        self.root = Path(root) if root is not None else s.data_dir
        self.raw_dir = self.root / "raw"
        self.normalized_dir = self.root / "normalized"
        self.features_dir = self.root / "features"
        self.quarantine_dir = self.root / "quarantine"

    # ---- raw（保留原始資料） ----
    def write_raw(self, provider: str, dataset: str, df: pl.DataFrame) -> Path:
        target = self.raw_dir / provider / dataset / "data.parquet"
        target.parent.mkdir(parents=True, exist_ok=True)
        merged = df
        if target.exists():
            existing = pl.read_parquet(target)
            merged = pl.concat([existing, df])
            keys = TABLE_KEYS.get(dataset, ("symbol", "date"))
            if set(keys) <= set(merged.columns):
                merged = merged.unique(subset=list(keys), keep="last", maintain_order=True)
        _atomic_write_parquet(merged, target)
        return target

    # ---- normalized（標準化後） ----
    def write_normalized(self, table: str, df: pl.DataFrame) -> WriteStats:
        """依 ``TABLE_KEYS`` 併入年分割檔；同鍵依來源優先序（``SOURCE_PRIORITY``），同級才 last-wins。

        輸出欄型別依 ``TABLE_DTYPES``、列依鍵排序；內容沒有變化的分割檔不重寫。
        任一分割合併失敗時，整批都不寫。
        """
        if df.height == 0:
            return WriteStats(table)
        date_column = TABLE_DATE_COLUMN.get(table)
        if date_column is None:
            if table not in TABLE_KEYS:
                raise KeyError(f"unknown table: {table}")
            raise ValueError(f"{table} 沒有日期欄，請用 write_reference_table")
        keys = TABLE_KEYS[table]
        df = align(df, table)
        if nulls := [k for k in keys if df[k].null_count()]:
            raise ValueError(f"{table} 的鍵欄不得為空值：{nulls}")
        id_column = next(k for k in keys if k != date_column)

        pending: list[tuple[Path, pl.DataFrame | None, dict]] = []
        years = df[date_column].dt.year()
        for year in years.unique().sort().to_list():
            part = df.filter(years == year)
            target = self.normalized_dir / table / f"year={year}" / "data.parquet"
            before, existing = None, None
            if target.exists():
                before = file_sha256(target)
                existing = pl.read_parquet(io.BytesIO(target.read_bytes()))
            result = merge_partition(table, existing, part, keys)
            stats = {
                "added": result.added,
                "updated": result.updated,
                "unchanged": result.unchanged,
                "blocked": result.blocked,
                "overridden": result.overridden,
                "batch_duplicates": result.batch_duplicates,
                "sha256_before": before,
                "date_min": part[date_column].min(),
                "date_max": part[date_column].max(),
                "ids": frozenset(part[id_column].to_list()),
                "sources": frozenset(part["source"].drop_nulls().to_list()),
            }
            pending.append((target, result.frame if result.changed else None, stats))

        partitions = []
        for target, frame, stats in pending:
            if frame is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                _atomic_write_parquet(frame, target)
            partitions.append(PartitionStats(path=target, sha256_after=file_sha256(target), **stats))
        return WriteStats(table, tuple(partitions))

    def write_reference_table(self, table: str, df: pl.DataFrame, subset: list[str]) -> None:
        """無 date 欄位參考表（如 instrument）的單檔全量 upsert。

        與 write_normalized 的差異：
        - 不按年分割（無 date 可分），寫 ``normalized/<table>/data.parquet`` 單檔。
        - 冪等鍵為 subset（如 instrument 用 ["symbol"]），不看來源優先序；
          同樣 concat 後 ``keep="last"``，同鍵重跑是新值覆蓋而非 append。
        - 列依 subset 排序，內容沒有變化時不重寫。
        - DuckStore.register_view 已支援此單檔版式（year=* 找不到時退回
          ``<table>/*.parquet``），落地後 view 自動生效，無需額外處理。
        """
        if df.height == 0:
            return
        target = self.normalized_dir / table / "data.parquet"
        target.parent.mkdir(parents=True, exist_ok=True)
        existing = pl.read_parquet(target) if target.exists() else None
        merged = df if existing is None else pl.concat([existing, df])
        merged = merged.unique(subset=subset, keep="last", maintain_order=True).sort(subset)
        if existing is not None and merged.equals(existing.sort(subset)):
            return
        _atomic_write_parquet(merged, target)

    # ---- quarantine（未通過品質閘門的批次，不進正本） ----
    def write_quarantine(self, table: str, df: pl.DataFrame, run_id: str) -> Path:
        """原樣保存（不做 schema 對齊）；同一 run_id 再寫同表時接在後面，不蓋掉先前的現場。"""
        if table not in TABLES:
            raise KeyError(f"unknown table: {table}")
        if not _RUN_ID.fullmatch(run_id):
            raise ValueError(f"run_id 只能含英數、點、底線、連字號：{run_id!r}")
        target = self.quarantine_dir / table / f"{run_id}.parquet"
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            df = pl.concat([pl.read_parquet(target), df], how="diagonal_relaxed")
        _atomic_write_parquet(df, target)
        return target

    def list_quarantine(self) -> list[QuarantineBatch]:
        """依 (table, run_id) 排序列出尚存的隔離批次。"""
        return [
            QuarantineBatch(
                table=path.parent.name,
                run_id=path.stem,
                path=path,
                rows=pl.scan_parquet(path).select(pl.len()).collect().item(),
            )
            for path in sorted(self.quarantine_dir.glob("*/*.parquet"))
        ]

    def data_version(self) -> str | None:
        """正本的資料版本字串；daily 沒有資料時回 None。"""
        return data_version(self.normalized_dir)

    def normalized_files(self, table: str) -> list[Path]:
        # 雙版式：year=* 分割表優先；無 date 參考表退回單檔 <table>/data.parquet
        files = sorted((self.normalized_dir / table).glob("year=*/*.parquet"))
        if not files:
            files = sorted((self.normalized_dir / table).glob("*.parquet"))
        return files

    def read_raw(self, provider: str, dataset: str) -> pl.DataFrame | None:
        target = self.raw_dir / provider / dataset / "data.parquet"
        return pl.read_parquet(target) if target.exists() else None

    def read_normalized(
        self,
        table: str,
        symbols: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> pl.DataFrame:
        files = self.normalized_files(table)
        if not files:
            return pl.DataFrame(schema=TABLE_DTYPES[table])
        df = _read_files(table, files)
        date_column = TABLE_DATE_COLUMN.get(table, "date")
        if symbols:
            df = df.filter(pl.col("index_id" if table == "index_daily" else "symbol").is_in(symbols))
        if start_date:
            df = df.filter(pl.col(date_column) >= pl.datetime(int(start_date[:4]), int(start_date[5:7]), int(start_date[8:10])).cast(pl.Date))
        if end_date:
            df = df.filter(pl.col(date_column) <= pl.datetime(int(end_date[:4]), int(end_date[5:7]), int(end_date[8:10])).cast(pl.Date))
        return df

    # ---- features ----
    def write_feature(self, name: str, df: pl.DataFrame) -> None:
        target = self.features_dir / f"{name}.parquet"
        target.parent.mkdir(parents=True, exist_ok=True)
        df.write_parquet(target, compression="zstd")

    def read_feature(self, name: str) -> pl.DataFrame | None:
        target = self.features_dir / f"{name}.parquet"
        return pl.read_parquet(target) if target.exists() else None