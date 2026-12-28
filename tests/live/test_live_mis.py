"""MIS 解析與錯誤分類：以 2026-12-23 盤中錄製的回應回放。"""

from __future__ import annotations

import copy

import httpx
import pytest
from live_support import TAIPEI, at, recorded

from kstock.adapters.intraday.mis import MAX_BATCH, MisClient, parse
from kstock.obs import NetworkError, RateLimited, UpstreamSchemaChanged

SESSION = recorded("session-20261223.json")
CLOSE = recorded("close-20261223.json")
NOW = at("11:52:56").replace(tzinfo=TAIPEI)


def _row(payload: dict, symbol: str) -> dict:
    return next(r for r in payload["msgArray"] if r["c"] == symbol)


def _one(payload: dict, symbol: str):
    return next(s for s in parse(payload).snapshots if s.symbol == symbol)


def _client(test_settings, handler) -> MisClient:
    return MisClient(test_settings, httpx.Client(transport=httpx.MockTransport(handler), timeout=5))


def test_last_trade_is_used_when_the_price_field_is_a_dash():
    payload = SESSION[0]["payload"]
    row = _row(payload, "2330")
    assert row["z"] == "-" and row["trade"]["z"] == "2070.0000"
    quote = _one(payload, "2330")
    assert (quote.price, quote.price_time, quote.time) == (2070.0, at("11:50:15"), at("11:50:20"))
    assert (quote.open, quote.high, quote.low, quote.base) == (2125.0, 2135.0, 2060.0, 2145.0)
    assert quote.volume_shares == 14_042_000  # 張 → 股


def test_closing_snapshot_keeps_the_auction_time_not_the_after_hours_one():
    row = _row(CLOSE, "2330")
    assert row["%"] == "14:30:00"  # 盤後定價的時間
    quote = _one(CLOSE, "2330")
    assert (quote.time, quote.price_time, quote.price) == (at("13:30:00"), at("13:30:00"), 2065.0)


def test_generation_time_is_optional():
    assert parse(CLOSE).generated_at == at("15:46:45")
    for query_time in (None, {}, {"sysDate": "20261223"}, {"sysDate": "-", "sysTime": "-"}, "x"):
        assert parse(CLOSE | {"queryTime": query_time}).generated_at is None


def test_trial_match_and_previous_day_trade_are_not_prices():
    payload = copy.deepcopy(SESSION[0]["payload"])
    _row(payload, "2330")["ts"] = "1"
    _row(payload, "2317")["v"] = "-"  # 開盤前還沒有量，trade 是前一日的
    for symbol in ("2330", "2317"):
        assert _one(payload, symbol).price is None
    assert _one(payload, "2317").volume_shares == 0
    later = copy.deepcopy(SESSION[0]["payload"])
    _row(later, "2330")["trade"]["t"] = "13:30:00"  # 晚於快照時刻
    assert _one(later, "2330").price is None


def test_foreign_currency_etf_lot_is_100_units():
    payload = copy.deepcopy(SESSION[0]["payload"])
    _row(payload, "2330")["c"] = "00625K"
    assert _one(payload, "00625K").volume_shares == 1_404_200


def test_unknown_codes_are_skipped():
    payload = {**SESSION[0]["payload"], "msgArray": [{"tv": "-", "s": "-", "c": "", "z": "-"}]}
    assert parse(payload).snapshots == ()


@pytest.mark.parametrize("payload", [[], {}, {"rtcode": "9999", "msgArray": []}, {"rtcode": "0000"}])
def test_non_quote_payload_is_rejected(payload):
    with pytest.raises(UpstreamSchemaChanged):
        parse(payload)


def test_missing_field_is_a_schema_change():
    payload = copy.deepcopy(SESSION[0]["payload"])
    del _row(payload, "2330")["t"]
    with pytest.raises(UpstreamSchemaChanged, match="KeyError"):
        parse(payload)


def test_request_joins_prefixed_codes(test_settings):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return httpx.Response(200, json=SESSION[0]["payload"])

    reply = _client(test_settings, handler).fetch([("2330", "TSE"), ("8299", "OTC")], NOW)
    assert seen[0].host == "mis.twse.com.tw" and seen[0].params["ex_ch"] == "tse_2330.tw|otc_8299.tw"
    assert reply.min_interval_s == 5.0 and {s.symbol for s in reply.snapshots} >= {"2330", "2317"}


def test_batch_size_is_limited(test_settings):
    client = _client(test_settings, lambda request: httpx.Response(200))
    for targets in ([], [("2330", "TSE")] * (MAX_BATCH + 1)):
        with pytest.raises(ValueError, match="一批"):
            client.fetch(targets, NOW)


def _timeout(request):
    raise httpx.ReadTimeout("slow", request=request)


@pytest.mark.parametrize(
    ("handler", "error"),
    [
        (_timeout, NetworkError),
        (lambda r: httpx.Response(200, content=b"\r\n" * 10), UpstreamSchemaChanged),  # 實際遇過的空白回應
        (lambda r: httpx.Response(200, content=b"<html></html>"), RateLimited),
        (lambda r: httpx.Response(429), RateLimited),
        (lambda r: httpx.Response(502), NetworkError),
    ],
)
def test_failures_are_classified(test_settings, handler, error):
    with pytest.raises(error):
        _client(test_settings, handler).fetch([("2330", "TSE")], NOW)
