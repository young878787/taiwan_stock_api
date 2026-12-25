"""逾時、卡住的工作、看門狗、心跳、sd_notify、SIGTERM 停機、collector 鎖、真實程序煙霧測試。"""

from __future__ import annotations

import asyncio
import contextvars
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from daemon_support import MON, TUE, Harness, ManualRunner, at, make_settings, write_daily

from kstock.config.settings import PROJECT_ROOT
from kstock.daemon.sdnotify import Notifier
from kstock.daemon.service import STOP_TIMEOUT_S
from kstock.daemon.worker import start_thread
from kstock.ingest.lock import CollectorLock, LockBusy, collector_lock, is_locked
from kstock.obs.alerts import AlertStore


class NotifySocket:
    def __init__(self, abstract: bool = True) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        if abstract:
            self.address = f"@kstock-test-{secrets.token_hex(8)}"
            self.sock.bind("\0" + self.address[1:])
        else:
            self.address = str(Path(tempfile.mkdtemp(prefix="ks-")) / "n")
            self.sock.bind(self.address)
        self.sock.setblocking(False)

    def drain(self) -> list[str]:
        messages = []
        while True:
            try:
                messages.append(self.sock.recv(4096).decode())
            except BlockingIOError:
                return messages


@pytest.mark.parametrize("abstract", [True, False])
def test_notifier_sends_datagrams(abstract):
    server = NotifySocket(abstract)
    notifier = Notifier(server.address)
    notifier.ready()
    notifier.watchdog()
    notifier.stopping()
    assert server.drain() == ["READY=1", "WATCHDOG=1", "STOPPING=1"]


def test_notifier_without_socket_or_with_dead_socket_is_silent():
    assert Notifier("").send("READY=1") is False
    assert Notifier("@kstock-nobody-" + secrets.token_hex(8)).send("READY=1") is False


def test_heartbeat_and_watchdog_every_thirty_seconds(tmp_path):
    server = NotifySocket()
    harness = Harness(tmp_path, at(MON, "09:00"), notifier=Notifier(server.address))
    harness.start()
    server.drain()
    sent = []
    for second in range(1, 121):
        harness.clock.advance(seconds=1)
        harness.service.step()
        sent += [second for message in server.drain() if message == "WATCHDOG=1"]
    assert sent == [30, 60, 90, 120]
    assert harness.store.heartbeat_at() == harness.clock.now


def test_timed_out_job_fails_but_blocks_same_name_and_writers(tmp_path):
    runner = ManualRunner("prices")
    harness = Harness(tmp_path, at(MON, "14:00"), runner=runner)
    harness.start()
    harness.run_until(at(MON, "14:40"))
    assert harness.states("prices") == [(MON.isoformat(), "running")]
    harness.run_until(at(MON, "14:45"))
    (row,) = harness.rows("prices")
    assert row["state"] == "failed" and "逾時" in row["message"] and row["error_type"] == "bug"
    alerts = {(a["rule"], a["key"]) for a in AlertStore(harness.settings).list(open_only=True)}
    assert ("job_failed", "prices") in alerts
    # 同名請求不得派出；會寫正本的工作也要等
    request = harness.service.runs.add_rerun_request("prices", MON, harness.clock.now)
    harness.run_until(at(MON, "16:35"))
    assert harness.jobs.of("prices") == [] and harness.jobs.of("institutional") == []
    runner.hold.clear()
    runner.finish("prices")  # 卡住的執行緒結束
    harness.service.step()
    assert harness.jobs.of("institutional") == [MON]
    assert harness.jobs.of("prices") == [MON, MON]  # 原本那次 + 排隊的手動重跑
    assert harness.service.runs.get_rerun_request(request)["run_id"] is not None
    assert harness.states("prices")[0] == (MON.isoformat(), "failed")
    assert harness.jobs.of("serving_rebuild")  # 晚完成仍要重建服務層


def test_persistently_stuck_job_stops_watchdog_and_heartbeat(tmp_path):
    server = NotifySocket()
    harness = Harness(
        tmp_path, at(MON, "14:00"), runner=ManualRunner("prices"), notifier=Notifier(server.address)
    )
    harness.start()
    harness.run_until(at(MON, "14:45"))
    server.drain()
    harness.run_until(at(MON, "14:55"), minutes=1)
    assert "WATCHDOG=1" in server.drain()  # 寬限期內照常
    harness.run_until(at(MON, "15:00"), minutes=1)
    server.drain()
    stopped_at = harness.store.heartbeat_at()
    harness.run_until(at(MON, "15:10"), minutes=1)
    assert "WATCHDOG=1" not in server.drain()
    assert harness.store.heartbeat_at() == stopped_at


