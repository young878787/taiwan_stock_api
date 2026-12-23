"""告警（D11）：(rule, key) 去重、恢復、webhook 送達失敗不影響主流程。"""

from __future__ import annotations

import io
import json
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from kstock.config.settings import PROJECT_ROOT, Settings
from kstock.obs import TAIPEI, setup_logging, shutdown_logging
from kstock.obs.alerts import AlertStore, WebhookError, http_sender
from kstock.obs.health import Reason

API = PROJECT_ROOT / "contracts" / "api"


def _alerts_validator() -> Draft202012Validator:
    docs = {n: json.loads((API / n).read_text(encoding="utf-8")) for n in ("alerts.schema.json", "common.schema.json")}
    registry = Registry().with_resources([(d["$id"], Resource.from_contents(d)) for d in docs.values()])
    return Draft202012Validator(
        docs["alerts.schema.json"], registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER
    )


class Env:
    def __init__(self, tmp_path, sender=None):
        self.now = datetime(2026, 12, 22, 16, 1, tzinfo=TAIPEI)
        self.sent: list[tuple[str, dict]] = []
        self.path = tmp_path / "run" / "ops.sqlite3"
        self.store = AlertStore(
            self.path,
            clock=lambda: self.now,
            sender=sender or (lambda url, payload: self.sent.append((url, payload))),
            webhook_url="https://hooks.example.test/topic-abc123",
        )

    def listed(self, **kwargs) -> list[dict]:
        alerts = self.store.list(**kwargs)
        _alerts_validator().validate({"alerts": alerts})
        return alerts


