"""`deploy/cutover/transfer.py`：舊 SQLite 與行情 Parquet 搬進 PostgreSQL。"""

import importlib.util
import json
import sqlite3
import sys
import uuid
from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

from conftest import ensure_user, make_daily_bars
from kstock.backfill_state import Checkpoint
from kstock.daemon.runstore import list_runs
from kstock.db import open_database
from kstock.ingest.lock import collector_lock
from kstock.models.schema import TABLE_DTYPES
from kstock.obs.alerts import AlertStore
from kstock.storage.market import MarketStore
from kstock.storage.parquet import ParquetStore

TOOL = Path(__file__).resolve().parents[2] / "deploy" / "cutover" / "transfer.py"
SCHEMA = Path(__file__).with_name("legacy_sqlite.json")
AT = "2026-12-24T21:43:29+08:00"
WATCHLIST, LAYOUT, LINE, GONE, JOB = (str(uuid.uuid5(uuid.NAMESPACE_URL, n)) for n in ("w", "l", "line", "gone", "job"))


@pytest.fixture
def tool(monkeypatch):
    spec = importlib.util.spec_from_file_location("deploy_transfer", TOOL)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # dataclass 要由這裡找到自己的模組
    spec.loader.exec_module(module)
    return module


def _create(path: Path, name: str) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    for statement in json.loads(SCHEMA.read_text(encoding="utf-8"))[name]:
        conn.execute(statement)
    return conn


def _insert(conn: sqlite3.Connection, table: str, **values) -> None:
    marks = ", ".join("?" * len(values))
    conn.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({marks})", tuple(values.values()))


def _line(line_id: str) -> str:
    return json.dumps({"id": line_id, "type": "trend_line", "note": "箱頂 1.0", "points": [{"price_raw": 100.0}]}, ensure_ascii=False)


@pytest.fixture
def legacy(test_settings):
    """切換前的資料夾：三個 SQLite 與行情快取檔；資料庫是空的，只有帳號。"""
    data = Path(test_settings.data_dir)
    app = _create(data / "app.sqlite3", "app")
    app.execute("PRAGMA user_version = 2")
    _insert(app, "watchlists", seq=3, id=WATCHLIST.upper(), body=json.dumps({"id": WATCHLIST, "symbols": ["2330"]}))
    _insert(app, "layouts", seq=1, id=LAYOUT, body=json.dumps({"id": LAYOUT, "name": "預設"}, ensure_ascii=False))
    _insert(app, "drawings", symbol="2330", body=json.dumps({"items": []}))
    _insert(app, "drawing_revisions", symbol="0050", rev=30, purged_rev=2)
    _insert(app, "drawing_items", seq=1, symbol="0050", id=LINE, body=_line(LINE), rev=29, updated_at=AT)
    _insert(app, "drawing_items", seq=2, symbol="0050", id=GONE, body=_line(GONE), rev=30, last_op_id=JOB, deleted_at=AT, updated_at=AT)
    _insert(app, "backtest_runs", seq=1, job_id=JOB, state="failed", spec="{}", spec_hash="x", submitted_at=AT, error='{"m": 1}')
    app.commit()
    app.close()

    ops = _create(data / "run" / "ops.sqlite3", "ops")
    for component in ("job_run", "alerts"):
        _insert(ops, "schema_version", component=component, version=1)
    _insert(
        ops, "job_run", id=7, run_id="r-1", job="prices", trade_date="2026-12-24", state="success", trigger_kind="schedule",
        interrupted=1, due_at=AT, created_at=AT, start_seq=35, finish_seq=36, rows=9,
    )
    _insert(ops, "alert", id=3, rule="freshness_lag", key="daily", light="red", notified="red", state="open", first_at=AT, last_at=AT, message="落後")
    ops.execute("DELETE FROM alert WHERE id = 9")
    ops.execute("UPDATE sqlite_sequence SET seq = 12 WHERE name = 'alert'")  # 發過 12 號，後來刪了
    _insert(ops, "daemon_state", key="catchup_floor", value="2026-12-23", updated_at=AT)
    ops.commit()
    ops.close()

    backfill = _create(data / "run" / "backfill.sqlite3", "backfill")
    _insert(backfill, "unit", table_name="daily", market="TSE", period="2008-01-02", status="done", rows=5, message="", quarantine="", updated_at=AT)
    _insert(backfill, "meta", key="backup", value="/x")
    backfill.commit()
    backfill.close()

    for year in (2025, 2026):
        _cache(data, f"daily/year={year}", make_daily_bars("2330", [f"{year}-03-02", f"{year}-03-03"], [100.0, 101.0]))
    names = pl.DataFrame({"symbol": ["2330", "9999"], "name": ["台積電", ""]}, schema_overrides=dict(TABLE_DTYPES["instrument"]))
    _cache(data, "instrument", names)  # 舊檔缺欄位、有空字串
    ensure_user(test_settings, "owner", "admin")
    return test_settings


