"""回測 API：送出到取得結果、去重、欄位錯誤、分頁、取消與刪除、兩人隔離。計算由同一個測試直接執行一次服務。"""

from __future__ import annotations

import pytest
from service_support import CONTRACTS, portfolio, schema_errors, seeded, strategy
from server_support import clean_env, make_client, sign_in  # noqa: F401

from kstock.backtest.worker.service import Worker

BACKTESTS = "/api/v2/backtests"


@pytest.fixture
def settings(tmp_path, clean_env):  # noqa: F811
    return seeded(tmp_path)


@pytest.fixture
def client(settings):
    with make_client(settings) as test_client:
        yield test_client


def post(client, document: dict, status: int = 202) -> dict:
    response = client.post(BACKTESTS, json=document)
    assert response.status_code == status, response.text
    return response.json()


def test_catalog_is_the_contract_file(client):
    response = client.get("/api/v2/strategies")
    assert response.content == (CONTRACTS / "strategy_blocks.json").read_bytes()
    assert client.get("/api/v2/strategies", headers={"If-None-Match": response.headers["etag"]}).status_code == 304


def test_submit_compute_read(client, settings):
    created = post(client, portfolio(name="動能四檔"))
    assert schema_errors("api/backtest_job", created) == []
    assert (created["state"], created["queue_position"], created["name"]) == ("queued", 0, "動能四檔")
    assert created["spec"]["cost"]["min_commission_twd"] == 20.0, "回應帶補齊預設值後的設定"

    Worker(settings).run_once()
    url = f"{BACKTESTS}/{created['job_id']}"
    done = client.get(url).json()
    assert done["state"] == "done" and schema_errors("api/backtest_result", done["result"]) == []

    trades = client.get(f"{url}/trades").json()
    assert schema_errors("api/backtest_trades", trades) == []
    assert trades["total"] == done["result"]["orders"]["buy_orders"]
    page = client.get(f"{url}/trades", params={"offset": 2, "limit": 3}).json()
    assert page["items"] == trades["items"][2:5] and page["total"] == trades["total"]
    symbol = trades["items"][0]["symbol"]
    own = client.get(f"{url}/trades", params={"symbol": symbol}).json()
    assert own["items"] == [item for item in trades["items"] if item["symbol"] == symbol] and own["total"] == len(own["items"])

    again = post(client, portfolio(name="同樣的設定、換個名字"), 200)
    assert again["job_id"] == created["job_id"] and again["state"] == "done"
    listed = client.get(BACKTESTS).json()
    assert schema_errors("api/backtest_list", listed) == [] and listed["total"] == 1
    assert "全部普通股" in listed["items"][0]["label"] and listed["next_offset"] is None


@pytest.mark.parametrize(
    ("changes", "loc", "text"),
    [
        ({"universe": {"block": "symbols", "params": {"symbols": ["1101", "9999"]}}}, ["universe", "params", "symbols"], "9999"),
        ({"entry": {"block": "ema_cross", "params": {"fast": 20, "slow": 5}}}, ["entry", "params"], ""),
        ({"filters": [{"block": "inst_net_buy", "params": {}}], "execution": {"price": "same_close"}}, ["execution", "price"], "法人"),
        ({"period": {"start": "2021-01-01", "end": "2020-01-01"}}, ["period"], ""),
        ({"schema_version": 1}, ["schema_version"], ""),
    ],
)
def test_bad_settings_point_at_the_field(client, changes, loc, text):
    document = post(client, strategy(**changes), 422)
    assert schema_errors("api/error", document) == []
    assert any(item["loc"][1 : 1 + len(loc)] == loc and text in item["msg"] for item in document["detail"]), document
    assert client.get(BACKTESTS).json()["total"] == 0


def test_sixth_waiting_run_is_refused(client):
    for days in range(5, 10):
        post(client, strategy(exits=[{"block": "max_hold", "params": {"days": days}}]))
    refused = post(client, strategy(exits=[{"block": "max_hold", "params": {"days": 10}}]), 429)
    assert "5 件" in refused["detail"]
    page = client.get(BACKTESTS, params={"limit": 2}).json()
    assert (page["total"], page["next_offset"], len(page["items"])) == (5, 2, 2)


def test_rename_cancel_delete(client):
    url = f"{BACKTESTS}/{post(client, strategy())['job_id']}"
    assert client.patch(url, json={"name": "新名字", "pinned": True}).json()["name"] == "新名字"
    assert client.delete(url).status_code == 409
    assert client.post(f"{url}/cancel", json={}).json()["state"] == "cancelled"
    assert client.post(f"{url}/cancel", json={}).status_code == 409
    assert client.get(f"{url}/trades").json()["items"] == []
    assert client.delete(url).status_code == 204 and client.get(url).status_code == 404


def test_other_users_get_404(client, settings):
    url = f"{BACKTESTS}/{post(client, strategy())['job_id']}"
    client.cookies.clear()
    sign_in(client, settings, "guest", "member")
    assert client.get(BACKTESTS).json() == {"total": 0, "next_offset": None, "items": []}
    calls = [("GET", url, None), ("GET", f"{url}/trades", None), ("PATCH", url, {"name": "x"}), ("POST", f"{url}/cancel", {}), ("DELETE", url, None)]
    for method, path, body in calls:
        assert client.request(method, path, json=body).status_code == 404, (method, path)
