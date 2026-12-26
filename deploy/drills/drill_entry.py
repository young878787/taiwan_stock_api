"""演練行程的入口：`drill_entry.py collector｜api｜backtest｜ops <參數…>`。

跑的是正式的 daemon／API／ops 主程式，只替換四件事：時鐘（固定偏移）、官方端點（錄製樣本）、
部分工作（見 `drill_registry`）、品質閘門的列數下限（樣本是裁切過的）。非本機連線一律拒絕。

環境變數（由 drill_harness 寫進 unit 的 EnvironmentFile）：
  KSTOCK_DRILL_WORKDIR   演練工作目錄；資料目錄必須在它之下（保護真實資料）
  KSTOCK_DRILL_OFFSET_S  虛擬時間 − 實際時間（秒）
  KSTOCK_DRILL_JOBS      real｜fake｜production
  KSTOCK_DRILL_FLAGS     旗標檔資料夾（slow-<工作>、block-loop、rename-close、hog-memory）
  KSTOCK_DRILL_PORT      API 埠號
  KSTOCK_DRILL_LANDLOCK  以 `:` 分隔的可寫路徑；空＝不限制
"""

from __future__ import annotations

import os
import socket
import sys
import time
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

from drill_sandbox import restrict_writes



def _apply_sandbox(writable: str) -> None:
    """限制寫入後自我檢查：repo 裡寫得進去代表沒生效，直接結束。"""
    restrict_writes(writable.split(":"))
    probe = Path(__file__).with_name(".sandbox-probe")
    try:
        probe.touch()
    except PermissionError:
        print(f"沙箱生效：{probe.parent} 不可寫；可寫：{writable}", file=sys.stderr, flush=True)
        return
    probe.unlink()
    raise SystemExit("沙箱沒有生效")


# 要在匯入 polars 等會開執行緒的套件之前
if _writable := os.environ.get("KSTOCK_DRILL_LANDLOCK", ""):
    _apply_sandbox(_writable)

_TAIPEI = timezone(timedelta(hours=8))
_LOCAL = ("127.0.0.1", "::1", "localhost")
_real_connect = socket.socket.connect
_real_getaddrinfo = socket.getaddrinfo


def _guard_network() -> None:
    """演練不得連外網：除 unix socket 與本機位址外一律拒絕。"""

    def connect(sock, address):
        if sock.family != socket.AF_UNIX and address[0] not in _LOCAL:
            raise OSError(f"演練禁止對外連線：{address[0]}")
        return _real_connect(sock, address)

    def getaddrinfo(host, *args, **kwargs):
        if host not in (None, *_LOCAL):
            raise OSError(f"演練禁止對外解析：{host}")
        return _real_getaddrinfo(host, *args, **kwargs)

    socket.socket.connect = connect
    socket.getaddrinfo = getaddrinfo


def clock() -> datetime:
    return datetime.fromtimestamp(time.time() + float(os.environ["KSTOCK_DRILL_OFFSET_S"]), _TAIPEI)


def _flags() -> Path:
    return Path(os.environ["KSTOCK_DRILL_FLAGS"])


def _slowable(name, function):
    """`flags/slow-<工作>` 內容是秒數：該工作開始前先睡這麼久（模擬跑到一半）。"""

    def job(ctx):
        flag = _flags() / f"slow-{name}"
        if flag.exists():
            time.sleep(float(flag.read_text() or 0))
        return function(ctx)

    return job


def drill_registry(settings):
    """`real`：價量、籌碼、服務層、維護跑正式實作；需要其他端點的工作是假的。"""
    from kstock.daemon.jobspec import load_jobs
    from kstock.daemon.registry import default_registry
    from kstock.ingest.chips import institutional, margin
    from kstock.ingest.daily_prices import prices, prices_final
    from kstock.ingest.job import JobResult
    from kstock.ingest.trading_calendar import require_trading_day

    def fake(ctx):
        return JobResult(detail={"drill": "fake"})

    mode = os.environ.get("KSTOCK_DRILL_JOBS")
    if mode == "production":  # 只供 ops rerun 查看正式工作表的行為
        return default_registry(settings)
    if mode != "real":
        return {name: _slowable(name, fake) for name in load_jobs(settings.contracts_dir)}
    floors = {(table, market): 1 for table in ("daily", "institutional", "margin") for market in ("TSE", "OTC")}

    def daily(ctx):
        require_trading_day(ctx)
        return prices(ctx, floors=floors)

    registry = default_registry(settings) | {
        "prices": daily,
        "prices_final": partial(prices_final, floors=floors),
        "institutional": partial(institutional, floors=floors),
        "margin": partial(margin, floors=floors),
        "corporate": fake,
        "issued_shares": fake,
        "monthly_revenue": fake,
        "cross_check": fake,
        "weekly_refresh": fake,
    }
    return {name: _slowable(name, function) for name, function in registry.items()}


def _collector() -> int:
    import httpx

    from drill_official import transport
    from kstock.adapters.official import OfficialClient
    from kstock.daemon import __main__ as entry
    from kstock.daemon.service import Service
    from kstock.obs import setup_logging

    class DrillService(Service):
        def step(self) -> None:
            flag = _flags() / "block-loop"
            if flag.exists():
                flag.unlink()
                time.sleep(3600)  # 主迴圈卡住：心跳停止，等 systemd 的 watchdog
            super().step()

    client = httpx.Client(transport=transport(_flags()), timeout=5)
    entry.setup_logging = partial(setup_logging, clock=clock)
    entry.default_registry = drill_registry
    entry.Service = partial(DrillService, clock=clock, official=OfficialClient(client, min_interval_s=0))
    return entry.main(["--foreground"])


def _api() -> None:
    from kstock.obs import now_taipei, setup_logging
    from kstock.server import __main__ as entry
    from kstock.server import app, sources

    sources.now_taipei = lambda: now_taipei(clock)
    app.setup_logging = partial(setup_logging, clock=clock)
    entry.main(["--host", "127.0.0.1", "--port", os.environ["KSTOCK_DRILL_PORT"]])


def _backtest(rest: list[str]) -> int:
    from kstock.backtest.worker import __main__ as entry
    from kstock.backtest.worker.engine import Engine

    execute = Engine.execute

    def hungry(self, *args):
        flag = _flags() / "hog-memory"
        if flag.exists():
            flag.unlink()
            held = []
            while True:  # 用到超過 MemoryMax 為止
                held.append(b"x" * 2**24)
        return execute(self, *args)

    Engine.execute = hungry
    return entry.main(rest)


def main(argv: list[str]) -> int:
    _guard_network()
    from kstock.config.settings import settings

    if not settings.data_dir.resolve().is_relative_to(Path(os.environ["KSTOCK_DRILL_WORKDIR"]).resolve()):
        raise SystemExit(f"資料目錄不在演練工作目錄裡：{settings.data_dir}")
    role, rest = argv[0], argv[1:]
    if role == "collector":
        return _collector()
    if role == "api":
        _api()
        return 0
    if role == "backtest":
        return _backtest(rest)
    if role == "ops":
        from kstock.ops.cli import main as ops

        return ops(rest, clock=clock, registry=drill_registry(settings))
    raise SystemExit(f"未知的角色：{role}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
