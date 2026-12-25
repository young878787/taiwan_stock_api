"""結構遷移：只套用一次、失敗全回滾、舊程式拒絕新結構、編號檢查。"""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

import psycopg
import pytest

from kstock import db
from kstock.config.settings import PROJECT_ROOT
from kstock.db.migrate import MIGRATIONS_DIR, migration_files


def _write(directory: Path, *scripts: str) -> Path:
    for number, script in enumerate(scripts, 1):
        (directory / f"{number:04d}_step.sql").write_text(script, encoding="utf-8")
    return directory


@pytest.fixture
def blank(pg):
    """沒有任何結構的資料庫。"""
    pg.cluster.start()
    name = f"{pg.name}_blank"
    with pg.cluster.admin() as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    database = db.Database(pg.cluster.settings(name))
    yield database
    database.close()
    pg.cluster.drop(name)


def _versions(database) -> list[int]:
    with database.connection() as conn:
        return [r["version"] for r in conn.execute("SELECT version FROM public.schema_version ORDER BY version")]


def test_repository_migrations_are_applied_to_every_database(test_settings):
    assert _versions(db.open_database(test_settings)) == list(range(1, len(migration_files()) + 1))


def test_concurrent_start_applies_each_version_once(blank, tmp_path):
    directory = _write(tmp_path, "CREATE TABLE a(n int); INSERT INTO a VALUES (1);", "INSERT INTO a VALUES (2);")
    errors: list[BaseException] = []
    gate = threading.Barrier(8)

    def run() -> None:
        gate.wait()
        try:
            db.migrate(blank, directory)
        except BaseException as exc:  # 執行緒裡的失敗要帶回主執行緒
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == [] and _versions(blank) == [1, 2]
    with blank.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM a").fetchone()["n"] == 2


def test_concurrent_processes(blank, pg):
    """API 與 collector 同時啟動：兩個程序都成功，結構只建一次。"""
    code = (
        "import sys; from pg_cluster import Cluster; from kstock import db; c = Cluster(); "
        "c.socket_dir = sys.argv[1]; db.open_database(c.settings(sys.argv[2]))"
    )
    command = [sys.executable, "-c", code, str(pg.cluster.socket_dir), f"{pg.name}_blank"]
    env = {"PYTHONPATH": f"{PROJECT_ROOT / 'src'}:{PROJECT_ROOT / 'tests'}", "PATH": "/usr/bin:/bin"}
    running = [subprocess.Popen(command, env=env, stderr=subprocess.PIPE, text=True) for _ in range(3)]
    assert [(p.communicate(timeout=60)[1], p.returncode) for p in running] == [("", 0)] * 3
    assert _versions(blank) == list(range(1, len(migration_files()) + 1))


def test_failure_rolls_everything_back(blank, tmp_path):
    directory = _write(tmp_path, "CREATE TABLE a(n int);", "CREATE TABLE b(n int); SELECT 1/0;")
    with pytest.raises(psycopg.errors.DivisionByZero):
        db.migrate(blank, directory)
    with blank.connection() as conn:
        assert conn.execute("SELECT to_regclass('a') AS a, to_regclass('public.schema_version') AS v").fetchone() == {
            "a": None, "v": None,
        }


def test_older_program_refuses_a_newer_schema(blank, tmp_path):
    (tmp_path / "two").mkdir()
    (tmp_path / "one").mkdir()
    db.migrate(blank, _write(tmp_path / "two", "SELECT 1;", "SELECT 2;"))
    with pytest.raises(db.SchemaTooNew):
        db.migrate(blank, _write(tmp_path / "one", "SELECT 1;"))


@pytest.mark.parametrize("names", [["0002_a.sql"], ["0001_a.sql", "0003_b.sql"], ["1_a.sql"], ["0001_A.sql"]])
def test_numbering_is_checked(tmp_path, names):
    for name in names:
        (tmp_path / name).write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(ValueError, match="遷移檔"):
        migration_files(tmp_path)


def test_migrations_ship_with_the_package():
    assert MIGRATIONS_DIR.is_relative_to(PROJECT_ROOT / "src" / "kstock") and migration_files()
