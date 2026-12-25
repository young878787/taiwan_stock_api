"""E2E 用的真實 API：拋棄式 PostgreSQL、全新資料夾與測試帳號；結束時全部清掉。

只綁本機；行情、版面等其他端點由 `shell_mock.ts` 攔截，這裡沒有行情資料。
API 另開子程序並以環境變數指定資料庫：環境變數優先於 `.env`，不會連到正式資料庫。
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]

from pg_cluster import PASSWORD, PORT, USER, Cluster  # noqa: E402

from kstock.userstate import Accounts  # noqa: E402

DATABASE = "e2e"
ACCOUNTS = {"owner": "admin", "second": "member", "third": "member", "fourth": "member"}
ACCOUNT_PASSWORD = "e2e-password"  # 與 vite.config.ts 的 PASSWORD 相同


def main(argv: list[str]) -> int:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    cluster = Cluster()
    with tempfile.TemporaryDirectory(prefix="kstock-e2e-") as data_dir:
        env = os.environ | {
            "PYTHONPATH": str(REPO / "src"),
            "KSTOCK_DATA_DIR": data_dir,
            "KSTOCK_LIVE_SOURCE": "off",
            "KSTOCK_DB_HOST": str(cluster.socket_dir),
            "KSTOCK_DB_PORT": str(PORT),
            "KSTOCK_DB_NAME": DATABASE,
            "KSTOCK_DB_USER": USER,
            "KSTOCK_DB_PASSWORD": PASSWORD,
        }
        server = None
        try:
            cluster.create(DATABASE)
            accounts = Accounts(cluster.settings(DATABASE))
            for username, role in ACCOUNTS.items():
                accounts.create(username, ACCOUNT_PASSWORD, role)
            server = subprocess.Popen([sys.executable, "-m", "kstock.server", *argv], cwd=REPO, env=env)
            return server.wait()
        finally:
            if server is not None and server.poll() is None:
                server.terminate()
                server.wait(10)
            cluster.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