def test_startup_repairs_a_cache_file_the_last_run_did_not_finish(tmp_path):
    harness = Harness(tmp_path, at(MON, "02:00"))
    write_daily(harness.settings, MON.replace(day=18))
    path = harness.settings.normalized_dir / "daily" / "year=2026" / "data.parquet"
    good = path.read_bytes()
    path.write_bytes(b"PAR1 half")
    harness.start()
    assert path.read_bytes() == good


def test_stuck_non_writer_lets_writers_continue(tmp_path):
    runner = ManualRunner("maintenance")
    harness = Harness(tmp_path, at(MON, "02:55"), runner=runner)
    harness.start()
    harness.run_until(at(MON, "14:35"))
    assert harness.jobs.of("prices") == [MON]
    assert harness.states("maintenance") == [(MON.isoformat(), "failed")]


def test_non_writer_launch_keeps_the_writers_last_response(tmp_path):
    harness = Harness(tmp_path, at(MON, "02:55"), runner=ManualRunner("prices"))
    write_daily(harness.settings, MON.replace(day=18))
    harness.start()  # 上週五的 prices 補跑仍在執行
    marker = object()
    harness.service.official.last = marker
    harness.run_until(at(MON, "03:00"))
    assert harness.jobs.of("maintenance") == [MON]
    assert harness.service.official.last is marker


def test_thread_runner_carries_context():
    marker = contextvars.ContextVar("marker", default="none")
    marker.set("main")
    assert start_thread(lambda: marker.get()).result(timeout=5) == "main"
    with pytest.raises(ValueError):
        start_thread(lambda: (_ for _ in ()).throw(ValueError("x"))).result(timeout=5)


# ---------------------------------------------------------------- run() 與停機


class FakeWaiter:
    """不真的睡：把假時鐘往後推，期間讓測試腳本插入事件。"""

    def __init__(self, clock) -> None:
        self.clock = clock
        self.ticks: list = []
        self.count = 0

    async def __call__(self, timeout: float) -> None:
        self.count += 1
        assert self.count < 10_000, "run() 沒有結束"
        if self.ticks:
            self.ticks.pop(0)()
        self.clock.advance(seconds=timeout)
        await asyncio.sleep(0)


def run_service(harness, *ticks):
    waiter = FakeWaiter(harness.clock)
    harness.service.waiter = waiter
    waiter.ticks = list(ticks)
    asyncio.run(harness.service.run())
    return waiter


def test_stop_waits_for_running_job_then_exits(tmp_path):
    server = NotifySocket()
    runner = ManualRunner("prices")
    harness = Harness(tmp_path, at(MON, "14:30"), runner=runner, notifier=Notifier(server.address))
    seen = []

    def check_no_new_dispatch():
        seen.append((harness.jobs.of("serving_rebuild"), is_locked(harness.settings)))
        runner.finish("prices")

    run_service(harness, harness.service.request_stop, check_no_new_dispatch)
    assert harness.states("prices") == [(MON.isoformat(), "success")]
    assert harness.jobs.of("serving_rebuild") == []  # 停機中不派新工作
    assert seen == [([], True)]
    messages = server.drain()
    assert messages[0] == "READY=1" and messages[-1] == "STOPPING=1"
    assert not is_locked(harness.settings)


