from __future__ import annotations

import socket
import uuid
from datetime import date
from pathlib import Path
from typing import Iterable

import polars as pl
import pytest
from pg_cluster import PASSWORD, PORT, USER, Cluster

from kstock import db
from kstock.config.settings import Settings
from kstock.storage.duckdb import DuckStore
from kstock.storage.parquet import ParquetStore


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
    original = db.Database.__init__

    def guarded(self, settings: Settings, **kwargs) -> None:
        if settings.db_host != str(_cluster.socket_dir):
            raise RuntimeError(f"測試不得連到拋棄式叢集以外的資料庫：{settings.db_host}:{settings.db_port}")
        if settings.db_name == database.name:
            database.ensure()
        original(self, settings, **kwargs)

    monkeypatch.setattr(db.Database, "__init__", guarded)
    yield database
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
def store(test_settings: Settings) -> ParquetStore:
    return ParquetStore(settings_=test_settings)


@pytest.fixture
def duck(store: ParquetStore) -> Iterable[DuckStore]:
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
