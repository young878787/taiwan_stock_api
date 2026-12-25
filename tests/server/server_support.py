"""tests/server 共用：測試正本與服務層、假資料來源、TestClient、契約 Schema 驗證。"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl
import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from conftest import ensure_user

from kstock.config.settings import Settings
from kstock.models.schema import TABLE_DTYPES
from kstock.obs.alerts import AlertStore
from kstock.obs.health import HealthSnapshot, JobStatus, TableFreshness
from kstock.serving import decode_kbr1, rebuild
from kstock.storage.market import MarketStore
from kstock.userstate import Accounts, UserStates, UserStateStore

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "contracts"
TAIPEI = ZoneInfo("Asia/Taipei")
BASE_URL = "http://127.0.0.1:8010"
WATCHLIST_ID = "11111111-1111-4111-8111-111111111111"
LAYOUT_ID = "22222222-2222-4222-8222-222222222222"
ITEM_ID = "33333333-3333-4333-8333-333333333333"
STAMP = "2026-12-21T20:30:00+08:00"
NULL_PRICE_DATE = date(2026, 1, 16)
EX_DATE = date(2026, 1, 12)


# ── 資料 ──


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    day = start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


DATES_2024 = weekdays(date(2024, 1, 2), 30)
DATES_2026 = weekdays(date(2026, 1, 2), 30)
ALL_DATES = DATES_2024 + DATES_2026


def daily_frame(symbol: str, dates: list[date] = ALL_DATES) -> pl.DataFrame:
    close = [None if d == NULL_PRICE_DATE else 100.0 + i * 0.5 for i, d in enumerate(dates)]
    return pl.DataFrame(
        {
            "symbol": [symbol] * len(dates),
            "market": ["TSE"] * len(dates),
            "date": dates,
            "open": close,
            "high": [None if c is None else c + 1 for c in close],
            "low": [None if c is None else c - 1 for c in close],
            "close": close,
            "volume_shares": [1000 * (i + 1) for i in range(len(dates))],
            "turnover_twd": [123456.0 * (i + 1) for i in range(len(dates))],
            "trade_count": [1] * len(dates),
            "source": ["twse"] * len(dates),
        },
        schema=TABLE_DTYPES["daily"],
    )


def _chips(symbol: str, table: str, dates: list[date]) -> pl.DataFrame:
    values = [c for c in TABLE_DTYPES[table] if c not in ("symbol", "date", "source")]
    data = {"symbol": [symbol] * len(dates), "date": dates, "source": ["twse"] * len(dates)}
    data |= {name: [1000.0 * (i + 1) + j for i in range(len(dates))] for j, name in enumerate(values)}
    return pl.DataFrame(data, schema=TABLE_DTYPES[table])


def seed_parquet(settings: Settings) -> MarketStore:
    store = MarketStore(settings_=settings)
    store.write_normalized("daily", pl.concat([daily_frame("2330"), daily_frame("2317")]))
    store.write_normalized("institutional", _chips("2330", "institutional", DATES_2026[:5]))
    store.write_normalized("margin", _chips("2330", "margin", DATES_2026[:5]))
    events = pl.DataFrame(
        [
            {
                "symbol": "2330",
                "ex_date": EX_DATE,
                "prev_close": 100.0,
                "ref_price": 98.0,
                "kind": "cash_dividend",
                "source": "twse",
            }
        ],
        schema=TABLE_DTYPES["adj_event"],
    )
    store.write_normalized("adj_event", events)
    instruments = pl.DataFrame(
        [
            {
                "symbol": symbol,
                "name": name,
                "market": "TSE",
                "industry": "半導體業",
                "list_date": date(1994, 9, 5),
                "delist_date": None,
                "status": "active",
                "snapshot_date": date(2026, 12, 1),
            }
            for symbol, name in (("2330", "台積電"), ("2317", "鴻海"))
        ],
        schema=TABLE_DTYPES["instrument"],
    )
    store.write_reference_table("instrument", instruments, ["symbol"])
    return store


SHARES_DATE = DATES_2026[5]


def seed_market_cap(settings: Settings) -> None:
    """發行股數快照（兩市場同日）＋一檔上櫃日K；收盤三檔相同，市值依股數排序。"""
    store = MarketStore(settings_=settings)
    otc = daily_frame("6488").with_columns(pl.lit("OTC").alias("market"), pl.lit("tpex").alias("source"))
    store.write_normalized("daily", otc)
    rows = [("2330", "TSE", 25_932_000_000, "twse"), ("2317", "TSE", 13_900_000_000, "twse"),
            ("6488", "OTC", 478_000_000, "tpex")]
    frame = pl.DataFrame(
        [{"symbol": s, "market": m, "date": SHARES_DATE, "shares_issued": n, "source": src} for s, m, n, src in rows],
        schema=TABLE_DTYPES["issued_shares"],
    )
    store.write_normalized("issued_shares", frame)


def seed_research(settings: Settings) -> Path:
    folder = settings.data_dir / "qlab"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "backtest_report.md").write_text("# fin_factor 台股投組回測報告\n\n內容\n", encoding="utf-8")
    (folder / "oos_backtest_report.md").write_text("# 樣本外回測報告\n", encoding="utf-8")
    (folder / "factor_report.md").write_text("沒有標題\n", encoding="utf-8")
    (folder / "exec_timing_report.md").write_text("# 執行時點\n", encoding="utf-8")
    (folder / "trades_alpha_5d.csv").write_text("﻿symbol,status\nTSE1101,closed\n", encoding="utf-8")
    (folder / "oos_trades_alpha_5d.csv").write_text("﻿symbol,status\nTSE1102,open\n", encoding="utf-8")
    return folder


def watchlist_doc(**changes) -> dict:
    return {"id": WATCHLIST_ID, "name": "核心", "symbols": ["2330"], "updated_at": STAMP, **changes}


def layout_doc(**changes) -> dict:
    return {
        "schema_version": 1,
        "id": LAYOUT_ID,
        "name": "預設",
        "interval": "1d",
        "adjust": "none",
        "indicators": [{"id": "sma", "params": {"n": 5}}],
        "updated_at": STAMP,
        **changes,
    }


def drawing_doc(symbol: str = "2330", **changes) -> dict:
    item = {
        "id": ITEM_ID,
        "tool": "horizontal_line",
        "points": [{"time": "2026-01-02", "price_raw": 100.0}],
        "created_mode": "raw",
        "created_at": STAMP,
    }
    return {"schema_version": 2, "symbol": symbol, "interval": "1d", "items": [item], **changes}


def user_store(settings: Settings, username: str = "owner", role: str = "admin") -> UserStateStore:
    """某位使用者的存取層；帳號不存在時建立。"""
    return UserStates(settings).of(ensure_user(settings, username, role).id)


def seed_user_state(settings: Settings) -> UserStateStore:
    store = user_store(settings)
    store.put_watchlist(watchlist_doc())
    store.put_layout(layout_doc())
    store.put_drawings("2330", drawing_doc(), base_rev=0)
    return store


def seed_all(settings: Settings) -> Settings:
    store = seed_parquet(settings)
    rebuild(store, settings.serve_dir, provisional_volume_date=None, today=date(2026, 12, 22), workers=1)
    seed_research(settings)
    seed_user_state(settings)
    AlertStore.from_settings(settings).raise_alert("job_failed", "margin:2026-12-17", "red", "margin 逾時")
    return settings


def make_settings(tmp_path: Path, **changes) -> Settings:
    return Settings(project_root=REPO, data_dir=tmp_path / "data", **changes)


_ENV = (
    "KSTOCK_ALLOWED_HOSTS",
    "KSTOCK_TLS_CERT",
    "KSTOCK_TLS_KEY",
    "KSTOCK_DATA_DIR",
    "KSTOCK_LOG_DIR",
    "KSTOCK_LOG_LEVEL",
    "KSTOCK_LOG_LEVELS",
    "KSTOCK_ALERT_WEBHOOK",
    "KSTOCK_LIVE_SOURCE",
)


@pytest.fixture
def clean_env(monkeypatch):
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def settings(tmp_path, clean_env) -> Settings:
    return seed_all(make_settings(tmp_path))


# ── 假資料來源 ──


class FakeSystemSource:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.events = [
            {
                "ts": "2026-12-18T14:31:02.418+08:00",
                "level": "INFO",
                "category": "ingest",
                "logger": "kstock.ingest.twse",
                "event": "fetch_done",
                "msg": "ok",
                "run_id": "r-20261218-prices-01",
            }
        ]
        self.truncated = False

    def snapshot(self) -> HealthSnapshot:
        now = datetime(2026, 12, 21, 9, 15, tzinfo=TAIPEI)
        return HealthSnapshot(
            now=now,
            is_trading_day=True,
            expected_trading_day=date(2026, 12, 21),
            heartbeat_age_s=12.4,
            tables=(TableFreshness("daily", date(2026, 12, 18), 1),),
            jobs=(JobStatus("prices", "success", "r-20261218-prices-02", now, None),),
            quality_mismatch=3,
            disk_free_gb=182.5,
            data_version="2026-12-18+3f2a9c1d",
            open_alerts=1,
        )

    def job_runs(self, **filters) -> list[dict]:
        self.calls.append(("job_runs", filters))
        return [
            {
                "run_id": "r-20261218-prices-02",
                "job": "prices",
                "trade_date": "2026-12-18",
                "state": "success",
                "attempt": 2,
                "started_at": "2026-12-18T14:40:00+08:00",
                "finished_at": "2026-12-18T14:52:11+08:00",
                "error_type": None,
                "rows": 2231,
                "message": None,
                "trigger": "schedule",
            }
        ]

    def log_events(self, **filters) -> tuple[list[dict], bool]:
        self.calls.append(("log_events", filters))
        return list(self.events), self.truncated


# ── App ──


def sign_in(client: TestClient, settings: Settings, username: str = "owner", role: str = "admin") -> str:
    """直接建立登入狀態（登入端點另有測試）；回傳 Cookie 裡的 token。"""
    token = Accounts(settings).open_session(ensure_user(settings, username, role).id)
    client.cookies.set("kstock_session", token)
    return token


def make_client(
    settings: Settings, *, wired: bool = False, user: str | None = "owner", role: str = "admin", **kwargs
) -> TestClient:
    """`user` 為 None 時不登入。"""
    from kstock.server import create_app

    if wired:
        kwargs.setdefault("system_source", FakeSystemSource())
    kwargs.setdefault("host", "127.0.0.1")
    client = TestClient(create_app(settings, **kwargs), base_url=BASE_URL)
    if user is not None:
        sign_in(client, settings, user, role)
    return client


@pytest.fixture
def client(settings):
    with make_client(settings, wired=True, dev=True) as test_client:
        yield test_client


def chunk_url(client: TestClient, symbol: str = "2330") -> str:
    return client.get(f"/api/v2/symbols/{symbol}/meta").json()["chunks"][0]["url"]


# ── Schema ──


def _registry() -> Registry:
    paths = [*CONTRACTS.glob("*.schema.json"), *(CONTRACTS / "api").glob("*.schema.json")]
    docs = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    return Registry().with_resources([(d["$id"], Resource.from_contents(d)) for d in docs])


def schema_errors(name: str, document) -> list[str]:
    """`name` 例：`api/bars_json`、`drawing`、`indicators`。"""
    schema = json.loads((CONTRACTS / f"{name}.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, registry=_registry(), format_checker=Draft202012Validator.FORMAT_CHECKER)
    return [f"{e.json_path}: {e.message}" for e in validator.iter_errors(document)]


def assert_contract(response, check: str | None) -> None:
    """依案例的 `check` 驗證回應本體。"""
    if check == "empty":
        assert response.content == b""
    elif check == "kbr":
        assert response.headers["content-type"] == "application/octet-stream"
        assert decode_kbr1(response.content).height > 0
    elif check == "csv":
        assert response.headers["content-type"].startswith("text/csv")
        assert "symbol,status" in response.text
    elif check == "sse":
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-store"
        assert ": connected" in response.text
    elif check == "metrics":
        assert response.headers["content-type"].startswith("text/plain")
        assert "# TYPE api_requests_total counter" in response.text
    else:
        assert response.headers["content-type"].startswith("application/json")
        assert schema_errors(check, response.json()) == []
