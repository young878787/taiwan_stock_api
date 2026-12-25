"""行情回應：與舊讀法逐位元組相同、依資料版本失效、容量上限、只算一次、gzip。"""

from __future__ import annotations

import gzip
import json
import sys
import threading
from pathlib import Path

import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server_support import (  # noqa: E402
    clean_env,  # noqa: F401
    client,  # noqa: F401
    daily_frame,
    seed_market_cap,
    settings,  # noqa: F401
)

from kstock.server.data import BAR_COLUMNS, chip_columns, dates, numbers, shares  # noqa: E402
from kstock.server.responses import ResponseCache, accepts, dumps, payload  # noqa: E402
from kstock.serving import rebuild  # noqa: E402
from kstock.storage.market import MarketStore  # noqa: E402
from kstock.storage.market_read import MarketSnapshot  # noqa: E402


def _from_files(settings, table: str, symbol: str, columns) -> pl.DataFrame:  # noqa: F811
    """2026-12-25 以前的讀法：直接掃逐年的 Parquet。"""
    files = MarketStore(settings_=settings).normalized_files(table)
    scans = [pl.scan_parquet(f, hive_partitioning=False).filter(pl.col("symbol") == symbol).select(columns) for f in files]
    return pl.concat(pl.collect_all(scans), how="vertical_relaxed").sort("date")


def test_same_bytes_as_reading_the_files(client, settings):  # noqa: F811
    extreme = daily_frame("1101").with_columns(
        close=pl.when(pl.int_range(pl.len()) % 3 == 0).then(0.1 + 0.2).otherwise(1e-7 + pl.int_range(pl.len()) / 3),
        turnover_twd=pl.lit(float("nan")),
        volume_shares=pl.lit(9_007_199_254_740_993),
    )
    MarketStore(settings_=settings).write_normalized("daily", extreme)
    version = MarketStore(settings_=settings).data_version()
    for symbol in ("1101", "2317", "2330"):
        bars = _from_files(settings, "daily", symbol, BAR_COLUMNS)
        columns = {"date": dates(bars["date"])} | {n: numbers(bars[n]) for n in BAR_COLUMNS[1:]}
        expected = {"schema_version": 1, "symbol": symbol, "interval": "1d", "adjust": "none",
                    "data_version": version, "columns": columns}
        assert client.get(f"/api/v2/bars/{symbol}").content == dumps(expected)
        for kind in ("institutional", "margin"):
            names = chip_columns(kind)
            frame = _from_files(settings, kind, symbol, names)
            columns = {"date": dates(frame["date"])} | {n: shares(frame[n]) for n in names if n != "date"}
            expected = {"schema_version": 1, "symbol": symbol, "kind": kind, "data_version": version, "columns": columns}
            assert client.get(f"/api/v2/chips/{symbol}?kind={kind}").content == dumps(expected)


def test_repeated_requests_do_not_read_again_until_the_data_changes(client, settings, monkeypatch):  # noqa: F811
    seed_market_cap(settings)
    reads = []
    original = MarketSnapshot.symbol
    monkeypatch.setattr(MarketSnapshot, "symbol", lambda self, *a, **k: reads.append(a) or original(self, *a, **k))
    urls = ("/api/v2/bars/2330", "/api/v2/chips/2330?kind=margin", "/api/v2/universe/market-cap", "/api/v2/quotes?symbols=2330")
    before = [client.get(url).json() for url in urls]
    count = len(reads)
    assert [client.get(url).json() for url in urls] == before and len(reads) == count == 2

    store = MarketStore(settings_=settings)
    store.write_normalized("daily", daily_frame("2330").with_columns(close=pl.col("close") + 1))
    rebuild(store, settings.serve_dir, provisional_volume_date=None, workers=1)
    after = [client.get(url).json() for url in urls]
    assert len(reads) == 2 * count
    assert after[0]["columns"]["close"][0] == before[0]["columns"]["close"][0] + 1
    assert after[2]["items"][0]["close"] == before[2]["items"][0]["close"] + 1
    assert after[3]["quotes"][0]["close"] == before[3]["quotes"][0]["close"] + 1
    assert {doc["data_version"] for doc in after} == {store.data_version()}


def test_quotes_follow_a_meta_only_rebuild(client, settings):  # noqa: F811
    """暫定成交量定案：資料版本沒變，只有 meta 更新，也不得拿到舊的。"""
    url, store = "/api/v2/quotes?symbols=2330", MarketStore(settings_=settings)
    last = daily_frame("2330")["date"].max()
    for provisional in (last, None, last):
        rebuild(store, settings.serve_dir, provisional_volume_date=provisional, workers=1)
        assert client.get(url).json()["quotes"][0]["provisional"] is (provisional is not None)


