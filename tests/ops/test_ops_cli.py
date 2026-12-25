"""`kstock.ops`：status、jobs、logs、payload、alerts、rerun（直接執行與排隊兩條路）。"""

from __future__ import annotations

import gzip
import io
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "daemon"))

from daemon_support import MON, TUE, FakeJobs, Harness, at, make_settings, write_daily  # noqa: E402

from kstock.daemon.runstore import RunStore  # noqa: E402
from kstock.ingest.job import JobResult  # noqa: E402
from kstock.ingest.lock import CollectorLock, is_locked  # noqa: E402
from kstock.obs import NetworkError, shutdown_logging  # noqa: E402
from kstock.ops.cli import main  # noqa: E402
from kstock.ops.logquery import query_logs  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_logging():
    yield
    shutdown_logging()


def ops(harness, *argv, **kwargs) -> tuple[int, str]:
    out = io.StringIO()
    kwargs.setdefault("registry", harness.jobs.registry())
    code = main(list(argv), settings=harness.settings, clock=harness.clock, out=out, **kwargs)
    return code, out.getvalue()


@pytest.fixture
def ran(tmp_path) -> Harness:
    from kstock.obs import setup_logging

    harness = Harness(tmp_path, at(MON, "09:00"))
    setup_logging(harness.settings, clock=harness.clock, stream=io.StringIO())
    write_daily(harness.settings, MON)
    harness.jobs.script["institutional"] = [KeyError("boom")]
    harness.start()
    harness.run_until(at(MON, "23:55"), minutes=15)  # 觸發時間都是 15 分的倍數
    return harness


def failed_run(harness) -> str:
    (run,) = harness.store.list_runs(state="failed")
    return run["run_id"]


def test_status_and_jobs(ran):
    code, text = ops(ran, "status")
    assert code == 0 and "red" in text and "institutional" in text and "daily" in text
    code, text = ops(ran, "status", "--json")
    assert json.loads(text)["overall"] == "red"
    code, text = ops(ran, "jobs", "--since", "3d", "--state", "failed")
    assert code == 0 and failed_run(ran) in text and "prices" not in text
    code, text = ops(ran, "jobs", "--job", "margin", "--json")
    assert [r["job"] for r in json.loads(text)["runs"]] == ["margin"]


def test_alerts(ran):
    code, text = ops(ran, "alerts", "--open")
    assert code == 0 and "job_failed" in text
    code, text = ops(ran, "alerts", "--json")
    assert any(a["rule"] == "job_failed" for a in json.loads(text)["alerts"])


def test_logs_by_run_category_level_and_since(ran):
    run_id = failed_run(ran)
    code, text = ops(ran, "logs", "--run", run_id, "--json")
    body = json.loads(text)
    assert code == 0 and not body["truncated"]
    assert {e["run_id"] for e in body["events"]} == {run_id}
    assert {"job_started", "job_failed"} <= {e["event"] for e in body["events"]}
    assert [e["ts"] for e in body["events"]] == sorted(e["ts"] for e in body["events"])
    code, text = ops(ran, "logs", "--category", "scheduler", "--level", "ERROR", "--since", "2026-12-21")
    assert code == 0 and "job_failed" in text and "job_started" not in text
    assert "KeyError" in text  # 人看的格式附 traceback 末行
    code, text = ops(ran, "logs", "--since", "2026-12-22")
    assert code == 0 and "job_started" not in text


def test_logs_query_reads_gzip_and_limits(tmp_path):
    folder = tmp_path / "ingest"
    folder.mkdir()

    def line(n, day="2026-12-01", **extra):
        event = {"ts": f"{day}T10:00:{n:02d}.000+08:00", "level": "INFO", "category": "ingest", "event": "e", **extra}
        return (json.dumps(event) + "\n").encode()

    (folder / "ingest-2026-12-01.jsonl.gz").write_bytes(
        gzip.compress(line(1, run_id="a")) + gzip.compress(line(2, run_id="a"))
    )
    (folder / "ingest-2026-12-02.jsonl").write_bytes(line(3, "2026-12-02", run_id="a") + b'{"ts": "trunc')
    events, truncated = query_logs(tmp_path, run_id="a")
    assert [e["ts"][17:19] for e in events] == ["01", "02", "03"] and not truncated
    events, truncated = query_logs(tmp_path, run_id="a", limit=2)
    assert [e["ts"][17:19] for e in events] == ["02", "03"] and truncated
    events, _ = query_logs(tmp_path, since="2026-12-02")
    assert len(events) == 1
    assert query_logs(tmp_path, run_id="a' OR '1'='1") == ([], False)
    assert query_logs(tmp_path / "missing") == ([], False)
    with pytest.raises(ValueError):
        query_logs(tmp_path, category="../etc")


