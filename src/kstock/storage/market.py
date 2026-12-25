"""行情正本的寫入入口：PostgreSQL 為正本，``normalized/`` 的 Parquet 是可隨時由它重建的快取。

一次寫入的順序：
① 用合併規則（來源優先序 HB-16）算出新增與更新的列 → ② 寫好 Parquet 暫存檔並算雜湊 →
③ 一個交易寫入資料列、快取檔雜湊與資料版本 → ④ 暫存檔換成正式檔。

③ 之前中斷：兩邊都沒變。③ 與 ④ 之間中斷：快取檔雜湊與 ``partition_state`` 不符，collector 啟動時
（`recover`）與每次寫入前會發現，由 PostgreSQL 重建那一檔。

單一寫入者的規則不變：呼叫端須持有 collector 鎖。
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

from kstock.config.settings import Settings, settings
from kstock.db import Database, open_database
from kstock.db.pool import Connection
from kstock.models.schema import TABLE_DATE_COLUMN, TABLE_DTYPES, TABLE_KEYS
from kstock.storage.market_sql import MARKET_TABLES, read_partition, read_states, upsert_rows, write_state
from kstock.storage.merge import align, merge_partition
from kstock.storage.parquet import ParquetStore, stage_parquet
from kstock.storage.stats import PartitionStats, WriteStats
from kstock.storage.version import combine_version, file_sha256

_WRITE_TIMEOUT_S = 600.0
_LOCK_KEY = 0x6D6B74  # 「mkt」：同時只有一個寫入交易


class CacheNotInDatabase(RuntimeError):
    """``normalized/`` 有資料庫不認得的檔案（多半是還沒移轉）。直接寫會蓋掉它，所以拒絕。"""


class ConcurrentWrite(RuntimeError):
    """合併期間有別的程序寫了同一個分割：違反單一寫入者規則，這一批不寫。"""


@dataclass(frozen=True, order=True)
class Partition:
    """一張表的一個年度；``year`` = 0 表示無日期的參考表（單檔）。"""

    table: str
    year: int

    @property
    def relative_path(self) -> str:
        return f"{self.table}/year={self.year}/data.parquet" if self.year else f"{self.table}/data.parquet"

    def __str__(self) -> str:
        return f"{self.table} {self.year}" if self.year else self.table


@dataclass(frozen=True)
class _Pending:
    partition: Partition
    frame: pl.DataFrame  # 快取檔的完整新內容
    delta: pl.DataFrame  # 要寫進資料庫的列


class MarketStore(ParquetStore):
    """讀取沿用 `ParquetStore`（讀快取檔）；寫入以 PostgreSQL 為準。"""

    def __init__(self, root: Path | None = None, settings_: Settings | None = None) -> None:
        super().__init__(root, settings_)
        self._settings = settings_ or settings

    @property
    def database(self) -> Database:
        return open_database(self._settings)  # 用到才連；同一程序共用一個連線池

    def path_of(self, partition: Partition) -> Path:
        return self.normalized_dir / partition.relative_path

    # ---- 寫入 ----

    def write_normalized(self, table: str, df: pl.DataFrame) -> WriteStats:
        """依 ``TABLE_KEYS`` 併入正本；同鍵依來源優先序（``SOURCE_PRIORITY``），同級才 last-wins。

        型別依 ``TABLE_DTYPES``；內容沒有變化的分割不重寫。任一分割合併失敗時，整批都不寫。
        """
        if df.height == 0:
            return WriteStats(table)
        date_column = TABLE_DATE_COLUMN.get(table)
        if date_column is None:
            if table not in TABLE_KEYS:
                raise KeyError(f"unknown table: {table}")
            raise ValueError(f"{table} 沒有日期欄，請用 write_reference_table")
        keys = TABLE_KEYS[table]
        df = _strict(align(df, table), table)
        if nulls := [k for k in keys if df[k].null_count()]:
            raise ValueError(f"{table} 的鍵欄不得為空值：{nulls}")
        id_column = next(k for k in keys if k != date_column)

        states = self._ensure_consistent()
        pending: list[_Pending] = []
        stats: list[tuple[Partition, dict]] = []
        years = df[date_column].dt.year()
        for year in years.unique().sort().to_list():
            part, partition = df.filter(years == year), Partition(table, year)
            existing = self._read_cache(partition) if partition in states else None
            result = merge_partition(table, existing, part, keys)
            if result.changed:
                pending.append(_Pending(partition, result.frame, result.delta))
            stats.append((partition, {
                "added": result.added,
                "updated": result.updated,
                "unchanged": result.unchanged,
                "blocked": result.blocked,
                "overridden": result.overridden,
                "batch_duplicates": result.batch_duplicates,
                "sha256_before": states.get(partition),
                "date_min": part[date_column].min(),
                "date_max": part[date_column].max(),
                "ids": frozenset(part[id_column].to_list()),
                "sources": frozenset(part["source"].drop_nulls().to_list()),
            }))
        after = self._commit(pending, states)
        return WriteStats(
            table, tuple(PartitionStats(path=self.path_of(p), sha256_after=after[p], **s) for p, s in stats)
        )

    def write_reference_table(self, table: str, df: pl.DataFrame, subset: list[str]) -> None:
        """無 date 欄位參考表（如 instrument）的單檔全量 upsert：``normalized/<table>/data.parquet``。

        同鍵（`subset`）新值覆蓋舊值，不看來源優先序；缺少的欄位補空值；內容沒有變化時不重寫。
        """
        if df.height == 0:
            return
        if tuple(subset) != TABLE_KEYS[table]:
            raise ValueError(f"{table} 的鍵是 {TABLE_KEYS[table]}，不是 {subset}")
        states, partition = self._ensure_consistent(), Partition(table, 0)
        incoming = _strict(align(df, table, fill_missing=True), table).unique(subset=subset, keep="last", maintain_order=True)
        existing = self._read_cache(partition) if partition in states else incoming.clear()
        existing = align(existing, table, fill_missing=True)
        delta = incoming.join(existing, on=incoming.columns, how="anti", nulls_equal=True)
        if delta.is_empty():
            return
        merged = pl.concat([existing.join(delta, on=subset, how="anti"), delta]).sort(subset).rechunk()
        self._commit([_Pending(partition, merged, delta)], states)

    def _commit(self, pending: list[_Pending], states: dict[Partition, str]) -> dict[Partition, str]:
        """步驟 ②～④；回傳寫入後所有分割的雜湊。"""
        if not pending:
            return states
        staged: dict[Partition, Path] = {}
        after = dict(states)
        try:
            for item in pending:
                staged[item.partition] = stage_parquet(item.frame, self.path_of(item.partition))
                after[item.partition] = file_sha256(staged[item.partition])
            with self.database.transaction(timeout_s=_WRITE_TIMEOUT_S) as conn:
                self._lock(conn, states)
                for item in pending:
                    upsert_rows(conn, item.partition.table, item.delta)
                    write_state(conn, item.partition.table, item.partition.year, after[item.partition], item.frame.height)
                _write_release(conn, after)
            for partition, path in staged.items():
                os.replace(path, self.path_of(partition))
        finally:
            for path in staged.values():
                path.unlink(missing_ok=True)
        return after

    @staticmethod
    def _lock(conn: Connection, expected: dict[Partition, str]) -> None:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        current = {Partition(*key): digest for key, digest in read_states(conn).items()}
        if current != expected:
            changed = sorted(p for p in current.keys() | expected.keys() if current.get(p) != expected.get(p))
            raise ConcurrentWrite(f"寫入期間有別的程序改了 {'、'.join(map(str, changed))}：先停掉另一個寫入者再重跑")

    # ---- 一致性 ----

    def states(self) -> dict[Partition, str]:
        """資料庫記載的每個快取檔雜湊。"""
        with self.database.connection() as conn:
            return {Partition(*key): digest for key, digest in read_states(conn).items()}

    def release(self) -> str | None:
        """目前的資料版本；daily 沒有資料時為 None。"""
        with self.database.connection() as conn:
            return read_release(conn)

    def recover(self) -> list[Partition]:
        """collector 啟動時（已持鎖）呼叫：清掉中斷留下的暫存檔，重建與資料庫不符的快取檔。"""
        for leftover in self.normalized_dir.rglob("*.parquet.tmp.*"):
            leftover.unlink(missing_ok=True)
        stale = self._stale(self.states())
        self._rebuild(stale)
        return stale

    def rebuild(self, table: str | None = None, year: int | None = None) -> list[Partition]:
        """由 PostgreSQL 重建快取檔（預設全部），回傳重建了哪些。"""
        wanted = [p for p in sorted(self.states()) if table in (None, p.table) and year in (None, p.year)]
        self._rebuild(wanted)
        return wanted

    def verify(self) -> list[Partition]:
        """逐表逐年比對資料庫與快取檔的內容，回傳不相等的分割（只看不改）。"""
        different = []
        for partition in sorted(self.states()):
            path = self.path_of(partition)
            with self.database.transaction(snapshot=True, timeout_s=_WRITE_TIMEOUT_S) as conn:
                rows = read_partition(conn, partition.table, partition.year)
            if not path.exists() or not same_rows(rows, self._read_cache(partition), partition.table):
                different.append(partition)
        return different

    def _ensure_consistent(self) -> dict[Partition, str]:
        states = self.states()
        if stale := self._stale(states):
            self._rebuild(stale)
            states = self.states()
        return states

    def _stale(self, states: dict[Partition, str]) -> list[Partition]:
        unknown = sorted(set(_partitions_on_disk(self.normalized_dir)) - set(states))
        if unknown:
            names = "、".join(map(str, unknown[:5]))
            raise CacheNotInDatabase(f"{self.normalized_dir} 有 {len(unknown)} 個檔案不在資料庫裡（{names}）：先完成移轉再寫入")
        return [p for p, digest in sorted(states.items()) if not _matches(self.path_of(p), digest)]

    def _rebuild(self, partitions: Iterable[Partition]) -> None:
        for partition in partitions:
            target = self.path_of(partition)
            with self.database.transaction(timeout_s=_WRITE_TIMEOUT_S) as conn:
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
                frame = read_partition(conn, partition.table, partition.year)
                staged = stage_parquet(frame, target)
                try:
                    digest = file_sha256(staged)
                    states = {Partition(*key): value for key, value in read_states(conn).items()}
                    if states.get(partition) != digest:  # Polars 換版後，同樣內容的檔案位元組可能不同
                        write_state(conn, partition.table, partition.year, digest, frame.height)
                        _write_release(conn, {**states, partition: digest})
                    os.replace(staged, target)
                finally:
                    staged.unlink(missing_ok=True)

    def _read_cache(self, partition: Partition) -> pl.DataFrame:
        # 讀進記憶體再解析：讀的是同一份內容，也不讓記憶體對映擋住之後的替換
        return pl.read_parquet(self.path_of(partition).read_bytes(), hive_partitioning=False)


def read_release(conn: Connection) -> str | None:
    row = conn.execute("SELECT data_version FROM market.release").fetchone()
    return row["data_version"] if row else None


def _write_release(conn: Connection, states: dict[Partition, str]) -> None:
    row = conn.execute("SELECT max(date) AS last FROM market.daily").fetchone()
    last: date | None = row["last"] if row else None
    version = None if last is None else combine_version(last, {p.relative_path: d for p, d in states.items()})
    conn.execute("UPDATE market.release SET data_version = %s, updated_at = now()", (version,))


def same_rows(rows: pl.DataFrame, cached: pl.DataFrame, table: str) -> bool:
    """資料庫內容與快取檔逐列逐欄相等（含空值）；舊檔的欄位型別先對齊。"""
    aligned = align(cached, table, fill_missing=True).sort(TABLE_KEYS[table])
    return rows.equals(aligned, null_equal=True)


def _strict(df: pl.DataFrame, table: str) -> pl.DataFrame:
    if extra := [c for c in df.columns if c not in TABLE_DTYPES[table]]:
        raise ValueError(f"{table} 有 schema 外的欄位：{extra}")
    return df


def _matches(path: Path, digest: str) -> bool:
    return path.exists() and file_sha256(path) == digest


def _partitions_on_disk(normalized_dir: Path) -> Iterable[Partition]:
    for table in MARKET_TABLES:
        for path in (normalized_dir / table).glob("year=*/data.parquet"):
            yield Partition(table, int(path.parent.name.removeprefix("year=")))
        if (normalized_dir / table / "data.parquet").exists():
            yield Partition(table, 0)