@pytest.fixture
def logs(tmp_path, monkeypatch):
    for name in ("KSTOCK_LOG_DIR", "KSTOCK_LOG_LEVEL", "KSTOCK_LOG_LEVELS"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(data_dir=tmp_path / "data")
    setup_logging(settings, clock=lambda: datetime(2026, 12, 22, 16, 1, tzinfo=TAIPEI), stream=io.StringIO())

    def read() -> list[dict]:
        path = settings.log_dir / "alert" / "alert-2026-12-22.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    yield read
    shutdown_logging()


def test_dedup_recover_and_reopen(tmp_path, logs):
    env = Env(tmp_path)
    assert env.store.raise_alert("freshness_lag", "daily", "red", "daily 落後 1 日", run_id="r-1") is True
    env.now += timedelta(minutes=5)
    assert env.store.raise_alert("freshness_lag", "daily", "red", "daily 落後 1 日") is False
    assert len(env.sent) == 1
    [alert] = env.listed()
    assert (alert["state"], alert["run_id"], alert["resolved_at"]) == ("open", "r-1", None)
    assert alert["first_at"] == "2026-12-22T16:01:00.000+08:00"
    assert alert["last_at"] == "2026-12-22T16:06:00.000+08:00"

    env.now += timedelta(minutes=5)
    assert env.store.resolve("freshness_lag", "daily") is True
    assert env.store.resolve("freshness_lag", "daily") is False
    assert len(env.sent) == 2 and "恢復" in env.sent[1][1]["text"]
    assert env.store.open_count() == 0

    assert env.store.raise_alert("freshness_lag", "daily", "red", "又落後") is True
    assert len(env.sent) == 3
    assert [a["state"] for a in env.listed()] == ["open", "resolved"]
    assert [a["state"] for a in env.listed(open_only=True)] == ["open"]
    assert [e["event"] for e in logs()] == ["alert_raised", "alert_resolved", "alert_raised"]


def test_escalation_to_red_notifies_again(tmp_path):
    env = Env(tmp_path)
    env.store.raise_alert("disk_low", "disk", "yellow", "剩 9 GB")
    assert env.store.raise_alert("disk_low", "disk", "red", "剩 1 GB") is True
    assert env.store.raise_alert("disk_low", "disk", "yellow", "剩 5 GB") is False
    assert len(env.sent) == 2
    [alert] = env.listed()
    assert (alert["light"], alert["message"]) == ("yellow", "剩 5 GB")


def test_webhook_failure_is_logged_not_raised(tmp_path, logs):
    def boom(url, payload):
        raise OSError(f"cannot reach {url}")

    env = Env(tmp_path, sender=boom)
    assert env.store.raise_alert("job_failed", "prices", "red", "prices 失敗") is True
    assert env.store.open_count() == 1
    failed = [e for e in logs() if e["event"] == "webhook_failed"]
    assert len(failed) == 1 and failed[0]["error_type"] == "network"
    assert "topic-abc123" not in json.dumps(logs())


def test_no_webhook_configured_sends_nothing(tmp_path):
    sent = []
    store = AlertStore(tmp_path / "ops.sqlite3", sender=lambda u, p: sent.append(u))
    assert store.raise_alert("job_failed", "prices", "red", "x") is True
    assert sent == []


def test_secrets_masked_in_store_and_payload(tmp_path):
    env = Env(tmp_path)
    env.store.raise_alert("job_failed", "prices", "red", "GET https://x.test/?token=tok-123456 失敗")
    assert "tok-123456" not in env.listed()[0]["message"]
    assert "tok-123456" not in json.dumps(env.sent[0][1])


@pytest.mark.parametrize(("rule", "light"), [("Bad Rule", "red"), ("ok_rule", "green")])
def test_invalid_rule_or_light_rejected(tmp_path, rule, light):
    with pytest.raises(ValueError):
        Env(tmp_path).store.raise_alert(rule, "k", light, "m")


def test_reconcile_raises_new_and_resolves_gone(tmp_path):
    env = Env(tmp_path)
    env.store.raise_alert("custom_rule", "k", "red", "不受 reconcile 管理")
    rules = ("job_failed", "disk_low")
    env.store.reconcile([Reason("job_failed", "red", "prices 失敗", key="prices")], rules=rules)
    env.store.reconcile([Reason("disk_low", "yellow", "剩 9 GB", key="disk")], rules=rules)
    open_rules = {(a["rule"], a["key"]) for a in env.listed(open_only=True)}
    assert open_rules == {("custom_rule", "k"), ("disk_low", "disk")}


def test_readonly_store(tmp_path):
    path = tmp_path / "run" / "ops.sqlite3"
    reader = AlertStore(path, readonly=True)
    assert reader.list() == [] and reader.open_count() == 0
    assert not path.exists()
    Env(tmp_path).store.raise_alert("job_failed", "prices", "red", "x")
    assert reader.open_count() == 1
    with pytest.raises(RuntimeError):
        reader.raise_alert("job_failed", "other", "red", "x")


def test_from_settings_uses_run_dir_and_webhook(tmp_path, monkeypatch):
    monkeypatch.delenv("KSTOCK_ALERT_WEBHOOK", raising=False)
    sent: list[str] = []
    settings = Settings(data_dir=tmp_path / "d", alert_webhook="https://hooks.example.test/from-settings-1")
    store = AlertStore.from_settings(settings, sender=lambda url, payload: sent.append(url))
    store.raise_alert("job_failed", "prices", "red", "x")
    assert store.path == tmp_path / "d" / "run" / "ops.sqlite3" and store.path.exists()
    assert sent == ["https://hooks.example.test/from-settings-1"]


def test_readonly_store_before_alert_table_exists(tmp_path):
    from kstock.obs import opsdb

    path = tmp_path / "ops.sqlite3"
    opsdb.connect(path).close()
    assert AlertStore(path, readonly=True).list() == []


def test_concurrent_raise_sends_once(tmp_path):
    env = Env(tmp_path)  # 資料庫尚未建立：連首次建檔與遷移的競爭一起測
    results: list[bool] = []
    threads = [
        threading.Thread(target=lambda: results.append(env.store.raise_alert("job_failed", "prices", "red", "x")))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == [False] * 7 + [True]
    assert len(env.sent) == 1


@pytest.fixture
def local_server():
    received: list[dict] = []
    status = {"code": 200}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append({"path": self.path, "headers": dict(self.headers), "body": json.loads(body)})
            self.send_response(status["code"])
            self.end_headers()

        def log_message(self, *args):
            return None

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/hook?x=1", received, status
    server.shutdown()
    server.server_close()
    thread.join(timeout=10)


def test_default_sender_posts_json_without_identity(local_server):
    url, received, status = local_server
    http_sender(url, {"text": "告警"})
    [request] = received
    assert request["path"] == "/hook?x=1"
    assert request["body"] == {"text": "告警"}
    assert request["headers"]["Content-Type"].startswith("application/json")
    assert not {"user-agent", "from"} & {k.lower() for k in request["headers"]}
    status["code"] = 500
    with pytest.raises(WebhookError):
        http_sender(url, {"text": "x"})


def test_default_sender_rejects_non_http_url():
    with pytest.raises(WebhookError):
        http_sender("file:///etc/passwd", {})
