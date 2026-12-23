"""symbols／meta／bars／chips／indicators 目錄／市值排名：內容、篩選、快取標頭與復權接點；開發模式的 /serve。"""

from __future__ import annotations

import json
import shutil
from datetime import date

import brotli
import polars as pl
import pytest
from server_support import (
    ALL_DATES,
    CONTRACTS,
    DATES_2026,
    EX_DATE,
    NULL_PRICE_DATE,
    SHARES_DATE,
    assert_contract,
    chunk_url,
    clean_env,  # noqa: F401
    client,  # noqa: F401
    daily_frame,
    make_client,
    seed_market_cap,
    settings,  # noqa: F401
)

from kstock.models.schema import TABLE_DTYPES
from kstock.serving import decode_kbr1
from kstock.storage.parquet import ParquetStore

_ETAG_URLS = (
    "/api/v2/symbols",
    "/api/v2/symbols/2330/meta",
    "/api/v2/bars/2330",
    "/api/v2/bars/2330?format=kbr",
    "/api/v2/chips/2330?kind=margin",
    "/api/v2/quotes?symbols=2330,2317",
    "/api/v2/indicators",
    "/api/v2/research/reports",
    "/api/v2/research/reports/backtest_report.md",
    "/api/v2/research/reports/backtest_report.md/trades/trades_alpha_5d.csv",
)


@pytest.mark.parametrize("url", _ETAG_URLS)
def test_etag_and_conditional_requests(client, url):  # noqa: F811
    first = client.get(url)
    etag = first.headers["etag"]
    assert etag.startswith('"') and first.headers["cache-control"] == "no-cache"
    assert client.get(url).headers["etag"] == etag
    for header in (etag, f"W/{etag}", f'"other", {etag}', "*"):
        cached = client.get(url, headers={"If-None-Match": header})
        assert cached.status_code == 304, header
        assert cached.content == b"" and cached.headers["etag"] == etag
        assert cached.headers["cache-control"] == "no-cache"
    assert client.get(url, headers={"If-None-Match": '"other"'}).status_code == 200


def test_etag_follows_content(client, settings):  # noqa: F811
    before = client.get("/api/v2/bars/2330").headers["etag"]
    ParquetStore(settings_=settings).write_normalized("daily", daily_frame("2330").with_columns(close=pl.col("close") + 1))
    after = client.get("/api/v2/bars/2330", headers={"If-None-Match": before})
    assert after.status_code == 200 and after.headers["etag"] != before


def test_symbols_and_meta_are_serving_files(client, settings):  # noqa: F811
    assert client.get("/api/v2/symbols").content == (settings.serve_dir / "symbols.json").read_bytes()
    assert client.get("/api/v2/symbols/2330/meta").content == (settings.serve_dir / "meta" / "2330.json").read_bytes()


def test_serving_layer_not_built_is_503(client, settings):  # noqa: F811
    shutil.rmtree(settings.serve_dir)
    for url in ("/api/v2/symbols", "/api/v2/symbols/2330/meta"):
        response = client.get(url)
        assert response.status_code == 503
        assert_contract(response, "api/error")


def test_bars_full_history(client, settings):  # noqa: F811
    document = client.get("/api/v2/bars/2330").json()
    columns = document["columns"]
    assert document["adjust"] == "none" and document["interval"] == "1d"
    assert document["data_version"] == ParquetStore(settings_=settings).data_version()
    assert columns["date"] == [d.isoformat() for d in ALL_DATES]
    row = columns["date"].index(NULL_PRICE_DATE.isoformat())
    assert [columns[n][row] for n in ("open", "high", "low", "close")] == [None] * 4
    assert columns["volume_shares"][row] == 1000 * (row + 1)
    assert columns["close"][0] == 100.0 and columns["volume_shares"][0] == 1000


def test_bars_range_is_inclusive(client):  # noqa: F811
    start, end = DATES_2026[1], DATES_2026[3]
    columns = client.get(f"/api/v2/bars/2330?start={start}&end={end}").json()["columns"]
    assert columns["date"] == [d.isoformat() for d in DATES_2026[1:4]]
    one_sided = client.get(f"/api/v2/bars/2330?start={DATES_2026[-1]}").json()["columns"]
    assert len(one_sided["date"]) == 1


def test_bars_empty_range_is_200(client):  # noqa: F811
    response = client.get("/api/v2/bars/2330?start=2030-01-01")
    assert response.status_code == 200 and response.json()["columns"]["date"] == []
    assert_contract(response, "api/bars_json")


@pytest.mark.parametrize(
    "query", ["interval=1w", "start=2026-13-01", "start=20260101", "format=csv", "adjust=backward", "end=tomorrow"]
)
def test_bars_bad_query_is_422(client, query):  # noqa: F811
    assert client.get(f"/api/v2/bars/2330?{query}").status_code == 422


