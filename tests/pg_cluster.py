"""測試用的拋棄式 PostgreSQL：每次測試執行一個臨時叢集，只走 Unix socket、不監聽任何網路埠。

第一個用到資料庫的測試才會啟動它；每個測試各有一個資料庫，由已套用結構的樣板複製（約 8 毫秒）。
"""

from __future__ import annotations

import atexit
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import psycopg
from psycopg import sql

from kstock import db
from kstock.config.settings import Settings

USER, PASSWORD, PORT = "kstock", "test-only", 5432
_TEMPLATE = "kstock_template"
_OPTIONS = {
    "listen_addresses": "",
    "fsync": "off",
    "synchronous_commit": "off",
    "full_page_writes": "off",
    "shared_buffers": "64MB",
    "max_connections": "100",
}


def bin_dir() -> Path:
    found = shutil.which("initdb")
    candidates = [Path(found).parent] if found else []
    candidates += sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True)
    for directory in candidates:
        if (directory / "initdb").exists():
            return directory
    raise RuntimeError("找不到 PostgreSQL 執行檔（initdb）：測試需要本機安裝 PostgreSQL 16")


class Cluster:
    """`socket_dir` 建構時就決定；資料夾與程序到第一次 `create()` 才建立。"""

    def __init__(self) -> None:
        self.root = Path(tempfile.gettempdir()) / f"kspg-{uuid.uuid4().hex[:12]}"  # socket 路徑有 107 字元上限
        self.socket_dir = self.root / "s"
        self._process: subprocess.Popen | None = None

    def admin(self) -> psycopg.Connection:
        return psycopg.connect(
            host=str(self.socket_dir), port=PORT, user=USER, password=PASSWORD, dbname="postgres", autocommit=True
        )

    def start(self) -> None:
        if self._process is not None:
            return
        self.socket_dir.mkdir(parents=True, mode=0o700)
        atexit.register(self.close)
        data = self.root / "data"
        if not data.exists():
            subprocess.run(
                [bin_dir() / "initdb", "-D", data, "-U", USER, "-A", "trust", "-E", "UTF8", "--locale=C.UTF-8", "-N"],
                check=True, capture_output=True, timeout=60,
            )
        self._launch()
        with self.admin() as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(_TEMPLATE)))
        database = db.Database(self.settings(_TEMPLATE), max_size=1)
        try:
            db.migrate(database)
        finally:
            database.close()

    def _launch(self) -> None:
        options = [f"-c{k}={v}" for k, v in {**_OPTIONS, "unix_socket_directories": self.socket_dir}.items()]
        command = [str(bin_dir() / "postgres"), "-D", str(self.root / "data"), "-p", str(PORT), *options]
        if setpriv := shutil.which("setpriv"):  # 測試程序被強制終止時，叢集也跟著結束
            command = [setpriv, "--pdeathsig", "QUIT", *command]
        with (self.root / "log").open("ab") as log:
            self._process = subprocess.Popen(command, stdout=log, stderr=log)
        ready = [bin_dir() / "pg_isready", "-h", self.socket_dir, "-p", str(PORT), "-t", "1", "-q"]
        for _ in range(400):
            if subprocess.run(ready, timeout=5).returncode == 0:
                return
            if self._process.poll() is not None:
                break
            threading_wait(0.025)
        raise RuntimeError(f"測試用 PostgreSQL 起不來：{(self.root / 'log').read_text()[-2000:]}")

    def stop(self) -> None:
        """模擬資料庫停掉；資料保留，`resume()` 可再啟動。"""
        process, self._process = self._process, None
        if process is not None:
            process.send_signal(2)  # SIGINT＝fast shutdown：中斷所有連線
            process.wait(30)

    def resume(self) -> None:
        self._launch()

    def close(self) -> None:
        if self._process is not None:
            self._process.kill()
            self._process.wait(10)
            self._process = None
        shutil.rmtree(self.root, ignore_errors=True)

    def settings(self, name: str) -> Settings:
        settings = Settings()
        for key, value in {"host": str(self.socket_dir), "port": PORT, "name": name, "user": USER, "password": PASSWORD}.items():
            object.__setattr__(settings, f"db_{key}", value)  # 環境變數優先於建構參數，這裡直接指定
        return settings

    def create(self, name: str) -> None:
        self.start()
        with self.admin() as conn:
            conn.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(sql.Identifier(name), sql.Identifier(_TEMPLATE))
            )

    def drop(self, name: str) -> None:
        with self.admin() as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def threading_wait(seconds: float) -> None:
    """測試會把 `time.sleep` 換成假的，這裡用不受影響的等法。"""
    import threading

    threading.Event().wait(seconds)
