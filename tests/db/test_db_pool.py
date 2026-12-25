"""連線池：設定檢查、時區與逾時、交易、斷線與恢復、密碼不外洩。"""

from __future__ import annotations

import threading
import time
from datetime import datetime

import psycopg
import pytest

from kstock import db
from kstock.obs.errors import ErrorType, classify


def test_missing_settings_name_the_keys(test_settings, monkeypatch):
    object.__setattr__(test_settings, "db_password", "")
    with pytest.raises(db.DatabaseNotConfigured, match="KSTOCK_DB_PASSWORD") as excinfo:
        db.open_database(test_settings)
    assert "KSTOCK_DB_HOST" not in str(excinfo.value)


def test_password_stays_out_of_repr_and_errors(test_settings):
    object.__setattr__(test_settings, "db_password", "hunter2-secret")
    object.__setattr__(test_settings, "db_host", "/nonexistent-kstock")
    assert "hunter2-secret" not in repr(test_settings)
    with pytest.raises(RuntimeError) as excinfo:  # 測試攔截：不是拋棄式叢集
        db.open_database(test_settings)
    assert "hunter2-secret" not in str(excinfo.value)


def test_one_pool_per_database_with_taipei_time_and_limits(test_settings):
    database = db.open_database(test_settings)
    assert db.open_database(test_settings) is database
    assert test_settings.db_password not in repr(database)
    with database.connection() as conn:
        shown = {n: conn.execute(f"SHOW {n}").fetchone()[n] for n in ("lock_timeout", "statement_timeout")}
        zone = conn.execute("SELECT current_setting('timezone') AS tz").fetchone()["tz"]
        now = conn.execute("SELECT now() AS now").fetchone()["now"]
    assert shown == {"lock_timeout": "5s", "statement_timeout": "10s"} and zone == "Asia/Taipei"
    assert isinstance(now, datetime) and now.utcoffset().total_seconds() == 8 * 3600


def test_transaction_rolls_back_as_a_whole(test_settings):
    database = db.open_database(test_settings)
    with database.connection() as conn:
        conn.execute("CREATE TABLE t(n int)")
    with pytest.raises(ZeroDivisionError), database.transaction() as conn:
        conn.execute("INSERT INTO t VALUES (1)")
        raise ZeroDivisionError
    with database.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM t").fetchone()["n"] == 0


def test_snapshot_is_read_only_and_consistent(test_settings):
    database = db.open_database(test_settings)
    with database.connection() as conn:
        conn.execute("CREATE TABLE t(n int)")
    with database.transaction(snapshot=True) as reader:
        assert reader.execute("SELECT count(*) AS n FROM t").fetchone()["n"] == 0
        with database.connection() as writer:
            writer.execute("INSERT INTO t VALUES (1)")
        assert reader.execute("SELECT count(*) AS n FROM t").fetchone()["n"] == 0
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction), database.transaction(snapshot=True) as reader:
        reader.execute("INSERT INTO t VALUES (2)")


def test_timeout_only_applies_inside_the_transaction(test_settings):
    database = db.open_database(test_settings)
    with pytest.raises(psycopg.errors.QueryCanceled), database.transaction(timeout_s=0.05) as conn:
        conn.execute("SELECT pg_sleep(5)")
    with database.connection() as conn:
        assert conn.execute("SHOW statement_timeout").fetchone()["statement_timeout"] == "10s"


def test_more_threads_than_connections(test_settings):
    database = db.open_database(test_settings)
    seen = []

    def work() -> None:
        with database.connection() as conn:
            seen.append(conn.execute("SELECT pg_backend_pid() AS pid, pg_sleep(0.02)").fetchone()["pid"])

    threads = [threading.Thread(target=work) for _ in range(40)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(seen) == 40 and len(set(seen)) <= db.MAX_CONNECTIONS


def test_stopped_database_fails_fast_and_recovers(test_settings, pg):
    database = db.open_database(test_settings)
    pg.cluster.stop()
    try:
        with pytest.raises(db.DatabaseUnavailable, match=pg.name) as excinfo, database.connection() as conn:
            conn.execute("SELECT 1")
        assert classify(excinfo.value) is ErrorType.NETWORK
        started = time.monotonic()
        for _ in range(5):  # 已知斷線：不再等滿逾時
            with pytest.raises(db.DatabaseUnavailable), database.connection():
                pass
        assert time.monotonic() - started < 1
    finally:
        pg.cluster.resume()
    with database.connection() as conn:
        assert conn.execute("SELECT 1 AS one").fetchone() == {"one": 1}


def test_connection_lost_mid_query_is_unavailable(test_settings):
    database = db.open_database(test_settings)
    with pytest.raises(db.DatabaseUnavailable), database.connection() as conn, database.connection() as other:
        pid = conn.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
        other.execute("SELECT pg_terminate_backend(%s)", (pid,))
        conn.execute("SELECT 1")
    with database.connection() as conn:
        assert conn.execute("SELECT 1 AS one").fetchone() == {"one": 1}