@pytest.mark.parametrize("symbol", ["2330' OR '1'='1", "23301234", "%2e%2e", "abcd"])
def test_bars_bad_symbol_rejected(client, symbol):  # noqa: F811
    assert client.get(f"/api/v2/bars/{symbol}").status_code in (404, 422)


def test_bars_kbr_equals_json(client):  # noqa: F811
    columns = client.get("/api/v2/bars/2330").json()["columns"]
    frame = decode_kbr1(client.get("/api/v2/bars/2330?format=kbr").content)
    assert [d.isoformat() for d in frame["date"].to_list()] == columns["date"]
    for name in ("open", "high", "low", "close", "volume_shares", "turnover_twd"):
        assert frame[name].to_list() == columns[name]


def test_bars_forward_adjust(client):  # noqa: F811
    raw = client.get("/api/v2/bars/2330").json()["columns"]
    adjusted = client.get("/api/v2/bars/2330?adjust=forward").json()
    assert adjusted["adjust"] == "forward"
    for day, before, after in zip(raw["date"], raw["close"], adjusted["columns"]["close"], strict=True):
        if before is None:
            assert after is None
        elif day < EX_DATE.isoformat():
            assert after == pytest.approx(before * 0.98)
        else:
            assert after == before
    assert adjusted["columns"]["volume_shares"] == raw["volume_shares"]


def test_announced_future_event_does_not_discount_history(client, settings):  # noqa: F811
    """已公告、還沒到的除權息：前復權的最新一根必須等於真實收盤價，歷史也不得提前打折。"""
    before = client.get("/api/v2/bars/2330?adjust=forward").json()["columns"]["close"]
    future = {"symbol": "2330", "ex_date": date(2027, 1, 4), "prev_close": 100.0, "ref_price": 50.0,
              "kind": "cash_dividend", "source": "twse"}
    ParquetStore(settings_=settings).write_normalized(
        "adj_event", pl.DataFrame([future], schema=TABLE_DTYPES["adj_event"])
    )
    assert client.get("/api/v2/bars/2330?adjust=forward").json()["columns"]["close"] == before


def test_bars_forward_kbr_is_422(client):  # noqa: F811
    assert client.get("/api/v2/bars/2330?adjust=forward&format=kbr").status_code == 422


@pytest.mark.parametrize("kind", ["institutional", "margin"])
def test_chips_in_shares(client, kind):  # noqa: F811
    document = client.get(f"/api/v2/chips/2330?kind={kind}").json()
    columns = document["columns"]
    assert columns["date"] == [d.isoformat() for d in DATES_2026[:5]]
    first = next(name for name in columns if name != "date")
    assert columns[first][:2] == [1000, 2000] and isinstance(columns[first][0], int)
    ranged = client.get(f"/api/v2/chips/2330?kind={kind}&start={DATES_2026[4]}").json()
    assert ranged["columns"]["date"] == [DATES_2026[4].isoformat()]


def test_chips_known_symbol_without_data_is_empty(client):  # noqa: F811
    response = client.get("/api/v2/chips/2317?kind=margin")
    assert response.status_code == 200 and response.json()["columns"]["date"] == []
    assert_contract(response, "api/chips_json")


def test_chips_bad_range_and_missing_kind(client):  # noqa: F811
    assert client.get("/api/v2/chips/2330?kind=margin&start=2026-02-01&end=2026-01-01").status_code == 422
    assert client.get("/api/v2/chips/2330").status_code == 422


def test_indicator_catalog_is_the_contract_file(client):  # noqa: F811
    assert client.get("/api/v2/indicators").json() == json.loads((CONTRACTS / "indicators.json").read_text("utf-8"))


_MARKET_CAP = "/api/v2/universe/market-cap"


def test_market_cap_ranking_and_filters(client):  # noqa: F811
    seed_market_cap(client.app.state.settings)
    latest = client.get(_MARKET_CAP)
    assert_contract(latest, "api/market_cap")
    body = latest.json()
    assert (body["requested_date"], body["as_of"], body["market"], body["eligible_count"]) == (
        None, SHARES_DATE.isoformat(), "all", 3)
    assert [(i["rank"], i["symbol"], i["name"], i["market"]) for i in body["items"]] == [
        (1, "2330", "台積電", "TSE"), (2, "2317", "鴻海", "TSE"), (3, "6488", "6488", "OTC")]
    top = body["items"][0]
    assert top["price_date"] == SHARES_DATE.isoformat() and top["industry"] == "半導體業"
    assert top["market_cap_twd"] == top["close"] * 25_932_000_000

    otc = client.get(f"{_MARKET_CAP}?market=OTC&limit=1&date=2026-03-31").json()
    assert (otc["requested_date"], otc["as_of"], otc["eligible_count"]) == ("2026-03-31", SHARES_DATE.isoformat(), 1)
    assert [(i["rank"], i["symbol"]) for i in otc["items"]] == [(1, "6488")]
    cached = client.get(_MARKET_CAP, headers={"If-None-Match": latest.headers["etag"]})
    assert cached.status_code == 304


