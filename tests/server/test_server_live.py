"""分K 查詢與盤中行情端點：正本內容、區間、未啟用時的回應。"""

from __future__ import annotations

import json
import threading
from datetime import datetime

import polars as pl
import pytest
from server_support import (  # noqa: F401
    TAIPEI,
    assert_contract,
    clean_env,
    client,
    make_client,
    make_settings,
    sign_in,
    schema_errors,
    seed_all,
    settings,
    user_store,
    watchlist_doc,
    WATCHLIST_ID,
)

from kstock.adapters.intraday.mis import MisReply, Snapshot
from kstock.live.service import LiveService
from kstock.models.schema import TABLE_DTYPES
from kstock.storage.market import MarketStore
from kstock.userstate import UserStates

URL = "/api/v2/bars/2330/intraday"
CLIENT = "aaaaaaaa-0000-4000-8000-000000000001"


def _seed(settings) -> None:  # noqa: F811
    times = [datetime(2026, 1, 5, 9, 0), datetime(2026, 1, 5, 13, 15), datetime(2026, 1, 6, 9, 0)]
    frame = pl.DataFrame(
        {
            "symbol": ["2330"] * 3,
            "market": ["TSE"] * 3,
            "date": times,
            "open": [100.0, 101.0, 102.0],
            "high": [101.0, 102.0, 103.0],
            "low": [99.0, 100.0, 101.0],
            "close": [100.5, 101.5, 102.5],
            "volume_shares": [1000, 2000, 3000],
            "turnover_twd": [None] * 3,
            "complete": [True, False, True],
            "source": ["mis"] * 3,
        },
        schema=TABLE_DTYPES["bars_15m"],
    )
    MarketStore(settings_=settings).write_normalized("bars_15m", frame)


def test_intraday_bars_use_the_bar_start_as_key(client, settings):  # noqa: F811
    _seed(settings)
    response = client.get(URL)
    assert_contract(response, "api/bars_intraday")
    columns = response.json()["columns"]
    assert columns["time"] == ["2026-01-05T09:00", "2026-01-05T13:15", "2026-01-06T09:00"]
    assert columns["volume_shares"] == [1000, 2000, 3000] and columns["complete"] == [True, False, True]


def test_intraday_range_includes_the_whole_end_day(client, settings):  # noqa: F811
    _seed(settings)
    one_day = client.get(f"{URL}?start=2026-01-05&end=2026-01-05").json()["columns"]["time"]
    assert one_day == ["2026-01-05T09:00", "2026-01-05T13:15"]


def test_symbol_without_intraday_history_is_empty_not_missing(client):  # noqa: F811
    body = client.get(URL).json()
    assert body["columns"]["time"] == [] and body["live_date"] is None


def test_live_endpoints_report_off_when_disabled(client):  # noqa: F811
    off = {"state": "off", "reason": None, "as_of": None, "delay_s": None}
    quotes = client.get("/api/v2/live/quotes?symbols=2330,6488")
    assert quotes.json()["status"] == off and quotes.headers["cache-control"] == "no-store"
    assert client.post("/api/v2/live/focus", json={"client_id": CLIENT, "symbol": "2330"}).json()["status"] == off


# ── 啟用時 ──

NOW = datetime(2026, 2, 13, 10, 1, tzinfo=TAIPEI)  # 測試日K 最後一天的下一個平日


class _Source:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def fetch(self, targets, at) -> MisReply:
        self.calls.append([symbol for symbol, _ in targets])
        moment = datetime(2026, 2, 13, 10, 0, 55)
        return MisReply(
            tuple(Snapshot(s, moment, 120.0, moment, 119.0, 121.0, 118.0, 117.0, 5_000) for s, _ in targets), 5.0
        )

    def close(self) -> None:
        return None


@pytest.fixture
def live(client, settings):  # noqa: F811
    service = LiveService(
        settings, members=UserStates(settings).watchlist_members, publish=client.app.state.event_hub.publish_quotes, source=_Source(),
        clock=lambda: NOW,
    )
    client.app.state.live = service
    service.source = service._source
    yield service
    client.app.state.live = None


def _watch(client, symbol: str = "2330", **fields):  # noqa: F811
    response = client.post("/api/v2/live/focus", json={"client_id": CLIENT, "symbol": symbol, **fields})
    assert_contract(response, "api/live_quotes")
    return response.json()


