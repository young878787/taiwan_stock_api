"""POST /api/v2/indicators/compute：全歷史計算後裁切、缺價列、參數錯誤與輸入上限。"""

from __future__ import annotations

import polars as pl
import pytest
from server_support import (
    ALL_DATES,
    DATES_2026,
    NULL_PRICE_DATE,
    assert_contract,
    clean_env,  # noqa: F401
    client,  # noqa: F401
    daily_frame,
    make_client,
    settings,  # noqa: F401
)

from kstock import indicators

URL = "/api/v2/indicators/compute"


def request(*specs: dict, **changes) -> dict:
    return {"symbol": "2330", "indicators": list(specs) or [{"id": "sma", "params": {"n": 5}}], **changes}


def test_matches_library_and_skips_null_price_rows(client):  # noqa: F811
    specs = [
        {"id": "sma", "params": {"n": 5}},
        {"id": "macd", "params": {}},
        {"id": "kd", "params": {}},
        {"id": "vol_ma", "params": {"short": 2, "long": 3}},
    ]
    response = client.post(URL, json=request(*specs))
    assert response.status_code == 200
    assert_contract(response, "api/indicator_compute_response")
    document = response.json()
    assert document["date"] == [d.isoformat() for d in ALL_DATES] and document["adjust"] == "none"
    valid = daily_frame("2330").filter(pl.col("close").is_not_null())
    gap = ALL_DATES.index(NULL_PRICE_DATE)
    for spec, result in zip(specs, document["results"], strict=True):
        assert result["id"] == spec["id"]
        assert result["params"] == indicators.validate_params(spec["id"], spec["params"])
        expected = indicators.compute(spec["id"], valid, spec["params"])
        for name, series in expected.to_dict().items():
            values = result["outputs"][name]
            assert values[gap] is None
            assert values[:gap] + values[gap + 1 :] == series.to_list()


def test_slicing_does_not_affect_warmup(client):  # noqa: F811
    spec = {"id": "ema", "params": {"n": 20}}
    full = client.post(URL, json=request(spec)).json()
    part = client.post(URL, json=request(spec, start=DATES_2026[2].isoformat(), end=DATES_2026[4].isoformat())).json()
    first = full["date"].index(DATES_2026[2].isoformat())
    assert part["date"] == [d.isoformat() for d in DATES_2026[2:5]]
    assert part["results"][0]["outputs"]["value"] == full["results"][0]["outputs"]["value"][first : first + 3]
    assert None not in part["results"][0]["outputs"]["value"]


def test_same_indicator_twice(client):  # noqa: F811
    document = client.post(URL, json=request({"id": "sma", "params": {"n": 2}}, {"id": "sma", "params": {"n": 3}})).json()
    assert [r["params"]["n"] for r in document["results"]] == [2, 3]


def test_forward_adjust(client, settings):  # noqa: F811
    spec = {"id": "sma", "params": {"n": 1}}
    adjusted = client.post(URL, json=request(spec, adjust="forward")).json()
    bars = client.get("/api/v2/bars/2330?adjust=forward").json()["columns"]
    assert adjusted["adjust"] == "forward" and adjusted["results"][0]["outputs"]["value"] == bars["close"]
    with make_client(settings) as plain:
        response = plain.post(URL, json=request(spec, adjust="forward"))
    assert response.status_code == 503
    assert_contract(response, "api/error")


@pytest.mark.parametrize(
    ("spec", "loc"),
    [
        ({"id": "sma", "params": {"n": 501}}, ["body", "indicators", 1, "params", "n"]),
        ({"id": "sma", "params": {"nope": 1}}, ["body", "indicators", 1, "params", "nope"]),
        ({"id": "macd", "params": {"fast": 26, "slow": 12}}, ["body", "indicators", 1, "params", "fast"]),
        ({"id": "sar", "params": {}}, ["body", "indicators", 1, "id"]),
    ],
)
def test_param_error_points_at_the_parameter(client, spec, loc):  # noqa: F811
    response = client.post(URL, json=request({"id": "sma", "params": {}}, spec))
    assert response.status_code == 422
    assert_contract(response, "api/error")
    (detail,) = response.json()["detail"]
    assert detail["loc"] == loc and detail["msg"] and detail["type"] == "indicator_param"


@pytest.mark.parametrize(
    "body",
    [
        {"symbol": "2330"},
        {"symbol": "2330", "indicators": []},
        {"symbol": "2330", "indicators": [{"id": "sma", "params": {}}] * 21},
        {"symbol": "2330", "indicators": [{"id": "sma"}]},
        {"symbol": "x", "indicators": [{"id": "sma", "params": {}}]},
        request(extra=1),
        request(start="2026/01/01"),
        request(start="2026-02-01", end="2026-01-01"),
        request(adjust="backward"),
    ],
)
def test_bad_request_is_422(client, body):  # noqa: F811
    response = client.post(URL, json=body)
    assert response.status_code == 422
    assert_contract(response, "api/error")


def test_too_many_bars_is_422(client, monkeypatch):  # noqa: F811
    from kstock.server.routers import indicators as router

    monkeypatch.setattr(router, "MAX_INPUT_BARS", len(ALL_DATES) - 2)
    response = client.post(URL, json=request())
    assert response.status_code == 422 and "上限" in response.json()["detail"]
    monkeypatch.setattr(router, "MAX_INPUT_BARS", len(ALL_DATES) - 1)  # 缺價列不計
    assert client.post(URL, json=request()).status_code == 200
