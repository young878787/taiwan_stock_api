"""沙箱稽核：以 strace 記下 collector 與 API 實際寫了哪些路徑、開了哪些裝置。

    .venv/bin/python deploy/drills/audit_sandbox.py --workdir <空資料夾>

使用者 systemd 套不上掛載類的沙箱選項，這裡直接驗證它們的前提：
  ProtectSystem／ProtectHome／ReadWritePaths  寫入只落在資料目錄（與 PrivateTmp 的 /tmp）
  ReadOnlyPaths（API）                        API 不寫 normalized/ 與 serve/
  PrivateDevices                              只用到標準裝置
  ProtectKernelTunables／ControlGroups        不寫 /proc/sys、/sys
不經 systemd、不需要 sudo、不連外網；約 2 分鐘。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

import drill_harness as harness
import httpx
from drill_harness import ENTRY, PORT, PYTHON, ROOT, Drill, wait_until

_CALLS = "openat,openat2,creat,mkdir,mkdirat,rename,renameat,renameat2,unlink,unlinkat,rmdir,link,linkat,symlink,symlinkat,truncate"
_WRITE_FLAGS = re.compile(r"O_(WRONLY|RDWR|CREAT|TRUNC|APPEND)")
_QUOTED = re.compile(r'(?:(?:AT_FDCWD|\d+)<([^>]*)>, )?"((?:[^"\\]|\\.)*)"')
_EXAMPLES = ROOT / "contracts" / "examples"


class Traced:
    """在 strace 底下跑一個演練角色。"""

    def __init__(self, drill: Drill, role: str, name: str, virtual_now: str | None) -> None:
        env = {**os.environ, **drill.environment(virtual_now, "real", False), "TZ": "Asia/Taipei"}
        self.trace = drill.dir / f"{name}.strace"
        command = ["strace", "-f", "-qq", "-z", "-y", "-s", "300", "-e", f"trace={_CALLS}", "-e", "signal=none"]
        self.process = subprocess.Popen(  # 由 stop() 結束並以 timeout 等待
            [*command, "-o", str(self.trace), str(PYTHON), str(ENTRY), role],
            env=env, stdout=subprocess.DEVNULL, stderr=(drill.dir / f"{name}.err").open("w"), start_new_session=True,
        )

    def stop(self) -> int:
        # 訊號送給整個行程群組：被追蹤的行程收到 SIGTERM 正常收尾
        os.killpg(self.process.pid, signal.SIGTERM)
        return self.process.wait(timeout=60)


def writes_and_devices(trace: Path) -> tuple[set[str], set[str]]:
    writes, devices = set(), set()
    for line in trace.read_text(encoding="utf-8", errors="replace").splitlines():
        call = line.split(None, 1)[-1]
        name = call.split("(", 1)[0]
        arguments = call.rsplit(" = ", 1)[0]
        paths = [
            path if path.startswith("/") else os.path.normpath(os.path.join(base or str(ROOT), path))
            for base, path in _QUOTED.findall(arguments)
        ]
        devices.update(p for p in paths if p.startswith("/dev/"))
        if name.startswith("open") and not _WRITE_FLAGS.search(arguments.rsplit('"', 1)[-1]):
            continue
        writes.update(paths)
    return writes, devices


def report(drill: Drill, label: str, traces: list[Path], allowed_dirs: dict[str, Path]) -> list[str]:
    writes, devices = set(), set()
    for trace in traces:
        found = writes_and_devices(trace)
        writes |= found[0]
        devices |= found[1]
    buckets: dict[str, list[str]] = {name: [] for name in (*allowed_dirs, "/dev", "__pycache__", "違規")}
    for path in sorted(writes):
        if "__pycache__" in path:
            buckets["__pycache__"].append(path)  # 唯讀時 Python 直接略過
            continue
        owner = next((n for n, root in allowed_dirs.items() if Path(path).is_relative_to(root)), None)
        buckets[owner or ("/dev" if path.startswith("/dev/") else "違規")].append(path)
    drill.log(f"{label}：寫入路徑數 " + "、".join(f"{k}={len(v)}" for k, v in buckets.items()))
    drill.log(f"{label}：開過的裝置 {sorted(devices)}")
    if buckets["違規"]:
        drill.log(f"{label}：資料目錄與 /tmp 之外的寫入：{buckets['違規'][:30]}")
    return buckets["違規"]


def collector(drill: Drill) -> list[Path]:
    """12/18 全部工作 → 停 → 12/23 凌晨重啟（含 maintenance 與停機補跑、服務層重建）。"""
    traces = []
    for name, virtual_now, done in (
        ("seed", "2026-12-18T23:50:00", lambda: drill.idle()),
        ("catchup", "2026-12-23T02:59:55", lambda: any(
            r["job"] == "maintenance" and r["state"] == "success" for r in drill.runs()) and drill.idle()),
    ):
        process = Traced(drill, "collector", name, virtual_now)
        wait_until(done, 300, 2, f"collector {name}")
        time.sleep(2)
        code = process.stop()
        traces.append(process.trace)
        drill.log(f"collector {name}：完成並停止（結束碼 {code}）；工作 {sorted({r['job'] for r in drill.runs()})}")
    return traces


def _example(folder: str) -> dict:
    return json.loads(next((_EXAMPLES / folder).glob("valid*.json")).read_text(encoding="utf-8"))


def api(drill: Drill) -> list[Path]:
    process = Traced(drill, "api", "api", None)
    client = httpx.Client(
        base_url=f"http://127.0.0.1:{PORT}", headers={"Authorization": f"Bearer {drill.token}"}, timeout=60
    )
    wait_until(lambda: drill.status(), 60, 0.5, "API 啟動")
    for folder, path, key in (("api/watchlist", "user/watchlists", "id"), ("api/layout", "user/layouts", "id")):
        body = _example(folder)
        _call(drill, client, "PUT", f"/api/v2/{path}/{body[key]}", json=body)
        _call(drill, client, "GET", f"/api/v2/{path}/{body[key]}")
    drawing = _example("drawing")
    _call(drill, client, "PUT", f"/api/v2/user/drawings/{drawing['symbol']}", json=drawing)
    _call(drill, client, "POST", "/api/v2/indicators/compute", json=_example("api/indicator_compute_request"))
    for path in (
        "symbols", "symbols/2330/meta", "bars/2330", "bars/2330?adjust=forward", "bars/2330?format=kbr",
        "chips/2330?kind=institutional", "indicators", "research/reports", "user/watchlists", "user/layouts",
        "user/drawings/2330", "system/status", "system/jobs", "system/alerts", "system/logs?limit=50",
    ):
        _call(drill, client, "GET", f"/api/v2/{path}")
    _call(drill, client, "GET", "/metrics")
    _backtest(drill, client)
    client.close()
    code = process.stop()
    drill.log(f"API 收 SIGTERM：strace 回報結束碼 {code}")
    return [process.trace]


def _backtest(drill: Drill, client: httpx.Client) -> None:
    """回測在 spawn 子行程執行（multiprocessing 會用到 /dev/shm），一併稽核。"""
    spec = {"schema_version": 1, "template": "ema_cross", "params": {"fast": 2, "slow": 3}, "symbol": "2330",
            "start": "2026-12-18", "end": "2026-12-22"}
    job = client.post("/api/v2/backtests", json=spec).raise_for_status().json()

    def finished() -> dict | None:
        state = client.get(f"/api/v2/backtests/{job['job_id']}").json()
        return state if state["state"] in ("done", "failed") else None

    drill.log(f"  回測子行程：state={wait_until(finished, 60, 0.5, '回測完成')['state']}")


def _call(drill: Drill, client: httpx.Client, method: str, url: str, **kwargs) -> None:
    response = client.request(method, url, **kwargs)
    drill.log(f"  {method} {url} → {response.status_code}" + (f" {response.text[:200]}" if response.is_error else ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="沙箱寫入稽核")
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args()
    workdir = args.workdir.resolve()
    if workdir.is_relative_to(harness.ROOT):
        parser.error("--workdir 不得放在 repo 裡")
    workdir.mkdir(parents=True, exist_ok=True)
    drill = Drill(workdir, "audit")
    tmp = Path("/tmp")
    try:
        bad = report(drill, "collector", collector(drill), {"資料目錄": drill.data, "/tmp": tmp})
        traces = api(drill)
        bad += report(drill, "API", traces, {"資料目錄": drill.data, "/tmp": tmp})
        written = writes_and_devices(traces[0])[0]
        read_only = [p for p in written for d in ("normalized", "serve") if Path(p).is_relative_to(drill.data / d)]
        drill.log(f"API 寫 normalized/、serve/ 的路徑：{read_only}")
        outside = sorted({str(Path(p).relative_to(drill.data).parts[0]) for p in written if Path(p).is_relative_to(drill.data)})
        drill.log(f"API 在資料目錄下寫過的第一層：{outside}")
    finally:
        drill.sink.close()
    drill.log(f"===== 稽核{'通過' if not bad and not read_only else '失敗'}")
    return 1 if bad or read_only else 0


if __name__ == "__main__":
    raise SystemExit(main())
