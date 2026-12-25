"""一次性移轉：三個 SQLite 與行情 Parquet → PostgreSQL。切換驗收通過後整個 `deploy/cutover/` 刪除。

    uv run python deploy/cutover/transfer.py --admin <管理者帳號>            # 只核對，不留下任何資料
    uv run python deploy/cutover/transfer.py --admin <管理者帳號> --apply    # 先備份 SQLite 再寫入

- 前提：collector 與 API 都已停止（collector 沒停會拿不到鎖）、管理者帳號已用 `kstock.ops user add --admin` 建好。
- `app`、`ops`、`market` 各在一個交易內：寫入後從資料庫讀回，與來源逐列逐欄比對，任何一項不符就整個回滾。
  只核對時做完全一樣的事，最後一律回滾。
- 目標已經有資料的 schema 拒絕寫入；所以中途失敗修好後可以直接重跑，已完成的不會再寫一次。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import polars as pl
from psycopg import sql
from psycopg.types.json import Jsonb

from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings
from kstock.db import Database, open_database
from kstock.db.pool import Connection
from kstock.ingest.lock import LockBusy, collector_lock
from kstock.obs import now_taipei
from kstock.storage.market import Partition, partitions_on_disk, read_release, same_rows, write_release
from kstock.storage.market_sql import MARKET_TABLES, copy_rows, read_partition, write_state
from kstock.storage.merge import align
from kstock.storage.parquet import ParquetStore
from kstock.storage.version import file_sha256
from kstock.userstate.accounts import AccountError, Accounts

APP, OPS, BACKFILL = "app.sqlite3", "run/ops.sqlite3", "run/backfill.sqlite3"
APP_VERSION = 2
OPS_VERSIONS = {"alerts": 1, "job_run": 1}  # 兩個模組共用一個檔、各記各的版本
TIMEOUT_S = 600.0

Convert = Callable[[Any], Any]


class TransferError(RuntimeError):
    """來源或目標不符合預期：這個 schema 不寫入。"""


class _CheckOnly(Exception):
    """只核對：全部相符，回滾交易。"""


@dataclass(frozen=True)
class Table:
    """一張 SQLite 表搬到 PostgreSQL；`columns`：來源欄位 → (目標欄位, 轉換)，沒列出的欄位就是漏搬，會中止。"""

    source: str
    target: str
    columns: dict[str, tuple[str, Convert]]
    owned: bool = False  # 目標多一欄 user_id
    identity: str | None = None  # 目標的流水號欄：搬完接在最大值之後


def _same(value: Any) -> Any:
    return value


def _nullable(convert: Convert) -> Convert:
    return lambda value: None if value is None else convert(value)


def _moment(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise TransferError(f"時間沒有時區：{value}")
    return moment


def _keep(*names: str) -> dict[str, tuple[str, Convert]]:
    return {name: (name, _same) for name in names}


def _as(convert: Convert, *names: str) -> dict[str, tuple[str, Convert]]:
    return {name: (name, _nullable(convert)) for name in names}


APP_TABLES = (
    *(Table(n, f"app.{n}", _keep("seq") | _as(UUID, "id") | _as(json.loads, "body"), owned=True, identity="seq")
      for n in ("watchlists", "layouts")),
    Table("drawing_revisions", "app.drawing_revisions", _keep("symbol", "rev", "purged_rev"), owned=True),
    Table(
        "drawing_items", "app.drawing_items",
        _keep("seq", "symbol", "rev") | _as(UUID, "id", "last_op_id") | _as(json.loads, "body")
        | _as(_moment, "deleted_at", "updated_at"),
        owned=True, identity="seq",
    ),
    Table(
        "backtest_runs", "app.backtest_runs",
        _keep("seq", "state", "spec_hash", "data_version", "request_id") | _as(UUID, "job_id")
        | _as(json.loads, "spec", "result", "error") | _as(_moment, "submitted_at", "started_at", "finished_at"),
        owned=True, identity="seq",
    ),
)
OPS_TABLES = (
    Table(
        "alert", "ops.alert",
        _keep("id", "rule", "key", "light", "notified", "state", "message", "run_id")
        | _as(_moment, "first_at", "last_at", "resolved_at"),
        identity="id",
    ),
    Table(
        "job_run", "ops.job_run",
        _keep("id", "run_id", "job", "state", "trigger_kind", "attempt", "throttled", "start_seq", "finish_seq",
              "error_type", "rows", "message")
        | _as(bool, "interrupted") | _as(date.fromisoformat, "trade_date")
        | _as(_moment, "due_at", "deadline_at", "next_attempt_at", "created_at", "started_at", "finished_at"),
        identity="id",
    ),
    Table("daemon_state", "ops.daemon_state", _keep("key", "value") | _as(_moment, "updated_at")),
    Table("rate_limit", "ops.rate_limit", _keep("job") | _as(_moment, "at")),
    Table(
        "rerun_request", "ops.rerun_request",
        _keep("id", "job", "run_id") | _as(date.fromisoformat, "trade_date") | _as(_moment, "requested_at"),
        identity="id",
    ),
)
BACKFILL_TABLES = (
    Table(
        "unit", "ops.backfill_unit",
        _keep("table_name", "market", "period", "status", "rows", "message", "quarantine") | _as(_moment, "updated_at"),
    ),
    Table("meta", "ops.backfill_meta", _keep("key", "value")),
)


# ── 來源 ──


def _open(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise TransferError(f"找不到 {path}")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("BEGIN")  # 整段讀到同一個時點
    return conn


def back_up(data_dir: Path, folder: Path) -> None:
    """以 SQLite 備份 API 複製：含還在 -wal 裡的內容。"""
    for name in (APP, OPS, BACKFILL):
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with closing(_open(data_dir / name)) as source, closing(sqlite3.connect(target)) as copy:
            source.backup(copy)


def _tables_of(source: sqlite3.Connection) -> set[str]:
    return {r["name"] for r in source.execute("SELECT name FROM sqlite_master WHERE type = 'table'")} - {"sqlite_sequence"}


def _expect_tables(source: sqlite3.Connection, tables: Sequence[Table], known: set[str]) -> None:
    expected = {t.source for t in tables} | known
    if _tables_of(source) != expected:
        raise TransferError(f"來源的表與預期不同：{sorted(_tables_of(source) ^ expected)}")


# ── 一張表 ──


def _names(target: str) -> sql.Identifier:
    return sql.Identifier(*target.split("."))


def _refuse_existing(conn: Connection, targets: Sequence[str]) -> None:
    filled = [t for t in targets if conn.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(_names(t))).fetchone()]
    if filled:
        raise TransferError(f"目標已經有資料，沒有寫入：{'、'.join(filled)}")


def _store(value: Any) -> Any:
    return Jsonb(value) if isinstance(value, (dict, list)) else value


def _move(conn: Connection, source: sqlite3.Connection, table: Table, user_id: str | None) -> int:
    rows = source.execute(f"SELECT * FROM {table.source} ORDER BY rowid").fetchall()
    present = {r["name"] for r in source.execute(f"PRAGMA table_info({table.source})")}
    if present != set(table.columns):
        raise TransferError(f"{table.source} 的欄位與預期不同：{sorted(present ^ set(table.columns))}")
    names = [target for target, _ in table.columns.values()]
    wanted = [tuple(convert(row[name]) for name, (_, convert) in table.columns.items()) for row in rows]

    owner = [UUID(user_id)] if table.owned and user_id else []
    all_names = [*(["user_id"] if owner else []), *names]
    columns = sql.SQL(", ").join(map(sql.Identifier, all_names))
    with conn.cursor() as cursor:
        cursor.executemany(
            sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                _names(table.target), columns, sql.SQL(", ").join([sql.Placeholder()] * len(all_names))
            ),
            [[*owner, *map(_store, row)] for row in wanted],
        )
    stored = [tuple(r[n] for n in all_names) for r in conn.execute(sql.SQL("SELECT {} FROM {}").format(columns, _names(table.target)))]
    expected = [(*owner, *row) for row in wanted]
    order = _order_key(all_names)
    if sorted(stored, key=order) != sorted(expected, key=order):
        raise TransferError(f"{table.target} 讀回的內容與來源不同")
    if table.identity:
        used = [row[names.index(table.identity)] for row in wanted]
        _continue_after(conn, table, max([*used, _autoincrement(source, table.source)]))
    return len(rows)


def _order_key(names: Sequence[str]) -> Callable[[tuple], str]:
    """比對與順序無關（流水號本身就在比對的欄位裡）；`body` 之外的欄位足以分辨每一列。"""
    picked = [i for i, name in enumerate(names) if name not in ("body", "spec", "result", "error")]
    return lambda row: repr([str(row[i]) for i in picked])


def _autoincrement(source: sqlite3.Connection, table: str) -> int:
    """AUTOINCREMENT 表用過的最大號：比現存的大時也不能再發。"""
    if not source.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'").fetchone():
        return 0
    row = source.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (table,)).fetchone()
    return row["seq"] if row else 0


def _continue_after(conn: Connection, table: Table, last: int) -> None:
    # ALTER … RESTART 隨交易回滾，setval 不會
    conn.execute(
        sql.SQL("ALTER TABLE {} ALTER COLUMN {} RESTART WITH {}").format(
            _names(table.target), sql.Identifier(table.identity or ""), sql.Literal(last + 1)
        )
    )


# ── 三個 schema ──


def move_app(conn: Connection, folder: Path, user_id: str) -> Iterator[str]:
    _refuse_existing(conn, [t.target for t in APP_TABLES])
    with closing(_open(folder / APP)) as source:
        version = source.execute("PRAGMA user_version").fetchone()[0]
        if version != APP_VERSION:
            raise TransferError(f"{APP} 是第 {version} 版，只支援第 {APP_VERSION} 版：先用舊程式開一次")
        _expect_tables(source, APP_TABLES, {"drawings"})
        for row in source.execute("SELECT symbol, body FROM drawings"):
            if json.loads(row["body"]).get("items"):
                raise TransferError(f"舊表 drawings 的 {row['symbol']} 還有線條，不會搬：先確認內容")
        yield "drawings（舊表）：沒有線條，不搬"
        for table in APP_TABLES:
            yield f"{table.source}：{_move(conn, source, table, user_id):,} 列相符"


def move_ops(conn: Connection, folder: Path) -> Iterator[str]:
    _refuse_existing(conn, [t.target for t in (*OPS_TABLES, *BACKFILL_TABLES)])
    with closing(_open(folder / OPS)) as source:
        _expect_tables(source, OPS_TABLES, {"schema_version"})
        versions = {r["component"]: r["version"] for r in source.execute("SELECT component, version FROM schema_version")}
        if versions != OPS_VERSIONS:
            raise TransferError(f"{OPS} 的結構版本是 {versions}，只支援 {OPS_VERSIONS}：先用舊程式開一次")
        for table in OPS_TABLES:
            yield f"{table.source}：{_move(conn, source, table, None):,} 列相符"
        last = source.execute("SELECT max(max(coalesce(start_seq, 0)), max(coalesce(finish_seq, 0))) FROM job_run").fetchone()[0]
        conn.execute(sql.SQL("ALTER SEQUENCE ops.job_event_seq RESTART WITH {}").format(sql.Literal((last or 0) + 1)))
    with closing(_open(folder / BACKFILL)) as source:
        _expect_tables(source, BACKFILL_TABLES, set())
        for table in BACKFILL_TABLES:
            yield f"backfill.{table.source}：{_move(conn, source, table, None):,} 列相符"


def move_market(conn: Connection, store: ParquetStore) -> Iterator[str]:
    targets = [f"market.{t}" for t in MARKET_TABLES]
    _refuse_existing(conn, [*targets, "market.partition_state"])
    # 已確認是空的：在交易內截斷會換新檔，回滾時整個丟掉，不留下數 GB 的空洞
    conn.execute(sql.SQL("TRUNCATE {}").format(sql.SQL(", ").join(map(_names, targets))))
    found = sorted(partitions_on_disk(store.normalized_dir))
    on_disk = {p.relative_to(store.normalized_dir).as_posix() for p in store.normalized_dir.rglob("*") if p.is_file()}
    if unknown := sorted(on_disk - {p.relative_path for p in found}):
        raise TransferError(f"normalized/ 有不認得的檔案：{unknown[:5]}")
    digests: dict[Partition, str] = {}
    for table in MARKET_TABLES:
        years = [p for p in found if p.table == table]
        rows = 0
        for partition in years:
            path = store.normalized_dir / partition.relative_path
            digests[partition] = file_sha256(path)
            cached = pl.read_parquet(path.read_bytes(), hive_partitioning=False)
            copy_rows(conn, _names(f"market.{table}"), align(cached, table, fill_missing=True))
            if not same_rows(read_partition(conn, table, partition.year), cached, table):
                raise TransferError(f"{partition} 讀回的內容與 Parquet 不同")
            write_state(conn, table, partition.year, digests[partition], cached.height)
            rows += cached.height
        total = conn.execute(sql.SQL("SELECT count(*) AS n FROM {}").format(_names(f"market.{table}"))).fetchone()
        if total is None or total["n"] != rows:
            raise TransferError(f"{table} 的總列數與 Parquet 不同")
        yield f"{table}：{len(years)} 個檔、{rows:,} 列相符"
    conn.execute(sql.SQL("ANALYZE {}").format(sql.SQL(", ").join(map(_names, targets))))
    write_release(conn, digests)
    if (release := read_release(conn)) != store.data_version():
        raise TransferError(f"資料版本不同：資料庫 {release}、檔案 {store.data_version()}")
    yield f"資料版本 {release}，與切換前相同"


# ── 執行 ──


def _run(database: Database, name: str, apply: bool, move: Callable[[Connection], Iterator[str]]) -> bool:
    print(f"[{name}]")
    try:
        with database.transaction(timeout_s=TIMEOUT_S) as conn:
            for line in move(conn):
                print(f"  {line}", flush=True)
            if not apply:
                raise _CheckOnly
    except _CheckOnly:
        print("  全部相符（只核對，沒有寫入）")
    except Exception as exc:  # noqa: BLE001 — 任何失敗都整個 schema 回滾，並繼續核對其他 schema
        print(f"  失敗，這個 schema 沒有寫入：{type(exc).__name__}: {exc}")
        return False
    else:
        print("  已寫入")
    return True


def transfer(settings: Settings, admin: str, apply: bool) -> bool:
    data_dir = Path(settings.data_dir)
    user = Accounts(settings).find(admin)
    if not user.is_admin:
        raise TransferError(f"{user.username} 不是管理者")
    database = open_database(settings)
    folder = data_dir
    if apply:
        folder = data_dir / "backups" / f"sqlite-{now_taipei():%Y%m%d-%H%M%S}"
        back_up(data_dir, folder)
        print(f"SQLite 已備份到 {folder}")
    results = [
        _run(database, "app", apply, lambda conn: move_app(conn, folder, user.id)),
        _run(database, "ops", apply, lambda conn: move_ops(conn, folder)),
        _run(database, "market", apply, lambda conn: move_market(conn, ParquetStore(settings_=settings))),
    ]
    return all(results)


def main(argv: Sequence[str] | None = None, settings: Settings = default_settings) -> int:
    parser = argparse.ArgumentParser(description="一次性移轉：SQLite 與行情 Parquet → PostgreSQL（預設只核對）")
    parser.add_argument("--admin", required=True, help="個人資料要歸給哪個管理者帳號")
    parser.add_argument("--apply", action="store_true", help="真的寫入；不加時只核對")
    args = parser.parse_args(argv)
    try:
        with collector_lock(settings, wait=False):
            done = transfer(settings, args.admin, args.apply)
    except LockBusy:
        print("collector 還在執行：先 systemctl --user stop kstock-collector kstock-api")
        return 1
    except (TransferError, AccountError) as exc:
        print(f"沒有寫入：{exc}")
        return 1
    print("完成" if done else "有項目失敗，修正後重跑（已寫入的 schema 會被拒絕，不會重複）")
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
