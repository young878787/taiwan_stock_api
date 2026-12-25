"""Parquet 分層儲存（raw / normalized / quarantine / features）。

``normalized/`` 是行情正本（PostgreSQL）的快取檔：這裡只讀；寫入一律經 `kstock.storage.market.MarketStore`。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import polars as pl

from kstock.config.settings import Settings, settings
from kstock.models.schema import TABLE_DATE_COLUMN, TABLE_DTYPES, TABLE_KEYS, TABLES
from kstock.storage.merge import align
from kstock.storage.stats import QuarantineBatch
from kstock.storage.version import data_version

_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def stage_parquet(df: pl.DataFrame, target: Path) -> Path:
    """寫到同目錄的暫存檔並回傳它；換成正式檔用 `os.replace`，不會留下半截 parquet。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.tmp.{os.getpid()}")
    try:
        df.write_parquet(tmp, compression="zstd")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _atomic_write_parquet(df: pl.DataFrame, target: Path) -> None:
    os.replace(stage_parquet(df, target), target)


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
        """快取檔的資料版本字串；daily 沒有資料時回 None。與 `MarketStore.release()` 演算法相同。"""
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