def test_stop_gives_up_after_sixty_seconds(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:30"), runner=ManualRunner("prices"))
    stopped = []
    harness_stop = harness.service.request_stop

    def stop():
        stopped.append(harness.clock.now)
        harness_stop()

    run_service(harness, stop)
    elapsed = (harness.clock.now - stopped[0]).total_seconds()
    assert STOP_TIMEOUT_S <= elapsed <= STOP_TIMEOUT_S + 10
    (row,) = harness.rows("prices")
    assert row["state"] == "failed" and "停機" in row["message"]
    # 執行緒仍在跑：鎖留到行程結束
    assert is_locked(harness.settings)


def test_daemon_waits_for_lock_and_can_be_stopped(tmp_path):
    server = NotifySocket()
    harness = Harness(tmp_path, at(MON, "14:30"), notifier=Notifier(server.address))
    other = CollectorLock(harness.settings)
    assert other.acquire()
    released = []

    def release():
        released.append(harness.jobs.calls[:])
        assert AlertStore(harness.settings).open_count() > 0  # 等鎖期間照常判燈號
        other.release()

    run_service(harness, lambda: None, release, harness.service.request_stop)
    assert released == [[]]  # 拿到鎖之前什麼都沒做
    assert harness.jobs.of("prices") == [MON]
    assert server.drain()[0] == "READY=1"

    harness.service = harness.new_service()
    assert other.acquire()
    run_service(harness, harness.service.request_stop)
    other.release()


def test_collector_lock_context_manager(tmp_path):
    settings = make_settings(tmp_path)
    with collector_lock(settings):
        assert is_locked(settings)
        with pytest.raises(LockBusy):
            with collector_lock(settings, wait=False):
                pass
        ticks = iter(range(100))
        with pytest.raises(LockBusy):
            with collector_lock(settings, timeout=3, sleep=lambda s: None, monotonic=lambda: next(ticks)):
                pass
    assert not is_locked(settings)
    held = CollectorLock(settings)
    assert held.acquire()
    waited = []

    def sleep(seconds):
        waited.append(seconds)
        held.release()

    with collector_lock(settings, sleep=sleep):
        assert waited


# 子程序不受測試的禁連網防護：正式的工作表在交易日 14:30 後會真的連官方網站，必須換成假工作
FAKE_DAEMON = """
from kstock.daemon import __main__ as entry
from kstock.daemon.jobspec import load_jobs
from kstock.ingest.job import JobResult
entry.default_registry = lambda s: {name: lambda ctx: JobResult() for name in load_jobs(s.contracts_dir)}
raise SystemExit(entry.main(["--foreground"]))
"""


def test_real_process_starts_and_stops_on_sigterm(tmp_path, pg):
    """端到端：`python -m kstock.daemon` 送 READY、收 SIGTERM 後送 STOPPING 並正常結束。"""
    server = NotifySocket()
    server.sock.settimeout(20)
    pg.ensure()
    env = {
        **os.environ,
        "PYTHONPATH": str(PROJECT_ROOT / "src"),
        "KSTOCK_DATA_DIR": str(tmp_path / "data"),
        "KSTOCK_LOG_DIR": str(tmp_path / "logs"),
        "KSTOCK_ALERT_WEBHOOK": "",
        "NOTIFY_SOCKET": server.address,
    }
    process = subprocess.Popen(
        [sys.executable, "-c", FAKE_DAEMON],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        assert server.sock.recv(4096) == b"READY=1"
        assert server.sock.recv(4096).startswith((b"STATUS=", b"WATCHDOG=1"))  # 主迴圈已在跑
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=20)
    finally:
        process.kill()
    assert process.returncode == 0, output.decode()
    server.sock.setblocking(False)
    assert "STOPPING=1" in server.drain()
    events = [
        json.loads(line)["event"]
        for path in (tmp_path / "logs" / "scheduler").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    assert "daemon_started" in events and "daemon_stopped" in events


def test_losing_the_database_ends_the_process_so_systemd_restarts_it(tmp_path, pg, monkeypatch):
    """迴圈中途斷線：以非零結束並留下日誌；恢復後重新啟動即可接續。"""
    from kstock.daemon import __main__ as cli

    harness = Harness(tmp_path, at(MON, "15:00"))
    harness.start()

    async def lose_database(_seconds: float) -> None:
        pg.cluster.stop()

    service = harness.new_service()
    service.waiter = lose_database
    monkeypatch.setattr(cli, "settings", harness.settings)
    monkeypatch.setattr(cli, "Service", lambda *args, **kwargs: service)
    try:
        harness.clock.advance(minutes=1)
        monkeypatch.setattr(service, "step", _advancing(service.step, harness.clock))
        assert cli.main([]) == 1
    finally:
        pg.cluster.resume()
    lines = [line for path in (harness.settings.log_dir / "scheduler").glob("*.jsonl")
             for line in path.read_text(encoding="utf-8").splitlines()]
    assert "database_unavailable" in [json.loads(line)["event"] for line in lines]
    service.lock.release()  # 真實情況由行程結束時釋放
    harness.restart()
    assert harness.service.runs.heartbeat_at() == harness.clock()


def _advancing(step, clock):
    def run() -> None:
        clock.advance(minutes=1)
        step()

    return run


def test_write_daily_helper_is_used_for_floor(tmp_path):
    harness = Harness(tmp_path, at(TUE, "09:00"))
    write_daily(harness.settings, MON)
    harness.start()
    assert harness.jobs.of("prices") == [MON]