def test_payload_lists_files_and_rejects_traversal(ran):
    folder = ran.settings.log_dir / "payloads" / "r-20261221-x-0001"
    folder.mkdir(parents=True)
    (folder / "twse-T86.json.gz").write_bytes(gzip.compress(b"{}"))
    code, text = ops(ran, "payload", "r-20261221-x-0001")
    assert code == 0 and "twse-T86.json.gz" in text
    code, text = ops(ran, "payload", "r-nothing")
    assert code == 1
    code, text = ops(ran, "payload", "../../etc")
    assert code == 2


def test_rebuild_cache(ran):
    path = ran.settings.normalized_dir / "daily" / "year=2026" / "data.parquet"
    before = path.read_bytes()
    path.unlink()
    code, text = ops(ran, "rebuild-cache", "--table", "daily", "--year", "2026")
    assert code == 0 and "daily 2026" in text and path.read_bytes() == before
    assert ops(ran, "rebuild-cache", "--table", "margin")[0] == 1
    daemon_lock = CollectorLock(ran.settings)
    assert daemon_lock.acquire()
    code, text = ops(ran, "rebuild-cache")
    daemon_lock.release()
    assert code == 2 and "先停 collector" in text


def test_rerun_runs_directly_when_daemon_is_down(ran):
    ran.jobs.calls.clear()
    assert "institutional" in ops(ran, "alerts", "--open")[1]
    code, text = ops(ran, "rerun", "institutional", "--date", "2026-12-21")
    assert code == 0 and "success" in text
    assert "job_failed/institutional" not in ops(ran, "alerts", "--open")[1]
    assert ran.jobs.of("institutional") == [MON]
    row = ran.rows("institutional")[-1]
    assert row["trigger"] == "manual" and row["state"] == "success"
    assert not is_locked(ran.settings)


def test_rerun_direct_runs_chain_and_reports_failure(ran):
    ran.jobs.calls.clear()
    code, _ = ops(ran, "rerun", "prices", "--date", "2026-12-21")
    assert code == 0 and ran.jobs.names() == ["prices", "serving_rebuild", "intraday_bars"]
    ran.jobs.script["margin"] = [NetworkError("x")]
    code, text = ops(ran, "rerun", "margin", "--date", "2026-12-21")
    assert code == 1 and "failed" in text  # 手動執行只跑一次，不排重試


def test_rerun_defaults_to_last_trading_day(ran):
    ran.jobs.calls.clear()
    ran.clock.now = at(TUE, "09:00")  # 週二 21:45 未到：預設是最近一個已過觸發時間的交易日
    code, _ = ops(ran, "rerun", "corporate")
    assert code == 0 and ran.jobs.of("corporate") == [MON]


def test_rerun_queues_while_daemon_holds_lock(ran):
    ran.jobs.calls.clear()
    daemon_lock = CollectorLock(ran.settings)
    assert daemon_lock.acquire()
    cli_jobs = FakeJobs()  # CLI 自己的工作表：排隊時不得被呼叫
    steps = []

    def sleep(seconds):
        steps.append(seconds)
        assert len(steps) < 20
        ran.clock.advance(seconds=seconds)
        ran.service.step()  # 「daemon」處理請求

    code, text = ops(
        ran, "rerun", "institutional", "--date", "2026-12-21", registry=cli_jobs.registry(), sleep=sleep
    )
    daemon_lock.release()
    assert code == 0 and "排隊" in text and "success" in text
    assert cli_jobs.calls == [] and ran.jobs.of("institutional") == [MON]
    assert ran.rows("institutional")[-1]["trigger"] == "manual"


