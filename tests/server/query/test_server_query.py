"""跨標的查詢：單日全市場、多檔區間、排序、篩選、分頁、CSV、每人同時上限與逾時。"""

from __future__ import annotations

import base64
import io
import json
import sys
import threading
from datetime import date
from pathlib import Path

import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server_support import (  # noqa: E402
    DATES_2024,
    DATES_2026,
    NULL_PRICE_DATE,
    assert_contract,
    clean_env,  # noqa: F401
    client,  # noqa: F401
    seed_market_cap,
    settings,  # noqa: F401
)

from kstock.db import DatabaseBusy  # noqa: E402
from kstock.server.routers.query import MAX_CONCURRENT, QuerySlots  # noqa: E402
from kstock.storage.market_read import MarketSnapshot  # noqa: E402

BARS, CHIPS = "/api/v2/query/bars", "/api/v2/query/chips"
DAY = DATES_2026[5].isoformat()


@pytest.fixture
def market(client, settings):  # noqa: F811
    """三檔：2317、2330（上市）、6488（上櫃）。"""
    seed_market_cap(settings)
    return client


def rows(response) -> list[tuple]:
    assert response.status_code == 200, response.text
    columns = response.json()["columns"]
    return list(zip(columns["symbol"], columns["date"], strict=True))


def test_whole_market_on_one_day(market):
    response = market.get(BARS, params={"start": DAY, "end": DAY})
    assert_contract(response, "api/query_bars")
    assert rows(response) == [("2317", DAY), ("2330", DAY), ("6488", DAY)]
    body = response.json()
    assert body["columns"]["market"] == ["TSE", "TSE", "OTC"] and body["next_cursor"] is None
    single = market.get(f"/api/v2/bars/2330?start={DAY}&end={DAY}").json()
    assert body["data_version"] == single["data_version"]
    for name in ("open", "high", "low", "close", "volume_shares", "turnover_twd"):
        assert body["columns"][name][1] == single["columns"][name][0]
    otc = market.get(BARS, params={"start": DAY, "end": DAY, "market": "OTC"})
    assert rows(otc) == [("6488", DAY)]


@pytest.mark.parametrize("params", [{}, {"start": DAY}, {"end": DAY}, {"start": "2026-01-02", "end": "2026-01-05"}])
def test_whole_market_is_limited_to_one_day(market, params):
    response = market.get(BARS, params=params)
    assert response.status_code == 422 and "symbols" in response.json()["detail"]


def test_several_symbols_over_a_range(market):
    start, end = DATES_2026[0].isoformat(), DATES_2026[2].isoformat()
    found = rows(market.get(BARS, params={"symbols": "6488,2330,6488,9999", "start": start, "end": end}))
    days = [d.isoformat() for d in DATES_2026[:3]]
    assert found == [(s, d) for s in ("2330", "6488") for d in days]


@pytest.mark.parametrize("sort", ["symbol", "-symbol", "date", "-date", "close", "-close", "volume_shares", "-market"])
@pytest.mark.parametrize("limit", [1, 7, 50])
def test_pages_join_into_exactly_the_sorted_result(market, sort, limit):
    """每一頁接起來不重複、不遺漏，順序同一次查完；含缺價的列（排最後）。"""
    params = {"symbols": "2330,2317,6488", "start": "2026-01-01", "sort": sort}
    whole = market.get(BARS, params={**params, "limit": 5000}).json()["columns"]
    expected = list(zip(whole["symbol"], whole["date"], strict=True))
    assert len(expected) == 3 * len(DATES_2026)
    column = sort.removeprefix("-")
    present = [v for v in whole[column] if v is not None]
    assert present == sorted(present, reverse=sort.startswith("-"))
    assert None not in whole[column][: len(present)]

    joined, cursor = [], None
    for _ in range(len(expected) + 1):
        page = market.get(BARS, params={**params, "limit": limit, **({"cursor": cursor} if cursor else {})})
        joined += rows(page)
        cursor = page.json()["next_cursor"]
        if cursor is None:
            break
    assert joined == expected


def test_filters_all_apply(market):
    params = {"symbols": "2330", "start": "2026-01-01"}
    everything = market.get(BARS, params=params).json()["columns"]
    low, high = everything["close"][3], everything["volume_shares"][-3]
    found = market.get(BARS, params={**params, "filter": [f"close:gt:{low}", f"volume_shares:lte:{high}"]}).json()["columns"]
    expected = [d for d, c, v in zip(everything["date"], everything["close"], everything["volume_shares"], strict=True)
                if c is not None and c > low and v <= high]
    assert found["date"] == expected and NULL_PRICE_DATE.isoformat() not in expected


