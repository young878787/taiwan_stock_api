"""`pg_dump` 備份：頻率、保留份數、失敗不動舊檔、密碼不外洩、可還原。"""

from __future__ import annotations

import subprocess
from datetime import date, timedelta

import pytest
from conftest import make_daily_bars

from kstock.db import DatabaseUnavailable, open_database
from kstock.db import backup as module
from kstock.db.backup import backups, pg_program, run_backup
from kstock.storage.market import MarketStore

DAY = date(2026, 12, 25)


@pytest.fixture
def fake_dump(monkeypatch):
    def dump(settings, target, schemas):
        target.write_text(",".join(schemas))
        return target

    monkeypatch.setattr(module, "_dump", dump)


def test_schedule_and_retention(test_settings, fake_dump):
    for offset in range(40):
        run_backup(test_settings, DAY + timedelta(days=offset))
    folder = test_settings.backup_dir
    assert folder == test_settings.data_dir / "backups" / "postgres"
    last = DAY + timedelta(days=39)
    expected = [f"state-{last - timedelta(days=n):%Y%m%d}.dump" for n in reversed(range(7))]
    assert [p.name for p in backups(folder, "state")] == expected
    weekly = [f"market-{DAY + timedelta(days=n):%Y%m%d}.dump" for n in (14, 21, 28, 35)]
    assert [p.name for p in backups(folder, "market")] == weekly
    assert run_backup(test_settings, last).removed == (), "同一天重做不增加份數"


def test_restores_into_an_empty_database(test_settings, pg):
    store = MarketStore(settings_=test_settings)
    store.write_normalized("daily", make_daily_bars())
    result = run_backup(test_settings, DAY)
    assert [p.name for p in result.created] == ["state-20261225.dump", "market-20261225.dump"]
    assert result.size > 0 and all(p.stat().st_mode & 0o077 == 0 for p in result.created)
    with store.database.connection() as conn:
        conn.execute("DROP SCHEMA market, app, ops CASCADE; DROP TABLE public.schema_version")
    for path in result.created:
        # public 本來就存在，建立它的那一步會報錯但不影響內容，所以不用 --exit-on-error
        subprocess.run(
            [pg_program("pg_restore"), "--no-owner", f"--host={test_settings.db_host}", f"--port={test_settings.db_port}",
             f"--username={test_settings.db_user}", f"--dbname={test_settings.db_name}", str(path)],
            capture_output=True, timeout=60,
        )
    assert store.verify() == [] and store.release() == store.data_version()
    with store.database.connection() as conn:
        assert conn.execute("SELECT max(version) AS v FROM public.schema_version").fetchone()["v"] >= 2


def test_failure_keeps_old_backups_and_leaves_no_partial_file(test_settings, monkeypatch):
    run_backup(test_settings, DAY)
    before = {p.name: p.read_bytes() for p in test_settings.backup_dir.iterdir()}
    monkeypatch.setitem(module.SCHEMAS, "state", ("no_such_schema",))
    with pytest.raises(RuntimeError, match="no matching schemas"):
        run_backup(test_settings, DAY + timedelta(days=1))
    assert {p.name: p.read_bytes() for p in test_settings.backup_dir.iterdir()} == before


def test_password_is_not_on_the_command_line(test_settings, monkeypatch):
    seen = {}

    def run(command, **kwargs):
        seen.update(command=command, env=kwargs["env"])
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(module.subprocess, "run", run)
    object.__setattr__(test_settings, "db_password", "p4ss-word")
    module._dump(test_settings, test_settings.data_dir.parent / "x.dump", ("app",))
    assert "p4ss-word" not in " ".join(seen["command"]) and seen["env"]["PGPASSWORD"] == "p4ss-word"


def test_database_down_is_reported_as_unavailable(test_settings, pg):
    open_database(test_settings)
    pg.cluster.stop()
    try:
        with pytest.raises(DatabaseUnavailable):
            run_backup(test_settings, DAY)
    finally:
        pg.cluster.resume()
