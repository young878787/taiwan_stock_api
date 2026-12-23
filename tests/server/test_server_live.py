"""分K 查詢與盤中行情端點：正本內容、區間、未啟用時的回應。"""

from __future__ import annotations

from datetime import datetime

import polars as pl
from server_support import assert_contract, clean_env, client, settings  # noqa: F401

from kstock.models.schema import TABLE_DTYPES
from kstock.storage.parquet import ParquetStore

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
    ParquetStore(settings_=settings).write_normalized("bars_15m", frame)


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
