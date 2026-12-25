"""演練共用：把 `deploy/*.service` 範本轉成暫時性使用者 unit、啟停、查詢、計時、清理。

unit 放在 `$XDG_RUNTIME_DIR/systemd/user/`（重開機即消失），名稱一律 `kstock-drill-` 開頭。
範本原樣使用，只改演練必須不同的行（見 `render`）。資料庫是每次演練各起一個的拋棄式叢集，不碰正式的 5432。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from pg_cluster import Cluster  # noqa: E402

DEPLOY = ROOT / "deploy"
ENTRY = DEPLOY / "drills" / "drill_entry.py"
PYTHON = ROOT / ".venv" / "bin" / "python"
UNIT_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "systemd" / "user"
COLLECTOR, API = "kstock-drill-collector.service", "kstock-drill-api.service"
BACKTEST = "kstock-drill-backtest.service"
_ROLES = {COLLECTOR: "collector", API: "api", BACKTEST: "backtest"}
SPEC = {
    "schema_version": 2,
    "universe": {"block": "symbols", "params": {"symbols": ["2330"]}},
    "period": {"start": "2026-12-18", "end": "2026-12-22"},
    "entry": {"block": "ema_cross", "params": {"fast": 2, "slow": 3}},
    "exits": [{"block": "signal_off", "params": {}}],
}
PORT = 18010
# 停止後 unit 會被回收、`systemctl show` 只剩預設值，改由 ExecStopPost 把結束狀態印進 journal
_REPORT_EXIT = 'ExecStopPost=/bin/sh -c \'echo "drill-exit result=$SERVICE_RESULT code=$EXIT_CODE status=$EXIT_STATUS"\''
USERNAME, PASSWORD = "drill", "drill-only-password"


def stamp(moment: float | None = None) -> str:
    return datetime.fromtimestamp(moment or time.time()).astimezone().isoformat(timespec="milliseconds")


def run(*command: str, check: bool = True, timeout: float = 120, **kwargs) -> subprocess.CompletedProcess:
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, **kwargs)
    if check and done.returncode != 0:
        raise RuntimeError(f"{' '.join(command)} 失敗（{done.returncode}）：{done.stderr or done.stdout}")
    return done


def systemctl(*args: str, check: bool = True) -> str:
    return run("systemctl", "--user", *args, check=check).stdout


def show(unit: str, *names: str) -> dict[str, str]:
    text = systemctl("show", unit, *(f"--property={n}" for n in names))
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def journal(unit: str, since: float) -> str:
    return run("journalctl", "--user", "-u", unit, f"--since=@{since:.3f}", "--no-pager", "-o", "short-precise").stdout


def wait_until(predicate: Callable[[], object], timeout: float, interval: float = 0.5, what: str = ""):
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() > deadline:
            raise TimeoutError(f"等了 {timeout:.0f} 秒仍未發生：{what}")
        time.sleep(interval)


class WebhookSink:
    """本機的告警接收端：記下每則通知與收到時間。"""

    def __init__(self) -> None:
        received = self.received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                received.append((time.time(), json.loads(body)["text"]))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class Drill:
    """一次演練的資料目錄、旗標、紀錄檔與暫時 unit。"""

    def __init__(self, workdir: Path, name: str) -> None:
        self.dir = (workdir / name).resolve()
        if self.dir.exists():
            shutil.rmtree(self.dir)
        self.data = self.dir / "data"
        self.flags = self.dir / "flags"
        for folder in (self.data, self.flags, UNIT_DIR):
            folder.mkdir(parents=True, exist_ok=True)
        self.name = name
        self.started = time.time()
        self.cluster = Cluster()
        self.cluster.create("drill")
        self.db = self.cluster.settings("drill")
        self.client = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=30)
        self.sink = WebhookSink()
        self.offset = 0.0
        self.log_file = workdir / "drills.log"
        self.create_user()

    def log(self, message: str) -> None:
        line = f"{stamp()} [{self.name}] {message}"
        print(line, flush=True)
        with self.log_file.open("a", encoding="utf-8") as out:
            out.write(line + "\n")

    # ---------------------------------------------------------------- unit

    def environment(self, virtual_now: str | None, jobs: str, landlock: bool) -> dict[str, str]:
        """`virtual_now`（台北時間 ISO）省略時沿用目前的時鐘偏移。"""
        if virtual_now:
            self.offset = datetime.fromisoformat(f"{virtual_now}+08:00").timestamp() - time.time()
        writable = f"{self.data}:/tmp:/dev/null:/dev/shm" if landlock else ""
        return {
            "KSTOCK_DATA_DIR": str(self.data),
            "KSTOCK_DB_HOST": self.db.db_host,
            "KSTOCK_DB_PORT": str(self.db.db_port),
            "KSTOCK_DB_NAME": self.db.db_name,
            "KSTOCK_DB_USER": self.db.db_user,
            "KSTOCK_DB_PASSWORD": self.db.db_password,
            "KSTOCK_LIVE_SOURCE": "off",
            "KSTOCK_ALERT_WEBHOOK": self.sink.url,
            "FINMIND_TOKEN": "",
            "KSTOCK_DRILL_WORKDIR": str(self.dir),
            "KSTOCK_DRILL_OFFSET_S": f"{self.offset:.3f}",
            "KSTOCK_DRILL_JOBS": jobs,
            "KSTOCK_DRILL_FLAGS": str(self.flags),
            "KSTOCK_DRILL_PORT": str(PORT),
            "KSTOCK_DRILL_LANDLOCK": writable,
        }

    def render(self, unit: str, env: dict[str, str], overrides: tuple[str, ...] = ()) -> str:
        role = _ROLES[unit]
        template = (DEPLOY / f"kstock-{role}.service").read_text(encoding="utf-8")
        env_file = self.dir / f"{role}.env"
        env_file.write_text("".join(f"{k}={v}\n" for k, v in env.items()), encoding="utf-8")
        env_file.chmod(0o600)
        lines = []
        for line in template.replace("@KSTOCK_ROOT@", str(ROOT)).replace("@KSTOCK_DATA_DIR@", str(self.data)).splitlines():
            if line.startswith("EnvironmentFile="):
                line = f"EnvironmentFile={env_file}"
            elif line.startswith("ExecStart="):
                line = f"ExecStart={PYTHON} {ENTRY} {role}"
            elif line.startswith("ExecStopPost="):
                line = f"ExecStopPost={PYTHON} {ENTRY} {role} --recover"
            elif line.startswith("SystemCallFilter=") and env["KSTOCK_DRILL_LANDLOCK"]:
                line += "\nSystemCallFilter=@sandbox"  # 演練的 Landlock 呼叫需要
            elif line == "[Install]":
                lines += (_REPORT_EXIT, *overrides)  # 放在 [Service] 最後：後寫的設定才算數
            lines.append(line)
        return "\n".join(lines) + "\n"

    def start(
        self,
        unit: str = COLLECTOR,
        *,
        virtual_now: str | None = None,
        jobs: str = "fake",
        landlock: bool = False,
        overrides: tuple[str, ...] = (),
    ) -> None:
        env = self.environment(virtual_now, jobs, landlock)
        (UNIT_DIR / unit).write_text(self.render(unit, env, overrides), encoding="utf-8")
        systemctl("daemon-reload")
        systemctl("start", unit)
        state = show(unit, "ActiveState", "MainPID")
        self.log(f"啟動 {unit}（{state}，虛擬時間 {virtual_now or '沿用'}）")

    def stop(self, unit: str = COLLECTOR) -> None:
        began = time.time()
        systemctl("stop", unit)
        took = time.time() - began
        report = wait_until(
            lambda: [line for line in journal(unit, began).splitlines() if "drill-exit" in line], 10, what="結束狀態"
        )
        self.log(f"停止 {unit}（SIGTERM）：{took:.1f} 秒，{report[-1].split(': ', 1)[1]}")

    # ---------------------------------------------------------------- 查詢

    def ops(self, *args: str, jobs: str = "real") -> str:
        """以目前的虛擬時鐘執行 `kstock.ops`（等同 `python -m kstock.ops …`）。"""
        env = {**os.environ, **self.environment(None, jobs, False), "PYTHONPATH": str(ROOT / "src")}
        done = run(str(PYTHON), str(ENTRY), "ops", *args, env=env, check=False, timeout=300)
        return done.stdout + done.stderr

    def runs(self) -> list[dict]:
        return json.loads(self.ops("jobs", "--since", "60d", "--limit", "500", "--json"))["runs"]

    def idle(self) -> bool:
        """有執行紀錄且沒有等待或執行中的工作。"""
        runs = self.runs()
        return bool(runs) and all(r["state"] not in ("scheduled", "running", "retry_wait") for r in runs)

    def backtest(self, spec: dict = SPEC, timeout: float = 90) -> dict:
        """送出一件回測並等到結束。"""
        job = self.client.post("/api/v2/backtests", json=spec).raise_for_status().json()
        url = f"/api/v2/backtests/{job['job_id']}"

        def finished() -> dict | None:
            state = self.client.get(url).raise_for_status().json()
            return state if state["state"] in ("done", "failed", "cancelled") else None

        return wait_until(finished, timeout, 0.5, "回測完成")

    def create_user(self) -> None:
        from kstock.db import close_all
        from kstock.userstate import Accounts

        Accounts(self.db).create(USERNAME, PASSWORD, "admin")
        close_all()

    def status(self) -> dict | None:
        """燈號；API 還沒起來或資料庫連不上（503）時是 None。第一次用到時登入。"""
        try:
            if not self.client.cookies:
                login = self.client.post("/api/v2/auth/login", json={"username": USERNAME, "password": PASSWORD})
                if login.status_code == 503:
                    return None
                login.raise_for_status()
            response = self.client.get("/api/v2/system/status")
        except httpx.TransportError:
            return None
        if response.status_code == 503:
            return None
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self.sink.close()
        self.client.close()
        self.cluster.close()

    def events(self, event: str) -> list[dict]:
        found = []
        for path in sorted((self.data / "logs" / "scheduler").glob("*.jsonl")):
            found += [e for e in map(json.loads, path.read_text(encoding="utf-8").splitlines()) if e["event"] == event]
        return found

    def seed(self, *, landlock: bool = False) -> None:
        """讓 collector 在虛擬的 12/18（五）深夜跑完當天全部工作後停止：之後的演練由此接手。"""
        self.start(virtual_now="2026-12-18T23:50:00", jobs="real", landlock=landlock)
        wait_until(self.idle, 180, 2, "初始資料的工作跑完")
        states = sorted({(r["job"], r["state"]) for r in self.runs()})
        self.log(f"初始資料完成：{states}")
        self.stop()


def cleanup() -> str:
    """停掉並移除所有演練 unit；回傳清理後的清單。"""
    for unit in _ROLES:
        systemctl("stop", unit, check=False)
        (UNIT_DIR / unit).unlink(missing_ok=True)
    systemctl("daemon-reload")
    systemctl("reset-failed", "kstock-drill-*", check=False)
    return systemctl("list-units", "kstock-drill-*", "--all", "--no-pager")


if __name__ == "__main__":
    print(cleanup())
    sys.exit(0)