def _cache(data: Path, folder: str, frame: pl.DataFrame) -> None:
    target = data / "normalized" / folder / "data.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    frame.write_parquet(target)


def _counts(settings) -> dict[str, int]:
    tables = [
        "app.watchlists", "app.layouts", "app.drawing_items", "app.drawing_revisions", "app.backtest_runs",
        "ops.job_run", "ops.alert", "ops.daemon_state", "ops.backfill_unit", "ops.backfill_meta",
        "market.daily", "market.instrument", "market.partition_state",
    ]
    with open_database(settings).connection() as conn:
        return {t: conn.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"] for t in tables}


def test_checking_writes_nothing(tool, legacy, capsys):
    before = {p: p.read_bytes() for p in Path(legacy.data_dir).rglob("*") if p.is_file() and p.suffix != ".lock"}

    assert tool.main(["--admin", "owner"], legacy) == 0

    assert "全部相符" in capsys.readouterr().out
    assert set(_counts(legacy).values()) == {0}
    after = {p: p.read_bytes() for p in Path(legacy.data_dir).rglob("*") if p.is_file() and p.suffix not in (".lock",)}
    assert {p: b for p, b in after.items() if p in before} == before
    assert not (Path(legacy.data_dir) / "backups").exists()


def test_apply_moves_everything_to_the_admin(tool, legacy):
    version = ParquetStore(settings_=legacy).data_version()

    assert tool.main(["--admin", "OWNER", "--apply"], legacy) == 0

    owner = ensure_user(legacy)
    with open_database(legacy).connection() as conn:
        rows = conn.execute("SELECT id, user_id, body, rev, last_op_id, deleted_at FROM app.drawing_items ORDER BY seq").fetchall()
        revision = conn.execute("SELECT rev, purged_rev FROM app.drawing_revisions").fetchone()
        watchlist = conn.execute("SELECT id, body FROM app.watchlists").fetchone()
        next_watchlist = conn.execute("INSERT INTO app.watchlists (user_id, id, body) VALUES (%s, %s, '{}') RETURNING seq", (owner.id, JOB)).fetchone()
        event = conn.execute("SELECT nextval('ops.job_event_seq') AS n").fetchone()
        job_id = conn.execute("SELECT nextval(pg_get_serial_sequence('ops.job_run', 'id')) AS n").fetchone()
        alert_id = conn.execute("SELECT nextval(pg_get_serial_sequence('ops.alert', 'id')) AS n").fetchone()
    # 已刪除的線也要搬：少了會讓其他分頁的增量同步漏掉刪除
    assert [(str(r["id"]), str(r["user_id"]), r["rev"], r["deleted_at"] is not None) for r in rows] == [
        (LINE, owner.id, 29, False), (GONE, owner.id, 30, True),
    ]
    assert rows[0]["body"] == json.loads(_line(LINE)) and revision == {"rev": 30, "purged_rev": 2}
    assert str(watchlist["id"]) == WATCHLIST and watchlist["body"]["symbols"] == ["2330"]
    assert (next_watchlist["seq"], event["n"], job_id["n"], alert_id["n"]) == (4, 37, 8, 13)

    [run] = list_runs(legacy)
    assert (run["run_id"], run["state"], run["trade_date"]) == ("r-1", "success", "2026-12-24")
    with open_database(legacy).connection() as conn:
        stored = conn.execute("SELECT interrupted, due_at FROM ops.job_run").fetchone()
    assert stored == {"interrupted": True, "due_at": datetime.fromisoformat(AT)}
    assert [a["key"] for a in AlertStore(legacy).list(open_only=True)] == ["daily"]
    assert list(Checkpoint(legacy).all()) == [("daily", "TSE", "2008-01-02")]

    store = MarketStore(settings_=legacy)
    assert store.release() == version == store.data_version()
    assert store.verify() == [] and store.recover() == []
    assert store.read_normalized("instrument")["name"].to_list() == ["台積電", ""]
    [backup] = (Path(legacy.data_dir) / "backups").iterdir()
    assert sorted(p.name for p in backup.rglob("*.sqlite3")) == ["app.sqlite3", "backfill.sqlite3", "ops.sqlite3"]


def test_a_mismatch_leaves_that_schema_untouched_and_a_rerun_completes(tool, legacy, monkeypatch, capsys):
    read = tool.read_partition

    def broken(conn, table, year):
        frame = read(conn, table, year)
        return frame.with_columns(pl.col("close") + 1) if (table, year) == ("daily", 2026) else frame

    monkeypatch.setattr(tool, "read_partition", broken)
    assert tool.main(["--admin", "owner", "--apply"], legacy) == 1
    counts = _counts(legacy)
    assert {n for t, n in counts.items() if t.startswith("market.")} == {0}  # 2025 年那一檔也一起回滾
    assert counts["app.drawing_items"] == 2 and counts["ops.job_run"] == 1

    monkeypatch.setattr(tool, "read_partition", read)
    assert tool.main(["--admin", "owner", "--apply"], legacy) == 1  # app、ops 已有資料：拒絕，不重複寫
    assert "目標已經有資料" in capsys.readouterr().out
    done = _counts(legacy)
    assert done["market.daily"] > 0 and {t: n for t, n in done.items() if not t.startswith("market.")} == {
        t: n for t, n in counts.items() if not t.startswith("market.")
    }
    assert tool.main(["--admin", "owner", "--apply"], legacy) == 1
    assert _counts(legacy) == done


@pytest.mark.parametrize(
    ("file", "statement", "reason"),
    [
        ("app.sqlite3", "UPDATE drawings SET body = '{\"items\": [{}]}'", "還有線條"),
        ("app.sqlite3", "PRAGMA user_version = 1", "只支援第 2 版"),
        ("app.sqlite3", "ALTER TABLE layouts ADD COLUMN extra TEXT", "欄位與預期不同"),
        ("run/ops.sqlite3", "UPDATE job_run SET due_at = '2026-12-24T21:43:29'", "沒有時區"),
        ("run/ops.sqlite3", "CREATE TABLE surprise (x)", "表與預期不同"),
    ],
)
def test_unexpected_sources_stop_that_schema(tool, legacy, capsys, file, statement, reason):
    with sqlite3.connect(Path(legacy.data_dir) / file) as conn:
        conn.execute(statement)

    assert tool.main(["--admin", "owner", "--apply"], legacy) == 1

    assert reason in capsys.readouterr().out
    schema = "app." if file.startswith("app") else "ops."
    assert {n for t, n in _counts(legacy).items() if t.startswith(schema)} == {0}


def test_refuses_without_the_lock_or_an_admin(tool, legacy, capsys):
    with collector_lock(legacy, wait=False):
        assert tool.main(["--admin", "owner", "--apply"], legacy) == 1
    ensure_user(legacy, "second", "member")
    assert tool.main(["--admin", "second", "--apply"], legacy) == 1
    assert tool.main(["--admin", "nobody", "--apply"], legacy) == 1
    out = capsys.readouterr().out
    assert "systemctl --user stop" in out and "不是管理者" in out and "沒有帳號 nobody" in out
    assert set(_counts(legacy).values()) == {0}
