from __future__ import annotations

import socket
import threading
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

import polars as pl
import pytest
from pg_cluster import PASSWORD, PORT, USER, Cluster

from kstock import db
from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings
from kstock.storage.duckdb import DuckStore
from kstock.storage.market import MarketStore
from kstock.storage.market_sql import upsert_rows, write_state
from kstock.storage.merge import align
from kstock.storage.version import file_sha256
from kstock.userstate import Accounts, User, passwords


def make_daily_bars(
    symbol: str = "2330",
    dates: list[str] | None = None,
    prices: list[float] | None = None,
    market: str = "TSE",
) -> pl.DataFrame:
    dates = dates or ["2024-01-02", "2024-01-03", "2024-01-04"]
    prices = prices or [590.0, 598.0, 601.0]
    return pl.DataFrame(
        {
            "symbol": [symbol] * len(dates),
            "market": [market] * len(dates),
            "date": [date(int(d[:4]), int(d[5:7]), int(d[8:10])) for d in dates],
            "open": prices,
            "high": [p + 2 for p in prices],
            "low": [p - 2 for p in prices],
            "close": prices,
            "volume_shares": [1_000_000] * len(dates),
            "turnover_twd": [1.2e9] * len(dates),
            "trade_count": [10_000] * len(dates),
            "source": ["test"] * len(dates),
        }
    )


USER_PASSWORD = "test-password-1"


def race_behind_row_lock(settings: Settings, lock_sql: str, params: tuple, *targets: Callable) -> list:
    """讓 `targets` 必定同時搶同一列，回傳各自的結果（例外也當結果）。

    先占住 `lock_sql` 選到的列，等所有人都排在鎖後面才放行；不靠執行緒剛好撞在一起，拿掉程式裡的鎖就會失敗。
    """
    results: list = []

    def run(target: Callable) -> None:
        try:
            results.append(target())
        except Exception as exc:  # noqa: BLE001 （帶回主執行緒斷言）
            results.append(exc)

    waiting = "SELECT count(*) AS n FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
    threads = [threading.Thread(target=run, args=(target,)) for target in targets]
    database = db.open_database(settings)
    with database.transaction() as holder:
        assert holder.execute(lock_sql, params).fetchone() is not None, "沒有列可鎖"
        for thread in threads:
            thread.start()
        deadline = time.monotonic() + 4  # 等鎖上限是 5 秒
        while True:
            with database.connection() as conn:
                queued = conn.execute(waiting).fetchone()["n"]
            if queued == len(targets):
                break
            assert time.monotonic() < deadline, f"只有 {queued} 個在等鎖：{results}"
            time.sleep(0.01)
    for thread in threads:
        thread.join(timeout=30)
    return results


def ensure_user(settings: Settings, username: str = "owner", role: str = "admin") -> User:
    """測試用帳號：沒有就建立。"""
    accounts = Accounts(settings)
    for account in accounts.list():
        if account.user.username == username:
            return account.user
    return accounts.create(username, USER_PASSWORD, role)


@pytest.fixture(autouse=True)
def _cheap_passwords(monkeypatch) -> None:
    """密碼雜湊刻意很慢；測試改用最低成本，格式與流程不變。"""
    monkeypatch.setattr(passwords, "COST", passwords.Cost(4, 8, 1))


@pytest.fixture(autouse=True)
def _no_live_env(monkeypatch) -> None:
    """本機 `.env` 啟用盤中行情時，測試仍用預設值（預設關閉，不起輪詢）。"""
    for name in ("SOURCE", "INTERVAL_S", "MAX_INTERVAL_S", "DAILY_REQUESTS", "MAX_SYMBOLS"):
        monkeypatch.delenv(f"KSTOCK_LIVE_{name}", raising=False)
    monkeypatch.delenv("FUGLE_API_KEY", raising=False)


_cluster = Cluster()


class PgDatabase:
    """一個測試專用的資料庫；第一次開連線池時才真的建立。"""

    def __init__(self) -> None:
        self.cluster = _cluster
        self.name = f"t_{uuid.uuid4().hex}"
        self.created = False

    def ensure(self) -> PgDatabase:
        """子程序要用時先呼叫：它們不經過本程序的攔截，不會自動建立。"""
        if not self.created:
            self.created = True
            self.cluster.create(self.name)
        return self


