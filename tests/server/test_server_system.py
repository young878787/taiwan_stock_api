"""系統端點與 /metrics：未接線的 503、假資料來源接線、查詢參數。"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from server_support import (
    TAIPEI,
    FakeSystemSource,
    assert_contract,
    clean_env,  # noqa: F401
    make_client,
    settings,  # noqa: F401
)

BASE = "/api/v2/system"


@pytest.fixture
def wired(settings):  # noqa: F811
    source = FakeSystemSource()
    with make_client(settings, system_source=source) as client:
        yield client, source


@pytest.mark.parametrize("name", ["status", "jobs", "logs"])
def test_unwired_source_is_503(settings, name):  # noqa: F811
    with make_client(settings) as client:
        response = client.get(f"{BASE}/{name}")
    assert response.status_code == 503 and "尚未接線" in response.json()["detail"]
    assert response.headers["cache-control"] == "no-store"
    assert_contract(response, "api/error")


def test_alerts_come_from_ops_db_even_unwired(settings):  # noqa: F811
    with make_client(settings) as client:
        response = client.get(f"{BASE}/alerts?open=true")
    assert_contract(response, "api/alerts")
    (alert,) = response.json()["alerts"]
    assert alert["rule"] == "job_failed" and alert["state"] == "open"


def test_alerts_open_filter_and_missing_db(settings):  # noqa: F811
    from kstock.obs.alerts import AlertStore

    AlertStore.from_settings(settings).resolve("job_failed", "margin:2026-12-17")
    with make_client(settings) as client:
        assert client.get(f"{BASE}/alerts?open=true").json() == {"alerts": []}
        assert [a["state"] for a in client.get(f"{BASE}/alerts").json()["alerts"]] == ["resolved"]
        for path in settings.run_dir.iterdir():
            path.unlink()
        assert client.get(f"{BASE}/alerts").json() == {"alerts": []}
        assert list(settings.run_dir.iterdir()) == []  # 唯讀：不建立資料庫


def test_status_is_evaluated_by_obs_health(wired):
    client, _ = wired
    response = client.get(f"{BASE}/status")
    assert_contract(response, "api/system_status")
    document = response.json()
    assert response.headers["cache-control"] == "no-store" and "etag" not in response.headers
    assert document["generated_at"] == "2026-12-21T09:15:00.000+08:00"
    assert document["overall"] == "red"  # margin／institutional 沒回報
    assert {"rule": "quality_mismatch", "light": "yellow", "detail": "跨來源不一致 3 件"} in document["reasons"]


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
    response = client.get(f"{BASE}/logs?run_id=r-1&category=ingest&level=ERROR&since=2026-12-20&limit=5")
    assert response.json()["truncated"] is True
    client.get(f"{BASE}/logs")
    filters = [f for name, f in source.calls if name == "log_events"]
    assert filters[0] == {
        "run_id": "r-1",
        "category": "ingest",
        "level": "ERROR",
        "since": date(2026, 12, 20),
        "limit": 5,
    }
    assert filters[1] == {"run_id": None, "category": None, "level": None, "since": None, "limit": 200}


@pytest.mark.parametrize(
    "path",
    [
        "jobs?since=yesterday",
        "jobs?job=Prices",
        "jobs?state=done",
        "logs?category=nope",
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


def test_metrics_without_source(settings):  # noqa: F811
    with make_client(settings) as client:
        response = client.get("/metrics")
    assert response.status_code == 200 and "heartbeat_age_s" not in response.text


def test_metrics_survives_broken_source(settings):  # noqa: F811
    class Broken(FakeSystemSource):
        def snapshot(self):
            raise OSError("ops.sqlite3 壞了")

    with make_client(settings, system_source=Broken()) as client:
        response = client.get("/metrics")
    assert response.status_code == 200 and "# TYPE api_requests_total counter" in response.text
