"""PRAGMA user_version 遷移：v0 → v1、未來 v1 → v2 機制（以注入假遷移示範）。"""

from __future__ import annotations

import sqlite3

import pytest
from userstate_support import example

from kstock.userstate import MIGRATIONS, SchemaTooNewError, UserStateStore

TABLES = {"watchlists", "layouts", "drawings", "backtest_runs"}


def _inspect(path):
    conn = sqlite3.connect(path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()
    return version, tables, journal


def test_v0_to_v1(tmp_path):
    path = tmp_path / "app.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE legacy (x INTEGER)")
    conn.execute("INSERT INTO legacy VALUES (7)")
    conn.commit()
    conn.close()
    assert _inspect(path)[0] == 0

    UserStateStore(path)

    version, tables, journal = _inspect(path)
    assert (version, journal) == (1, "wal")
    assert TABLES | {"legacy"} <= tables
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT x FROM legacy").fetchone() == (7,)
    conn.close()


def _fake_v2(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE watchlists ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")


def test_future_v1_to_v2_preserves_data_and_runs_once(tmp_path):
    path = tmp_path / "app.sqlite3"
    doc = example("watchlist", "valid_core.json")
    UserStateStore(path).put_watchlist(doc)

    upgraded = UserStateStore(path, migrations=(*MIGRATIONS, _fake_v2))
    UserStateStore(path, migrations=(*MIGRATIONS, _fake_v2))  # 重開不重跑（重跑 ALTER 會報重複欄位）

    assert _inspect(path)[0] == 2
    assert upgraded.get_watchlist(doc["id"]).to_contract() == doc


def test_failed_migration_rolls_back_completely(tmp_path):
    path = tmp_path / "app.sqlite3"
    UserStateStore(path)

    def broken(conn):
        conn.execute("CREATE TABLE half_done (x)")
        raise RuntimeError("遷移中斷")

    with pytest.raises(RuntimeError, match="遷移中斷"):
        UserStateStore(path, migrations=(*MIGRATIONS, broken))
    version, tables, _ = _inspect(path)
    assert version == 1 and "half_done" not in tables


def test_newer_database_is_refused(tmp_path):
    path = tmp_path / "app.sqlite3"
    UserStateStore(path, migrations=(*MIGRATIONS, _fake_v2))
    with pytest.raises(SchemaTooNewError):
        UserStateStore(path)
    assert _inspect(path)[0] == 2