def test_rerun_no_wait_only_enqueues(ran):
    ran.jobs.calls.clear()
    daemon_lock = CollectorLock(ran.settings)
    assert daemon_lock.acquire()
    code, text = ops(ran, "rerun", "margin", "--date", "2026-12-21", "--no-wait")
    daemon_lock.release()
    assert code == 0 and "排隊" in text and ran.jobs.calls == []
    store = RunStore(ran.settings)
    assert [r["job"] for r in store.pending_requests()] == ["margin"]


def test_rerun_takes_over_when_lock_holder_disappears(ran):
    """backfill 等非 daemon 持鎖者結束後，CLI 自己拿鎖執行。"""
    ran.jobs.calls.clear()
    other = CollectorLock(ran.settings)
    assert other.acquire()
    code, _ = ops(ran, "rerun", "margin", "--date", "2026-12-21", sleep=lambda s: other.release())
    assert code == 0 and ran.jobs.of("margin") == [MON]
    assert RunStore(ran.settings).pending_requests() == []


def test_rerun_timeout_keeps_the_lock_while_the_thread_lives(ran, monkeypatch):
    release = threading.Event()

    def blocked(ctx):
        release.wait(10)
        return JobResult()

    ran.jobs.script["margin"] = [blocked]
    monkeypatch.setattr("kstock.daemon.service.wait", lambda futures, timeout: (set(), set(futures)))
    try:
        code, text = ops(ran, "rerun", "margin", "--date", "2026-12-21")
        assert code == 1 and "逾時" in text
        assert is_locked(ran.settings)  # 鎖留到行程結束
    finally:
        release.set()


def test_rerun_rejects_unknown_job_and_bad_date(tmp_path):
    harness = Harness(tmp_path, at(MON, "09:00"), settings=make_settings(tmp_path))
    assert ops(harness, "rerun", "nope")[0] == 2
    with pytest.raises(SystemExit):
        ops(harness, "rerun", "prices", "--date", "yesterday")


def test_database_down(ran, pg):
    pg.cluster.stop()
    try:
        code, text = ops(ran, "status")
        assert code == 0 and "燈號：red" in text and "資料庫連不上" in text and "daily" in text
        for command in (("jobs",), ("alerts",), ("user", "list"), ("rerun", "margin", "--date", "2026-12-21")):
            code, text = ops(ran, *command)
            assert code == 2 and "資料庫連不上" in text, command
    finally:
        pg.cluster.resume()
    assert not is_locked(ran.settings)


# ── 帳號管理 ──


def _user(settings, monkeypatch, *argv, answers=()) -> tuple[int, str]:
    replies = iter(answers)
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(replies))
    out = io.StringIO()
    return main(["user", *argv], settings=settings, out=out), out.getvalue()


def test_user_commands(test_settings, monkeypatch):
    from kstock.userstate import Accounts

    accounts = Accounts(test_settings)
    assert "還沒有帳號" in _user(test_settings, monkeypatch, "list")[1]
    code, text = _user(test_settings, monkeypatch, "add", "owner", "--admin", answers=["first-pass", "first-pass"])
    assert code == 0 and "管理者" in text and accounts.verify("owner", "first-pass").is_admin
    assert _user(test_settings, monkeypatch, "add", "OWNER", answers=["first-pass"] * 2)[0] == 2
    for answers in (["short"], ["first-pass", "different"]):
        assert _user(test_settings, monkeypatch, "add", "family", answers=answers)[0] == 2
    assert _user(test_settings, monkeypatch, "add", "family", answers=["family-pass"] * 2)[0] == 0

    token = accounts.open_session(accounts.find("family").id)
    assert _user(test_settings, monkeypatch, "passwd", "family", answers=["changed-pass"] * 2)[0] == 0
    assert accounts.session_user(token) is None and accounts.verify("family", "changed-pass")
    assert _user(test_settings, monkeypatch, "disable", "family")[0] == 0
    assert accounts.verify("family", "changed-pass") is None
    text = _user(test_settings, monkeypatch, "list")[1]
    assert "owner　管理者　使用中" in text and "family　一般　已停用" in text and "pass" not in text
    assert _user(test_settings, monkeypatch, "enable", "family")[0] == 0
    assert accounts.verify("family", "changed-pass")
    assert _user(test_settings, monkeypatch, "disable", "nobody")[0] == 2
