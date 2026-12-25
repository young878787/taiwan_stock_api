"""最佳化的 API 與常駐服務：送出、欄位錯誤、去重、進度、取消、保留期查看次數、兩人隔離。"""

from __future__ import annotations

import sys
import threading

import pytest
from optimize_support import REPO, market, noise, request, schema_errors, weekdays
from portfolio_support import make_settings, seed_market

sys.path.insert(0, str(REPO / "tests/server"))

from server_support import clean_env, make_client, sign_in  # noqa: E402, F401

from kstock.backtest.worker.engine import Engine  # noqa: E402
from kstock.backtest.worker.service import Worker  # noqa: E402

DAYS = weekdays(261 * 8)
BACKTESTS, OPTIMIZATIONS = "/api/v2/backtests", "/api/v2/optimizations"
FAST, SLOW = {"path": "entry.fast", "values": [3, 5, 8]}, {"path": "entry.slow", "values": [5, 20, 40]}


@pytest.fixture
def settings(tmp_path, clean_env):  # noqa: F811
    settings = make_settings(tmp_path)
    seed_market(settings, market(DAYS, noise, symbols=2))
    return settings


@pytest.fixture
def client(settings):
    with make_client(settings) as test_client:
        yield test_client


def document(**changes) -> dict:
    return request(DAYS, [FAST, SLOW], **{"constraints": {"min_trades": 0}, **changes})


def post(client, body: dict, status: int = 202) -> dict:
    response = client.post(OPTIMIZATIONS, json=body)
    assert response.status_code == status, response.text
    return response.json()


def test_submit_compute_read(client, settings):
    created = post(client, document(base={"name": "找均線"}))
    assert schema_errors("api/backtest_job", created) == []
    assert (created["kind"], created["state"], created["name"]) == ("optimization", "queued", "找均線")
    Worker(settings).run_once()

    done = client.get(f"{BACKTESTS}/{created['job_id']}").json()
    assert done["state"] == "done" and schema_errors("api/backtest_job", done) == []
    assert schema_errors("api/optimize_result", done["result"]) == []
    assert (done["result"]["completed"], done["result"]["invalid"]) == (7, 2)
    assert post(client, document(base={"name": "只換名字"}), 200)["job_id"] == created["job_id"]

    listed = client.get(BACKTESTS).json()
    (item,) = listed["items"]
    assert schema_errors("api/backtest_list", listed) == [] and item["kind"] == "optimization"
    assert item["summary"]["trials"] == 7
    assert item["summary"]["total_return"] == done["result"]["best"]["holdout"]["total_return"]
    assert item["period"]["start"] == DAYS[0].isoformat() and "1101" in item["label"]
    assert client.get(f"{BACKTESTS}/{created['job_id']}/trades").json()["items"] == []

    rerun = client.post(BACKTESTS, json=done["result"]["best"]["spec"])
    assert rerun.status_code == 202, "最佳組合的設定可以直接送出回測"


@pytest.mark.parametrize(
    ("body", "loc"),
    [
        (document(base={"entry": {"block": "ema_cross", "params": {"fast": 30, "slow": 5}}}), ["base", "entry", "params", "fast"]),
        (document(base={"universe": {"block": "symbols", "params": {"symbols": ["9999"]}}}), ["base", "universe", "params", "symbols"]),
        ({**document(), "space": [{"path": "entry.nope", "values": [1, 2]}]}, ["space", 0, "path"]),
        ({**document(), "space": [FAST, FAST]}, []),
        ({**document(), "max_trials": 6000}, ["max_trials"]),
        ({**document(), "max_trials": 4}, ["space"]),
    ],
)
def test_bad_requests_point_at_the_field(client, body, loc):
    detail = post(client, body, 422)["detail"][0]
    assert detail["loc"][1 : 1 + len(loc)] == loc and detail["msg"]


def test_holdout_views_count_every_look_at_the_same_span(client, settings):
    worker = Worker(settings)

    def views(body: dict) -> int:
        job = post(client, body)
        worker.run_once()
        return client.get(f"{BACKTESTS}/{job['job_id']}").json()["result"]["holdout_views"]

    assert [views(document()), views(document(objective="calmar"))] == [1, 2]
    assert views(document(validation={"holdout_years": 1})) == 3, "保留期重疊也算看過"
    assert views(document(validation={"holdout_years": 0})) == 0
    other = {"universe": {"block": "symbols", "params": {"symbols": ["1102"]}}}
    assert views(document(base=other)) == 1, "不同的標的是不同的資料"
    sign_in(client, settings, "someone", "member")
    assert views(document()) == 1, "別人看過不算"


def test_cancelling_keeps_what_is_finished(client, settings):
    """取消後紀錄是 cancelled，但已完成的組合看得到，也可以再送一次。"""
    created = post(client, document())
    url = f"{BACKTESTS}/{created['job_id']}"
    engine = Engine(settings, workers=1)
    original = engine.execute

    def execute(kind, spec, progress, stop):
        def watched(done, total, label):
            progress(done, total, label)
            if done >= 2 and not stop.is_set():
                assert client.post(f"{url}/cancel", json={}).status_code == 202
                assert stop.wait(10)

        return original(kind, spec, watched, stop)

    engine.execute = execute
    runner = threading.Thread(target=Worker(settings, engine=engine, report_s=0.02).run_once, daemon=True)
    runner.start()
    runner.join(30)
    job = client.get(url).json()
    assert job["state"] == "cancelled" and schema_errors("api/backtest_job", job) == []
    assert job["result"]["partial"] and 2 <= job["result"]["completed"] + job["result"]["invalid"] < 9
    assert post(client, document())["job_id"] != created["job_id"]


def test_other_users_get_404(client, settings):
    job = post(client, document())
    sign_in(client, settings, "someone", "member")
    assert client.get(f"{BACKTESTS}/{job['job_id']}").status_code == 404