def test_focus_returns_the_current_quote(client, live):  # noqa: F811
    assert _watch(client)["quotes"] == [] and live.source.calls == [], "路由只登記，不直接查來源"
    live.step()
    body = _watch(client)
    assert body["covered"] == {"2330": "2026-02-13T10:00:55+08:00"}
    assert body["status"]["state"] == "live" and body["quotes"][0]["close"] == 120.0
    assert client.get("/api/v2/live/quotes?symbols=2330,2317,9999").json()["quotes"][0]["symbol"] == "2330"


def test_reading_the_cache_is_not_a_subscription(client, live):  # noqa: F811
    client.get("/api/v2/live/quotes?symbols=2330,2317")
    client.get(URL)
    live.step()
    assert live.source.calls == []


def test_only_my_own_watchlist_is_followed(client, live, settings):  # noqa: F811
    """別人的清單識別碼不會讓伺服器去查，也看不出它存在。"""
    owner, family = user_store(settings), user_store(settings, "family", "member")
    owner.put_watchlist(watchlist_doc(symbols=["2317"]))
    sign_in(client, settings, "family", "member")
    hidden, unknown = (_watch(client, watchlist_id=i) for i in (WATCHLIST_ID, "99999999-9999-4999-8999-999999999999"))
    assert hidden == unknown
    _watch(client, watchlist_id=WATCHLIST_ID)
    live.step()
    assert live.source.calls == [["2330"]]
    mine = "77777777-7777-4777-8777-777777777777"
    family.put_watchlist(watchlist_doc(id=mine, symbols=["2317"]))
    _watch(client, watchlist_id=mine)
    live._due = None
    live.step()
    assert live.source.calls[-1] == ["2330", "2317"]


def test_todays_bars_follow_the_stored_ones_until_settled(client, live, settings):  # noqa: F811
    _seed(settings)
    _watch(client)
    live.step()
    body = client.get(URL).json()
    assert body["live_date"] == "2026-02-13" and body["columns"]["time"][-1] == "2026-02-13T10:00"
    assert body["columns"]["complete"][-1] is False  # 十點才開始看
    assert client.get(f"{URL}?end=2026-02-12").json()["live_date"] is None
    stored = pl.read_parquet(MarketStore(settings_=settings).normalized_files("bars_15m")[0]).tail(1)
    settled = stored.with_columns(pl.lit(datetime(2026, 2, 13, 10, 0)).cast(pl.Datetime("us")).alias("date"))
    MarketStore(settings_=settings).write_normalized("bars_15m", settled)
    body = client.get(URL).json()
    assert body["live_date"] is None and body["columns"]["close"][-1] == 102.5  # 已入庫，以正本為準


def test_opening_after_the_close_shows_the_quote_but_no_intraday_bar(client, live, settings):  # noqa: F811
    _seed(settings)
    live._clock = lambda: NOW.replace(hour=13, minute=46)
    moment = datetime(2026, 2, 13, 13, 30)
    live.source.fetch = lambda targets, at: MisReply(
        tuple(Snapshot(s, moment, 120.0, moment, 119.0, 121.0, 118.0, 117.0, 5_000) for s, _ in targets), 5.0
    )
    assert _watch(client)["quotes"] == []
    live.step()
    body = _watch(client)
    assert body["status"]["state"] == "closed" and body["quotes"][0]["close"] == 120.0 and body["quotes"][0]["bar"] is None
    intraday = client.get(URL).json()
    assert intraday["live_date"] is None and intraday["columns"]["time"][-1] == "2026-01-06T09:00"


def test_quote_events_reach_the_stream(client, live):  # noqa: F811
    hub = client.app.state.event_hub
    _watch(client)

    def run() -> None:
        while hub.subscribers == 0:
            threading.Event().wait(0.01)
        live.step()
        hub.close()

    worker = threading.Thread(target=run)
    worker.start()
    text = client.get("/api/v2/user/events").text
    worker.join(5)
    assert "event: quote\n" in text
    data = next(line for line in text.splitlines() if line.startswith("data: "))
    assert schema_errors("api/live_quotes", json.loads(data.removeprefix("data: "))) == []


def test_app_starts_and_stops_the_service(tmp_path, clean_env, monkeypatch):  # noqa: F811
    started = []
    monkeypatch.setattr(LiveService, "start", lambda self: started.append("start") or True)
    monkeypatch.setattr(LiveService, "close", lambda self: started.append("close"))
    with make_client(seed_all(make_settings(tmp_path, live_source="mis"))) as active:
        assert active.app.state.live is not None
        assert active.get("/api/v2/live/quotes?symbols=2330").json()["status"]["state"] == "closed"
    assert started == ["start", "close"]