@pytest.fixture(autouse=True)
def pg(monkeypatch) -> Iterable[PgDatabase]:
    """每個測試一個拋棄式資料庫。`.env` 的資料庫設定一律蓋掉，連往別處的直接失敗。"""
    database = PgDatabase()
    values = {"HOST": str(_cluster.socket_dir), "PORT": str(PORT), "NAME": database.name, "USER": USER, "PASSWORD": PASSWORD}
    for key, value in values.items():
        monkeypatch.setenv(f"KSTOCK_DB_{key}", value)
    monkeypatch.delenv("KSTOCK_BACKUP_DIR", raising=False)  # 測試的備份不得寫進正式的備份資料夾
    # 全域單例在 import 時就讀了 .env，要另外換掉
    saved = {name: getattr(default_settings, name) for name in ("db_host", "db_port", "db_name", "db_user", "db_password")}
    for name, value in vars(Settings()).items():
        if name in saved:
            object.__setattr__(default_settings, name, value)
    original = db.Database.__init__

    def guarded(self, settings: Settings, **kwargs) -> None:
        if settings.db_host != str(_cluster.socket_dir):
            raise RuntimeError(f"測試不得連到拋棄式叢集以外的資料庫：{settings.db_host}:{settings.db_port}")
        if settings.db_name == database.name:
            database.ensure()
        original(self, settings, **kwargs)

    monkeypatch.setattr(db.Database, "__init__", guarded)
    yield database
    for name, value in saved.items():
        object.__setattr__(default_settings, name, value)
    db.close_all()
    if database.created:
        _cluster.drop(database.name)


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        finmind_token="test-token",
        finmind_volume_unit="lots",
    )


@pytest.fixture
def store(test_settings: Settings) -> MarketStore:
    return MarketStore(settings_=test_settings)


def adopt_cache(store: MarketStore) -> None:
    """把手工擺好的快取檔登錄進資料庫（等同移轉進來的舊檔），之後才能經 `MarketStore` 續寫。"""
    with store.database.transaction() as conn:
        for path in store.normalized_dir.rglob("*.parquet"):
            table, year = path.relative_to(store.normalized_dir).parts[0], path.parent.name.removeprefix("year=")
            frame = align(pl.read_parquet(path, hive_partitioning=False), table, fill_missing=True)
            upsert_rows(conn, table, frame)
            write_state(conn, table, int(year) if year.isdigit() else 0, file_sha256(path), frame.height)


def forget_rows(store: MarketStore, table: str, symbol: str) -> None:
    """正本裡從來沒有這一檔：資料庫與快取檔一起拿掉。"""
    with store.database.connection() as conn:
        conn.execute(f"DELETE FROM market.{table} WHERE symbol = %s", (symbol,))
    store.rebuild(table)


@pytest.fixture
def duck(store: MarketStore) -> Iterable[DuckStore]:
    d = DuckStore(settings_=Settings(data_dir=store.root))
    yield d
    d.close()

# ── HB-12：測試不得連網（docs/guides/hard-boundaries.md）──────────────────────
# 連往非本機位址、或解析非本機網域，一律 RuntimeError；Unix socket 與本機回環不受限。
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "testserver"}
_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_getaddrinfo = socket.getaddrinfo
try:  # yfinance 用它連線；libcurl 不經過 Python 的 socket，要另外攔
    import curl_cffi
except ImportError:
    curl_cffi = None


def _is_local(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode()
    return host is None or str(host) in _LOCAL_HOSTS or str(host).startswith("127.")


def _deny(target) -> RuntimeError:
    return RuntimeError(f"HB-12：測試不得連網（目標 {target!r}）；請用 httpx.MockTransport 或錄製的 fixture")


def _guarded_connect(self, address, *args, **kwargs):
    if self.family != socket.AF_UNIX and not _is_local(address[0]):
        raise _deny(address)
    return _real_connect(self, address, *args, **kwargs)


def _guarded_connect_ex(self, address, *args, **kwargs):
    if self.family != socket.AF_UNIX and not _is_local(address[0]):
        raise _deny(address)
    return _real_connect_ex(self, address, *args, **kwargs)


def _guarded_getaddrinfo(host, *args, **kwargs):
    if not _is_local(host):
        raise _deny(host)
    return _real_getaddrinfo(host, *args, **kwargs)


def _denied_curl(self, *args, **kwargs):
    raise _deny("curl_cffi")


@pytest.fixture(autouse=True)
def _block_network(monkeypatch):
    if curl_cffi is not None:
        monkeypatch.setattr(curl_cffi.Curl, "perform", _denied_curl)
        monkeypatch.setattr(curl_cffi.AsyncCurl, "add_handle", _denied_curl)
    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", _guarded_getaddrinfo)