def test_market_cap_errors(client):  # noqa: F811
    missing = client.get(_MARKET_CAP)
    assert missing.status_code == 503 and "issued_shares" in missing.json()["detail"]
    seed_market_cap(client.app.state.settings)
    early = client.get(f"{_MARKET_CAP}?date=2026-01-02")
    assert early.status_code == 404 and SHARES_DATE.isoformat() in early.json()["detail"]
    for query in ("limit=0", "limit=501", "market=EMG", "date=abc", "date=2026-02-30"):
        assert client.get(f"{_MARKET_CAP}?{query}").status_code == 422, query


def test_quotes_batch(client):  # noqa: F811
    response = client.get("/api/v2/quotes?symbols=2317,9999,2330,2317")
    body = response.json()
    assert_contract(response, "api/quotes")
    assert body["data_version"] == client.get("/api/v2/symbols").json()["data_version"]
    assert [q["symbol"] for q in body["quotes"]] == ["2317", "2330"] and body["missing"] == ["9999"]
    columns = client.get("/api/v2/bars/2330").json()["columns"]
    quote = body["quotes"][1]
    assert (quote["date"], quote["close"], quote["base"]) == (columns["date"][-1], columns["close"][-1], columns["close"][-2])
    assert quote["volume_shares"] == columns["volume_shares"][-1]


def test_quotes_limits(client, settings):  # noqa: F811
    codes = [f"{i:04d}" for i in range(501)]
    assert client.get(f"/api/v2/quotes?symbols={','.join(codes[:500])}").status_code == 200
    for query in ("", "symbols=", f"symbols={','.join(codes)}", "symbols=2330,", "symbols=2330 2317", "symbols=../2330"):
        assert client.get(f"/api/v2/quotes?{query}").status_code == 422, query
    shutil.rmtree(settings.serve_dir)
    assert client.get("/api/v2/quotes?symbols=2330").status_code == 503


# ── 開發模式的 /serve：只公開 bars/，依 Accept-Encoding 送預壓檔 ──


def test_br_when_accepted(client, settings):  # noqa: F811
    url = chunk_url(client)
    name = url.rsplit("/", 1)[1]
    raw = (settings.serve_dir / "bars" / "daily" / name).read_bytes()
    packed = client.get(url, headers={"Accept-Encoding": "gzip, br"})
    assert packed.headers["content-encoding"] == "br" and packed.content == raw  # httpx 自動解壓
    assert int(packed.headers["content-length"]) == (settings.serve_dir / "bars" / "daily" / f"{name}.br").stat().st_size
    assert brotli.decompress((settings.serve_dir / "bars" / "daily" / f"{name}.br").read_bytes()) == raw
    for response in (packed, client.get(url, headers={"Accept-Encoding": "identity"})):
        assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert response.headers["vary"] == "Accept-Encoding"
        assert response.headers["content-type"] == "application/octet-stream"
        assert response.content == raw


@pytest.mark.parametrize("accept", ["gzip", "br;q=0", "", "brx"])
def test_identity_otherwise(client, accept):  # noqa: F811
    response = client.get(chunk_url(client), headers={"Accept-Encoding": accept})
    assert response.status_code == 200 and "content-encoding" not in response.headers


def test_head(client):  # noqa: F811
    response = client.head(chunk_url(client))
    assert response.status_code == 200 and response.content == b""


@pytest.mark.parametrize(
    "path",
    [
        "/serve/manifest.json",
        "/serve/symbols.json",
        "/serve/meta/2330.json",
        "/serve/bars/daily/..%2F..%2Fmanifest.json",
        "/serve/bars/daily/%2e%2e",
        "/serve/bars/manifest.json",
        "/serve/bars/daily/manifest.json",
    ],
)
def test_nothing_else_is_public(client, path):  # noqa: F811
    assert client.get(path).status_code == 404


def test_br_name_is_not_requestable_and_symlink_blocked(client, settings):  # noqa: F811
    url = chunk_url(client)
    assert client.get(f"{url}.br").status_code == 404
    link = settings.serve_dir / "bars" / "daily" / "2330.tail.ffffffffffffffff.kbr"
    link.symlink_to(settings.serve_dir / "manifest.json")
    assert client.get("/serve/bars/daily/2330.tail.ffffffffffffffff.kbr").status_code == 404


def test_not_mounted_outside_dev(settings):  # noqa: F811
    with make_client(settings) as plain:
        assert plain.get(chunk_url(plain)).status_code == 404
