"""obs.opsdb：ops.sqlite3 的連線與各元件獨立的 schema 版本。"""

from __future__ import annotations

import sqlite3
import threading

import pytest

from kstock.obs import opsdb

V1 = "CREATE TABLE job_run(id INTEGER PRIMARY KEY, job TEXT);\nCREATE INDEX job_run_job ON job_run(job);"
V2 = "ALTER TABLE job_run ADD COLUMN state TEXT; INSERT INTO job_run(job, state) VALUES ('a;b', 'x');"


def _tables(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_connect_creates_dirs_wal_and_busy_timeout(tmp_path):
    path = tmp_path / "run" / "ops.sqlite3"
    conn = opsdb.connect(path)
    assert path.exists()
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 5000
    assert conn.execute("SELECT 1 AS n").fetchone()["n"] == 1
    conn.close()


def test_readonly_missing_raises_and_does_not_create(tmp_path):
    path = tmp_path / "run" / "ops.sqlite3"
    with pytest.raises(opsdb.OpsDbMissing):
        opsdb.connect(path, readonly=True)
    assert not path.parent.exists()


def test_readonly_can_read_but_not_write(tmp_path):
    path = tmp_path / "a ?#%" / "ops.sqlite3"
    writer = opsdb.connect(path)
    opsdb.migrate(writer, "jobs", [V1])
    reader = opsdb.connect(path, readonly=True)
    writer.execute("INSERT INTO job_run(job) VALUES ('prices')")
    assert reader.execute("SELECT job FROM job_run").fetchone()["job"] == "prices"
    with pytest.raises(sqlite3.OperationalError):
        reader.execute("INSERT INTO job_run(job) VALUES ('x')")
    reader.close()
    writer.close()


def test_migrate_is_incremental_and_per_component(tmp_path):
    conn = opsdb.connect(tmp_path / "ops.sqlite3")
    assert opsdb.migrate(conn, "jobs", [V1]) == 1
    assert opsdb.migrate(conn, "jobs", [V1]) == 1
    assert opsdb.migrate(conn, "jobs", [V1, V2]) == 2
    assert opsdb.migrate(conn, "alerts", ["CREATE TABLE t(x)"]) == 1
    assert conn.execute("SELECT job FROM job_run").fetchone()["job"] == "a;b"
    rows = dict(conn.execute("SELECT component, version FROM schema_version").fetchall())
    assert rows == {"jobs": 2, "alerts": 1}
    conn.close()


def test_failed_migration_rolls_back(tmp_path):
    conn = opsdb.connect(tmp_path / "ops.sqlite3")
    opsdb.migrate(conn, "jobs", [V1])
    with pytest.raises(sqlite3.OperationalError):
        opsdb.migrate(conn, "jobs", [V1, "CREATE TABLE half(x); CREATE TABLE broken("])
    assert "half" not in _tables(conn)
    assert opsdb.migrate(conn, "jobs", [V1]) == 1
    conn.close()


def test_newer_database_than_code_is_rejected(tmp_path):
    conn = opsdb.connect(tmp_path / "ops.sqlite3")
    opsdb.migrate(conn, "jobs", [V1, V2])
    with pytest.raises(RuntimeError):
        opsdb.migrate(conn, "jobs", [V1])
    conn.close()


def test_concurrent_migrate_applies_once(tmp_path):
    path = tmp_path / "ops.sqlite3"
    opsdb.connect(path).close()
    errors: list[Exception] = []

    def work() -> None:
        try:
            conn = opsdb.connect(path)
            opsdb.migrate(conn, "jobs", [V1, V2])
            conn.close()
        except Exception as exc:  # 收集後由主執行緒斷言
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    conn = opsdb.connect(path)
    assert conn.execute("SELECT count(*) FROM job_run").fetchone()[0] == 1
    conn.close()


def test_transaction_rolls_back_on_error(tmp_path):
    conn = opsdb.connect(tmp_path / "ops.sqlite3")
    conn.execute("CREATE TABLE t(x)")
    with pytest.raises(ValueError):
        with opsdb.transaction(conn):
            conn.execute("INSERT INTO t VALUES (1)")
            raise ValueError
    with opsdb.transaction(conn):
        conn.execute("INSERT INTO t VALUES (2)")
    assert [r[0] for r in conn.execute("SELECT x FROM t")] == [2]
    conn.close()
