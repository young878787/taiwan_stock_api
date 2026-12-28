"""系統端點與 /metrics：真實來源、替身、查詢參數。"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import pytest
from server_support import (
    TAIPEI,
    FakeSystemSource,
    assert_contract,
    clean_env,  # noqa: F401
    make_client,
    make_settings,
    settings,  # noqa: F401
    sign_in,
)

from kstock.daemon.runstore import RunStore
from kstock.obs import get_logger, log_event, run_context

BASE = "/api/v2/system"


@pytest.fixture
def wired(settings):  # noqa: F811
    source = FakeSystemSource()
    with make_client(settings, system_source=source) as client:
        yield client, source


def test_default_source_reads_collector_files(settings):  # noqa: F811
    """不注入替身：工作紀錄來自資料庫、日誌來自 JSONL，燈號由兩者算出。"""
    runs = RunStore(settings)
    run_id = runs.add("prices", date(2026, 12, 18), "schedule")
    runs.start(run_id)
    runs.finish(run_id, "failed", error_type="network", message="連線逾時")
    with make_client(settings) as client:
        with run_context(run_id=run_id, job="prices"):
            log_event(get_logger("ingest", "test"), "ERROR", "fetch_failed", "連線逾時", error_type="network")
        jobs = client.get(f"{BASE}/jobs?state=failed")
        logs = client.get(f"{BASE}/logs?run_id={run_id}")
        status = client.get(f"{BASE}/status")
        metrics = client.get("/metrics")
    assert_contract(jobs, "api/job_runs")
    assert [(r["run_id"], r["error_type"]) for r in jobs.json()["runs"]] == [(run_id, "network")]
    assert_contract(logs, "api/logs")
    assert "fetch_failed" in [e["event"] for e in logs.json()["events"]]
    assert_contract(status, "api/system_status")
    prices = next(j for j in status.json()["jobs"] if j["job"] == "prices")
    assert status.json()["overall"] == "red" and prices["last_state"] == "failed"
    assert 'job_last_failure{job="prices"}' in metrics.text


def test_default_source_on_empty_data_dir(tmp_path, clean_env):  # noqa: F811
    """首次啟動：採集服務沒跑過、沒有任何資料時要能回答，且不得顯示綠燈。"""
    with make_client(make_settings(tmp_path)) as client:
        status = client.get(f"{BASE}/status")
        jobs, logs = client.get(f"{BASE}/jobs"), client.get(f"{BASE}/logs?category=ingest")
        assert client.get("/metrics").status_code == 200
    assert_contract(status, "api/system_status")
    assert status.json()["overall"] == "red"
    assert jobs.json() == {"runs": []} and logs.json() == {"events": [], "truncated": False}


def test_alerts_come_from_the_database(settings):  # noqa: F811
    with make_client(settings) as client:
        response = client.get(f"{BASE}/alerts?open=true")
    assert_contract(response, "api/alerts")
    (alert,) = response.json()["alerts"]
    assert alert["rule"] == "job_failed" and alert["state"] == "open"


def test_alerts_open_filter(settings):  # noqa: F811
    from kstock.obs.alerts import AlertStore

    AlertStore(settings).resolve("job_failed", "margin:2026-12-17")
    with make_client(settings) as client:
        assert client.get(f"{BASE}/alerts?open=true").json() == {"alerts": []}
        assert [a["state"] for a in client.get(f"{BASE}/alerts").json()["alerts"]] == ["resolved"]


def test_status_is_evaluated_by_obs_health(wired):
    client, _ = wired
    response = client.get(f"{BASE}/status")
    assert_contract(response, "api/system_status")
    document = response.json()
    assert response.headers["cache-control"] == "no-store" and "etag" not in response.headers
    assert document["generated_at"] == "2026-12-21T09:15:00.000+08:00"
    assert document["overall"] == "red"  # margin／institutional 沒回報
    assert {"rule": "quality_mismatch", "light": "yellow", "detail": "次日校驗：官方更正 3 件"} in document["reasons"]


def test_jobs_filters_are_passed_through(wired):
    client, source = wired
    assert client.get(f"{BASE}/jobs").status_code == 200
    client.get(f"{BASE}/jobs?since=2026-12-01&state=failed&job=prices_final")
    client.get(f"{BASE}/jobs?since=2026-12-01T08:00:00%2B08:00")
    client.get(f"{BASE}/jobs?since=2026-12-01T08:00:00")
    filters = [f for name, f in source.calls if name == "job_runs"]
    assert filters[0] == {"since": None, "state": None, "job": None, "limit": 1000}
    assert filters[1] == {"since": date(2026, 12, 1), "state": "failed", "job": "prices_final", "limit": 1000}
    morning = datetime(2026, 12, 1, 8, tzinfo=TAIPEI)
    assert filters[2]["since"] == morning and filters[3]["since"] == morning


def test_logs_filters_are_passed_through(wired):
    client, source = wired
    source.truncated = True
    response = client.get(f"{BASE}/logs?run_id=r-1&job=prices&category=ingest&level=ERROR&since=2026-12-20&limit=5")
    assert response.json()["truncated"] is True
    client.get(f"{BASE}/logs")
    filters = [f for name, f in source.calls if name == "log_events"]
    assert filters[0] == {
        "run_id": "r-1",
        "job": "prices",
        "category": "ingest",
        "level": "ERROR",
        "since": date(2026, 12, 20),
        "limit": 5,
    }
    assert filters[1] == {"run_id": None, "job": None, "category": None, "level": None, "since": None, "limit": 200}


@pytest.mark.parametrize(
    "path",
    [
        "jobs?since=yesterday",
        "jobs?job=Prices",
        "jobs?state=done",
        "logs?category=nope",
        "logs?job=Prices",
        "logs?level=TRACE",
        "logs?limit=1001",
        "logs?run_id=a%27%20or%201",
        "logs?since=2026-99-01",
    ],
)
def test_bad_query_is_422(wired, path):
    client, source = wired
    response = client.get(f"{BASE}/{path}")
    assert response.status_code == 422
    assert_contract(response, "api/error")
    assert source.calls == []


def test_invalid_log_lines_are_dropped(wired):
    client, source = wired
    source.events.append({"ts": "2026-12-18 14:31", "level": "INFO", "msg": "壞行"})
    response = client.get(f"{BASE}/logs")
    assert response.status_code == 200 and len(response.json()["events"]) == 1
    assert_contract(response, "api/logs")


def test_metrics_request_and_snapshot_gauges(wired):
    client, _ = wired
    client.get("/api/v2/bars/2330")
    response = client.get("/metrics")
    assert response.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
    text = response.text
    assert 'api_requests_total{method="GET",route="/api/v2/bars/{symbol}",status="200"}' in text
    assert 'api_latency_p95_ms{route="/api/v2/bars/{symbol}"}' in text
    assert 'api_latency_ms_count{route="/api/v2/bars/{symbol}"}' in text
    assert "heartbeat_age_s 12.4" in text
    assert 'freshness_lag_days{table="daily"} 1' in text
    assert "quality_mismatch 3" in text and "disk_free_gb 182.5" in text
    assert 'job_last_success{job="prices"}' in text


def test_metrics_survives_broken_source(settings):  # noqa: F811
    class Broken(FakeSystemSource):
        def snapshot(self):
            raise OSError("讀取失敗")

    with make_client(settings, system_source=Broken()) as client:
        response = client.get("/metrics")
    assert response.status_code == 200 and "# TYPE api_requests_total counter" in response.text


# ── 同時到達的狀態查詢 ──


class Gated(FakeSystemSource):
    """快照停在半路，等測試放行；可指定失敗。"""

    def __init__(self) -> None:
        super().__init__()
        self.built = 0
        self.entered = threading.Event()
        self.release = threading.Event()
        self.broken = False

    def snapshot(self):
        self.built += 1
        self.entered.set()
        assert self.release.wait(5)
        if self.broken:
            raise OSError("讀取失敗")
        return super().snapshot()


def _overlap(settings, monkeypatch, source: Gated, check):  # noqa: F811
    """兩個帳號同時查狀態：第二個確定在等第一個的快照時才放行。"""
    waiting = threading.Event()
    with make_client(settings, system_source=source) as client:
        accounts, build = client.app.state.accounts, client.app.state.status_build
        cookies = [{"Cookie": f"kstock_session={sign_in(client, settings, name)}"} for name in ("owner", "second")]
        client.cookies.clear()
        seen: list[str] = []
        original = accounts.session_user
        monkeypatch.setattr(accounts, "session_user", lambda token: seen.append(token) or original(token))
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(client.get, f"{BASE}/status", headers=cookies[0])
            assert source.entered.wait(5)
            result = build._running.result
            build._running.result = lambda: waiting.set() or result(5)
            second = pool.submit(client.get, f"{BASE}/status", headers=cookies[1])
            assert waiting.wait(5)
            source.release.set()
            check(first, second)
        assert len(set(seen)) == 2  # 各自驗證登入
        assert source.built == 1
        source.broken = False
        assert client.get(f"{BASE}/status", headers=cookies[0]).status_code == 200
        assert source.built == 2  # 完成或失敗都不留結果


def test_overlapping_status_requests_share_one_snapshot(settings, monkeypatch):  # noqa: F811
    def check(first, second):
        answers = [first.result(5), second.result(5)]
        assert [a.status_code for a in answers] == [200, 200]
        assert all(a.headers["cache-control"] == "no-store" for a in answers)
        assert answers[0].json() == answers[1].json()

    _overlap(settings, monkeypatch, Gated(), check)


def test_a_failed_snapshot_is_not_kept(settings, monkeypatch):  # noqa: F811
    source = Gated()
    source.broken = True

    def check(first, second):
        for answer in (first, second):
            assert answer.result(5).status_code == 500

    _overlap(settings, monkeypatch, source, check)


def test_status_needs_a_login_even_while_a_snapshot_is_running(settings):  # noqa: F811
    source = Gated()
    with make_client(settings, system_source=source) as client:
        cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
        client.cookies.clear()
        with ThreadPoolExecutor(1) as pool:
            first = pool.submit(client.get, f"{BASE}/status", headers={"Cookie": cookie})
            assert source.entered.wait(5)
            assert client.get(f"{BASE}/status").status_code == 401
            source.release.set()
            assert first.result(5).status_code == 200
