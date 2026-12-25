"""回測 API：strategies、POST backtests、GET 工作狀態（實際啟動 app 與工作子程序）。

放在 tests/backtest/ 是因為 tests/server/ 已達單一目錄的檔數上限。
"""

from __future__ import annotations

import sys
import time
from datetime import date

import pytest
from backtest_support import REPO, make_settings, seed_daily, seed_instrument, spec_of, wave, weekdays
from queue_tasks import sleep_task

sys.path.insert(0, str(REPO / "tests" / "server"))
from server_support import clean_env, make_client, schema_errors, sign_in, user_store  # noqa: E402, F401

from kstock.backtest import run_strategy  # noqa: E402
from kstock.backtest.jobs import BacktestQueue, QueueFull  # noqa: E402
from kstock.backtest.templates import TEMPLATES  # noqa: E402

DAYS = weekdays(date(2024, 1, 2), 80)
STRATEGIES = "/api/v2/strategies"
BACKTESTS = "/api/v2/backtests"
UNKNOWN_ID = "99999999-9999-4999-8999-999999999999"


@pytest.fixture
def settings(tmp_path, clean_env):  # noqa: F811
    settings = make_settings(tmp_path)
    seed_daily(settings, "2330", DAYS, wave(len(DAYS)))
    seed_instrument(settings, "2330", "半導體業")
    return settings


@pytest.fixture
def client(settings):
    with make_client(settings) as test_client:
        yield test_client


def body(**changes) -> dict:
    spec = spec_of("ema_cross", {"fast": 3, "slow": 8}, DAYS)
    return {**spec.to_contract(), **changes}


def wait(client, job_id: str, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        response = client.get(f"{BACKTESTS}/{job_id}")
        assert response.status_code == 200, response.text
        assert schema_errors("api/backtest_job_v1", response.json()) == []
        if response.json()["state"] in ("done", "failed"):
            return response.json()
        assert time.monotonic() < deadline, response.json()
        time.sleep(0.02)


def test_strategies_describes_every_template(client, settings):
    response = client.get(STRATEGIES)
    assert response.status_code == 200
    document = response.json()
    assert schema_errors("api/strategies_v1", document) == []
    assert [t["id"] for t in document["templates"]] == list(TEMPLATES)
    for item in document["templates"]:
        template = TEMPLATES[item["id"]]
        assert item["params_schema"] == template.params_schema(settings.contracts_dir)
        assert item["title"] and item["description"]
    by_id = {t["id"]: t["params_schema"] for t in document["templates"]}
    assert by_id["ema_cross"]["x-constraints"] == [["fast", "<", "slow"]]
    assert client.get(STRATEGIES, headers={"If-None-Match": response.headers["etag"]}).status_code == 304


def test_submit_then_poll_returns_the_same_result_as_a_direct_run(client, settings):
    response = client.post(BACKTESTS, json=body(), headers={"X-Request-ID": "req-backtest-1"})
    assert response.status_code == 202, response.text
    assert response.headers["cache-control"] == "no-store"
    created = response.json()
    assert schema_errors("api/backtest_job_v1", created) == []
    assert (created["state"], created["result"], created["request_id"]) == ("queued", None, "req-backtest-1")

    job = wait(client, created["job_id"])
    assert job["state"] == "done", job["error"]
    assert job["result"] == run_strategy(spec_of("ema_cross", {"fast": 3, "slow": 8}, DAYS), settings)
    assert client.get(f"{BACKTESTS}/{created['job_id']}").headers["cache-control"] == "no-store"


def test_job_that_cannot_run_reports_a_readable_error(client):
    response = client.post(BACKTESTS, json=body(start=DAYS[-1].isoformat()))
    job = wait(client, response.json()["job_id"])
    assert (job["state"], job["result"]) == ("failed", None)
    assert job["error"]["error_type"] == "no_data"
    assert "不足 2 天" in job["error"]["message"]


@pytest.mark.parametrize(
    ("changes", "loc"),
    [
        ({"params": {"fast": 8, "slow": 8}}, ["body", "params", "fast"]),
        ({"start": "2024-03-01", "end": "2024-02-01"}, ["body", "end"]),
        ({"start": "2007-12-31"}, ["body", "start"]),
        ({"params": {"fast": 0, "slow": 8}}, ["body", "fast"]),
        ({"template": "nope"}, ["body", "template"]),
        ({"extra": 1}, ["body", "extra"]),
    ],
)
def test_invalid_spec_is_rejected_before_queueing(client, settings, changes, loc):
    response = client.post(BACKTESTS, json=body(**changes))
    assert response.status_code == 422, response.text
    assert schema_errors("api/error", response.json()) == []
    assert response.json()["detail"][0]["loc"] == loc
    assert user_store(settings).list_backtest_runs() == []


def test_unknown_symbol_is_404(client):
    response = client.post(BACKTESTS, json=body(symbol="9999"))
    assert response.status_code == 404
    assert "9999" in response.json()["detail"]


def test_without_daily_data_is_503(tmp_path, clean_env):  # noqa: F811
    with make_client(make_settings(tmp_path)) as client:
        assert client.post(BACKTESTS, json=body()).status_code == 503


def test_full_queue_is_429(client, settings):
    client.app.state.backtest_queue.close()
    client.app.state.backtest_queue = BacktestQueue(settings, capacity=1, task=sleep_task)
    assert client.post(BACKTESTS, json=body(initial_capital_twd=60.0)).status_code == 202
    response = client.post(BACKTESTS, json=body())
    assert response.status_code == 429, response.text
    assert schema_errors("api/error", response.json()) == []
    assert "上限" in response.json()["detail"]
    client.app.state.backtest_queue.close()


def test_job_lookup_errors(client):
    assert client.get(f"{BACKTESTS}/{UNKNOWN_ID}").status_code == 404
    assert client.get(f"{BACKTESTS}/not-a-uuid").status_code == 422


def test_other_users_cannot_see_the_job(client, settings):
    job_id = client.post(BACKTESTS, json=body()).json()["job_id"]
    sign_in(client, settings, "family", "member")
    assert client.get(f"{BACKTESTS}/{job_id}").status_code == 404


def test_shutdown_closes_the_queue_and_restart_fails_interrupted_jobs(settings):
    with make_client(settings) as client:
        queue = client.app.state.backtest_queue
        queue.close()
        client.app.state.backtest_queue = BacktestQueue(settings, task=sleep_task)
        job_id = client.post(BACKTESTS, json=body(initial_capital_twd=60.0)).json()["job_id"]
        started = time.monotonic()
    assert time.monotonic() - started < 10.0
    with pytest.raises(QueueFull):
        client.app.state.backtest_queue.submit(
            user_store(settings), spec_of("ema_cross", {"fast": 3, "slow": 8}, DAYS), data_version=None, request_id=None
        )
    with make_client(settings) as client:
        job = client.get(f"{BACKTESTS}/{job_id}").json()
    assert (job["state"], job["error"]["error_type"]) == ("failed", "bug")