@pytest.mark.parametrize(
    "params",
    [
        {"filter": "source:eq:1"},
        {"filter": "symbol:eq:2330"},
        {"filter": "close:like:1"},
        {"filter": "close:gte:1e5"},
        {"filter": "close:gte:1;drop table"},
        {"filter": ["close:gte:1"] * 9},
        {"sort": "source"},
        {"sort": "close desc"},
        {"limit": 5001},
        {"limit": 0},
        {"symbols": "2330'"},
        {"market": "EMG"},
        {"format": "xlsx"},
        {"start": "2026-02-01", "end": "2026-01-01"},
    ],
)
def test_bad_parameters_are_422(market, params):
    response = market.get(BARS, params={"symbols": "2330", **params})
    assert response.status_code == 422
    assert_contract(response, "api/error")


def _cursor(*parts) -> str:
    return base64.urlsafe_b64encode(json.dumps(parts).encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    "cursor",
    [
        "x",
        "%%%",
        _cursor("symbol"),
        _cursor("symbol", "2330", "2330", "2026-01-05"),  # 排序不同
        _cursor("close", "abc", "2330", "2026-01-05"),
        _cursor("close", True, "2330", "2026-01-05"),
        _cursor("close", 10**400, "2330", "2026-01-05"),
        _cursor("close", 1.0, "2330\0", "2026-01-05"),
        _cursor("close", 1.0, 2330, "2026-01-05"),
        _cursor("close", 1.0, "2330", "昨天"),
        _cursor("close", 1.0, "\ud800", "2026-01-05"),
        _cursor("close", [1], "2330", "2026-01-05"),
        base64.urlsafe_b64encode(b"[" * 380).decode(),
    ],
)
def test_tampered_cursor_is_422(market, cursor):
    response = market.get(BARS, params={"symbols": "2330", "sort": "close", "cursor": cursor})
    assert response.status_code == 422, response.text


def test_csv_pages_carry_the_cursor_in_a_header(market):
    params = {"symbols": "2330", "start": "2026-01-01", "limit": 20, "format": "csv"}
    first = market.get(BARS, params=params)
    assert first.headers["content-type"].startswith("text/csv")
    assert first.headers["content-disposition"] == 'attachment; filename="bars.csv"'
    second = market.get(BARS, params={**params, "cursor": first.headers["x-next-cursor"]})
    assert "x-next-cursor" not in second.headers
    frames = [pl.read_csv(io.BytesIO(r.content), schema_overrides={"symbol": pl.Utf8}) for r in (first, second)]
    whole = market.get(BARS, params={**params, "limit": 1000, "format": "json"}).json()["columns"]
    joined = pl.concat(frames)
    assert joined["date"].to_list() == whole["date"] and joined["close"].to_list() == whole["close"]


def test_chips_whole_shares(market):
    first = DATES_2026[0].isoformat()
    for kind in ("institutional", "margin"):
        response = market.get(CHIPS, params={"kind": kind, "start": first, "end": first})
        assert_contract(response, "api/query_chips")
        body, single = response.json(), market.get(f"/api/v2/chips/2330?kind={kind}").json()["columns"]
        assert body["kind"] == kind and body["columns"]["symbol"] == ["2330"]
        for name, values in single.items():
            assert body["columns"][name] == values[:1]
        text = market.get(CHIPS, params={"kind": kind, "start": first, "end": first, "format": "csv"}).text
        assert ".0" not in text  # 股數一律整數


def test_each_person_gets_two_at_a_time():
    slots = QuerySlots()
    with slots.take("甲"), slots.take("甲"):
        with pytest.raises(Exception) as excinfo, slots.take("甲"):
            pass
        assert excinfo.value.status_code == 429
        with slots.take("乙"):
            pass
    with slots.take("甲"):
        pass
    assert not slots._running


def test_too_many_at_once_is_429(market, monkeypatch):
    release, entered = threading.Event(), threading.Semaphore(0)
    original = MarketSnapshot.page

    def slow(self, query):
        entered.release()
        assert release.wait(10)
        return original(self, query)

    monkeypatch.setattr(MarketSnapshot, "page", slow)
    params = {"symbols": "2330", "limit": 1}
    statuses: list[int] = []
    threads = [
        threading.Thread(target=lambda: statuses.append(market.get(BARS, params=params).status_code))
        for _ in range(MAX_CONCURRENT)
    ]
    for thread in threads:
        thread.start()
    for _ in threads:
        assert entered.acquire(timeout=10)
    try:
        refused = market.get(BARS, params=params)
    finally:
        release.set()
        for thread in threads:
            thread.join()
    assert refused.status_code == 429 and refused.headers["retry-after"] == "1"
    assert_contract(refused, "api/error")
    assert statuses == [200, 200]


def test_slow_query_asks_for_a_smaller_range(market, monkeypatch):
    def timeout(self, query):
        raise DatabaseBusy("canceling statement due to statement timeout")

    monkeypatch.setattr(MarketSnapshot, "page", timeout)
    response = market.get(BARS, params={"symbols": "2330"})
    assert response.status_code == 503 and "縮小" in response.json()["detail"]


def test_dates_far_apart_are_both_found(market):
    found = rows(market.get(BARS, params={"symbols": "2330", "limit": 5000}))
    assert found[0][1] == DATES_2024[0].isoformat() and date.fromisoformat(found[-1][1]) == DATES_2026[-1]