# ── ResponseCache ──


def _ready(size: int, fill: bytes = b"x"):
    return payload(fill * size, "application/octet-stream")


def test_size_never_exceeds_the_limit_and_oldest_goes_first():
    cache = ResponseCache(max_bytes=100)
    calls = []

    def get(name: str, size: int = 40):
        return cache.get("s", "v1", (name,), lambda: (calls.append(name) or "v1", _ready(size)))

    get("a"), get("b"), get("a")
    get("c")  # 丟掉最久沒用的 b
    assert cache.size == 80
    get("a"), get("c")
    assert calls == ["a", "b", "c"]
    get("b")
    assert calls == ["a", "b", "c", "b"] and cache.size <= 100
    get("huge", 101)
    get("huge", 101)
    assert calls[-2:] == ["huge", "huge"] and cache.size == 80  # 放不下的不留，也不擠掉別人


def test_a_new_version_drops_only_that_source():
    cache = ResponseCache()
    for source in ("market", "serving"):
        cache.get(source, "v1", ("k",), lambda: ("v1", _ready(10)))
    assert cache.get("market", "v2", ("k",), lambda: ("v2", _ready(20))).size == 20
    assert cache.size == 30
    cache.get("serving", "v1", ("k",), lambda: pytest.fail("另一個來源不受影響"))


def test_content_read_under_another_version_is_not_kept():
    cache = ResponseCache()
    cache.get("market", "v1", ("k",), lambda: ("v2", _ready(10)))
    assert cache.size == 0


def test_simultaneous_requests_compute_once():
    cache, calls, barrier = ResponseCache(), [], threading.Barrier(8)
    release = threading.Event()
    results = []

    def build():
        calls.append(1)
        assert release.wait(10)
        return "v1", _ready(10)

    def work():
        barrier.wait()
        results.append(cache.get("s", "v1", ("k",), build))

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    threading.Timer(0.1, release.set).start()
    for thread in threads:
        thread.join(10)
    assert len(calls) == 1 and len(results) == 8 and not cache._building


def test_failure_is_not_cached():
    cache = ResponseCache()
    with pytest.raises(ZeroDivisionError):
        cache.get("s", "v1", ("k",), lambda: 1 / 0)
    assert cache.get("s", "v1", ("k",), lambda: ("v1", _ready(3))).size == 3 and not cache._building


# ── gzip ──


def test_large_json_is_gzipped_with_its_own_etag(client, settings):  # noqa: F811
    url = "/api/v2/bars/2330"
    with client.stream("GET", url, headers={"Accept-Encoding": "gzip"}) as packed:
        raw = b"".join(packed.iter_raw())
    plain = client.get(url, headers={"Accept-Encoding": "identity"})
    assert packed.headers["content-encoding"] == "gzip" and len(raw) < len(plain.content)
    assert int(packed.headers["content-length"]) == len(raw)
    assert gzip.decompress(raw) == plain.content and "content-encoding" not in plain.headers
    assert packed.headers["vary"] == plain.headers["vary"] == "Accept-Encoding"
    assert packed.headers["etag"] != plain.headers["etag"]
    for etag in (packed.headers["etag"], plain.headers["etag"]):
        assert client.get(url, headers={"If-None-Match": etag}).status_code == 304


def test_small_binary_and_stream_are_not_gzipped(client):  # noqa: F811
    threading.Timer(0.2, client.app.state.event_hub.close).start()
    for url in ("/api/v2/live/quotes?symbols=2330", "/api/v2/bars/2330?format=kbr", "/api/v2/user/events"):
        response = client.get(url, headers={"Accept-Encoding": "gzip"})
        assert response.status_code == 200 and "content-encoding" not in response.headers, url


def test_uncached_documents_are_gzipped_too(client):  # noqa: F811
    body = {"symbol": "2330", "adjust": "none", "indicators": [{"id": "sma", "params": {"n": 5}}]}
    response = client.post("/api/v2/indicators/compute", json=body)
    assert response.headers["content-encoding"] == "gzip" and response.headers["cache-control"] == "no-store"
    assert json.loads(response.content)["symbol"] == "2330"


@pytest.mark.parametrize(
    ("header", "expected"),
    [("gzip", True), ("br, GZIP;q=0.5", True), ("gzip;q=0", False), ("gzip; q=0.0", False), ("", False), ("xgzip", False)],
)
def test_accept_encoding(header, expected):
    assert accepts(header, "gzip") is expected
