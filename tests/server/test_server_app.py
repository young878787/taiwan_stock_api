"""啟動限制、認證、Host／Origin／Content-Type／大小限制、request_id、日誌與 500。"""

from __future__ import annotations

import json
import logging
import sys

import pytest
from server_support import (
    WATCHLIST_ID,
    assert_contract,
    clean_env,  # noqa: F401
    make_client,
    make_settings,
    settings,  # noqa: F401
    watchlist_doc,
)

from kstock.server import create_app
from kstock.userstate import UserStateStore

TOKEN = "s3cret-token-abc123"
_WL = f"/api/v2/user/watchlists/{WATCHLIST_ID}"


def auth(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def token_settings(settings):  # noqa: F811
    return make_settings(settings.data_dir.parent, api_token=TOKEN)


def events(settings, category: str = "api") -> list[dict]:  # noqa: F811
    files = sorted((settings.log_dir / category).glob("*.jsonl"))
    return [json.loads(line) for path in files for line in path.read_text(encoding="utf-8").splitlines()]


def test_create_app_touches_nothing_until_startup(tmp_path, clean_env):  # noqa: F811
    create_app(make_settings(tmp_path), host="127.0.0.1")
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.10", "example.lan", ""])
def test_non_loopback_requires_token(tmp_path, clean_env, host):  # noqa: F811
    with pytest.raises(ValueError, match="KSTOCK_API_TOKEN"):
        create_app(make_settings(tmp_path), host=host)
    create_app(make_settings(tmp_path, api_token=TOKEN), host=host)


@pytest.mark.parametrize("host", ["127.0.0.1", "127.8.8.8", "::1", "localhost", None])
def test_loopback_needs_no_token(tmp_path, clean_env, host):  # noqa: F811
    create_app(make_settings(tmp_path), host=host)


@pytest.mark.parametrize(
    "headers",
    [{}, auth("wrong"), {"Authorization": TOKEN}, {"Authorization": "Basic " + TOKEN}, auth(TOKEN + "x"),
     {"Authorization": b"Bearer \xe4\xb8\xad"}],
)
def test_bad_token_is_401(settings, headers):  # noqa: F811
    with make_client(token_settings(settings)) as client:
        response = client.get("/api/v2/symbols", headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert_contract(response, "api/error")


def test_token_grants_access_from_any_host(settings):  # noqa: F811
    """經 Caddy 反向代理時 Host 是對外網域；有 token 保護就不檢查 Host。"""
    with make_client(token_settings(settings), dev=True) as client:
        headers = {**auth(), "Host": "kstock.example.lan"}
        assert client.get("/api/v2/symbols", headers=headers).status_code == 200
        assert client.get("/metrics", headers=headers).status_code == 200
        lowercase = {"Authorization": f"bearer {TOKEN}"}
        assert client.get("/api/v2/symbols", headers=lowercase).status_code == 200


def test_token_compared_with_compare_digest(settings, monkeypatch):  # noqa: F811
    import secrets

    seen = []
    original = secrets.compare_digest
    monkeypatch.setattr(secrets, "compare_digest", lambda a, b: seen.append((a, b)) or original(a, b))
    with make_client(token_settings(settings)) as client:
        client.get("/api/v2/symbols", headers=auth())
    assert seen == [(TOKEN.encode(), TOKEN.encode())]


@pytest.mark.parametrize("host", ["127.0.0.1:8010", "localhost:5173", "[::1]:8010", "localhost", "127.0.0.1"])
def test_loopback_hosts_allowed_without_token(settings, host):  # noqa: F811
    with make_client(settings) as client:
        assert client.get("/api/v2/symbols", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8010", "localhost.evil.example", "192.168.1.5:8010"])
def test_dns_rebinding_host_rejected_without_token(settings, host):  # noqa: F811
    with make_client(settings) as client:
        response = client.get("/api/v2/user/watchlists", headers={"Host": host})
    assert response.status_code == 403
    assert_contract(response, "api/error")


@pytest.mark.parametrize("origin", ["http://evil.example", "http://127.0.0.1:9999", "null", "http://localhost:8010"])
def test_cross_origin_write_rejected(settings, origin):  # noqa: F811
    with make_client(settings) as client:
        response = client.put(_WL, json=watchlist_doc(name="x"), headers={"Origin": origin})
        assert response.status_code == 403
        assert client.delete(_WL, headers={"Origin": origin}).status_code == 403
        assert client.get(_WL).json()["name"] == "核心"


def test_same_origin_write_and_cross_origin_read(settings):  # noqa: F811
    with make_client(settings) as client:
        same = {"Origin": "http://127.0.0.1:8010"}
        assert client.put(_WL, json=watchlist_doc(name="x"), headers=same).status_code == 200
        # 讀取不擋，但不開 CORS，瀏覽器不會把內容交給別站
        response = client.get(_WL, headers={"Origin": "http://evil.example"})
        assert response.status_code == 200
        preflight = client.options(_WL, headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "PUT"})
    for reply in (response, preflight):
        assert not [name for name in reply.headers if name.startswith("access-control-")]


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", ""])
def test_write_requires_json_content_type(settings, content_type):  # noqa: F811
    headers = {"Content-Type": content_type} if content_type else {}
    with make_client(settings) as client:
        response = client.put(_WL, content=json.dumps(watchlist_doc()), headers=headers)
        assert response.status_code == 415
        assert_contract(response, "api/error")
        assert client.post("/api/v2/indicators/compute", content=b"{}", headers=headers).status_code == 415
        with_charset = {"Content-Type": "application/json; charset=utf-8"}
        assert client.put(_WL, content=json.dumps(watchlist_doc()), headers=with_charset).status_code == 200
        assert client.delete(_WL).status_code == 204


def test_body_over_one_mib_is_413(settings):  # noqa: F811
    limit = 1024 * 1024
    headers = {"Content-Type": "application/json"}
    with make_client(settings) as client:
        response = client.put(_WL, content=b" " * (limit + 1), headers=headers)
        assert response.status_code == 413
        assert_contract(response, "api/error")
        chunked = client.put(_WL, content=iter([b" " * limit, b" "]), headers=headers)
        assert chunked.status_code == 413
        body = json.dumps(watchlist_doc()).encode()
        padded = body + b" " * (limit - len(body))
        assert client.put(_WL, content=padded, headers=headers).status_code == 200
        assert client.put(_WL, content=iter([padded[:10], padded[10:]]), headers=headers).status_code == 200


def test_invalid_json_is_422(settings):  # noqa: F811
    headers = {"Content-Type": "application/json"}
    with make_client(settings) as client:
        response = client.put(_WL, content=b"{not json", headers=headers)
    assert response.status_code == 422
    assert_contract(response, "api/error")


def test_validation_error_does_not_echo_input(settings):  # noqa: F811
    with make_client(settings) as client:
        response = client.put(_WL, json=watchlist_doc(extra_field="SENSITIVE-VALUE"))
    assert response.status_code == 422
    assert "SENSITIVE-VALUE" not in response.text
    assert response.json()["detail"][0]["loc"] == ["body", "extra_field"]


@pytest.mark.parametrize("given", ["abc-123_X.y", "a" * 64])
def test_request_id_accepted(settings, given):  # noqa: F811
    with make_client(settings) as client:
        assert client.get("/api/v2/symbols", headers={"X-Request-ID": given}).headers["x-request-id"] == given


@pytest.mark.parametrize("given", ["a" * 65, "a b", "x;y", "../etc", "a/b"])
def test_request_id_replaced(settings, given):  # noqa: F811
    with make_client(settings) as client:
        returned = client.get("/api/v2/symbols", headers={"X-Request-ID": given}).headers["x-request-id"]
    assert returned != given and len(returned) == 32


def test_access_log_has_template_and_no_secrets(settings):  # noqa: F811
    with make_client(token_settings(settings)) as client:
        client.get("/api/v2/bars/2330?start=2026-01-02&token=query-secret", headers={**auth(), "X-Request-ID": "req-1"})
        client.get("/no/such/path-with-secret", headers=auth())
    records = [e for e in events(settings) if e["event"] == "request"]
    first, second = records
    assert first["request_id"] == "req-1"
    assert first["extra"] == {"method": "GET", "route": "/api/v2/bars/{symbol}", "status": 200}
    assert first["duration_ms"] > 0
    assert second["extra"]["route"] == "<unmatched>" and second["extra"]["status"] == 404
    text = "".join(path.read_text(encoding="utf-8") for path in settings.log_dir.rglob("*.jsonl"))
    for secret in (TOKEN, "query-secret", "Bearer", "path-with-secret"):
        assert secret not in text


def test_unhandled_exception_is_500_without_leak(settings, monkeypatch):  # noqa: F811
    def boom(*args, **kwargs):
        raise RuntimeError("內部路徑 /secret/place token=abcdef123456")

    with make_client(settings) as client:
        monkeypatch.setattr(UserStateStore, "list_watchlists", boom)
        response = client.get("/api/v2/user/watchlists", headers={"X-Request-ID": "req-500"})
    assert response.status_code == 500
    assert response.json() == {"detail": "內部錯誤", "request_id": "req-500"}
    assert response.headers["x-request-id"] == "req-500"
    assert_contract(response, "api/error")
    (error,) = [e for e in events(settings) if e["level"] == "ERROR"]
    assert error["request_id"] == "req-500" and error["error_type"] == "bug"
    assert "RuntimeError" in error["exc"] and "/secret/place" in error["exc"]
    assert "abcdef123456" not in json.dumps(error, ensure_ascii=False)
    access = [e for e in events(settings) if e["event"] == "request"]
    assert access[-1]["extra"]["status"] == 500


@pytest.mark.parametrize("name", ["uvicorn", "uvicorn.error", "uvicorn.asgi", "asyncio"])
def test_server_library_errors_go_to_jsonl_masked(settings, capsys, name):  # noqa: F811
    with make_client(token_settings(settings)):
        try:
            raise ConnectionError(f"Authorization: Bearer {TOKEN}")
        except ConnectionError:
            logging.getLogger(name).error("Exception in ASGI application %s", TOKEN, exc_info=sys.exc_info())
    (record,) = [e for e in events(settings) if e["event"] == "server_log"]
    assert record["level"] == "ERROR" and record["extra"]["source_logger"] == name
    assert "ConnectionError" in record["exc"] and record["error_type"] == "network"
    captured = capsys.readouterr()
    assert TOKEN not in json.dumps(record) + captured.out + captured.err
    assert not logging.getLogger(name).filters  # 關機後還原


def test_startup_interrupts_unfinished_runs(settings):  # noqa: F811
    store = UserStateStore(settings.app_db_path)
    examples = sorted((settings.contracts_dir / "examples" / "strategy_spec").glob("valid_*.json"))
    spec = json.loads(examples[0].read_text("utf-8"))
    run = store.create_backtest_run(spec, spec_hash="0" * 64)
    with make_client(settings):
        assert store.get_backtest_run(run.job_id).state == "failed"


def test_startup_failure_is_logged(settings, monkeypatch):  # noqa: F811
    def boom(self):
        raise RuntimeError("資料庫壞了")

    monkeypatch.setattr(UserStateStore, "fail_interrupted_runs", boom)
    with pytest.raises(RuntimeError), make_client(settings):
        pass
    assert [e for e in events(settings) if e["event"] == "startup_failed" and "資料庫壞了" in e["exc"]]


def test_unknown_path_and_method(settings):  # noqa: F811
    with make_client(settings) as client:
        missing = client.get("/api/v2/no-such-route")
        wrong = client.post("/api/v2/symbols", json={})
        slash = client.get("/api/v2/symbols/", follow_redirects=False)
        docs = client.get("/docs")
    assert [missing.status_code, wrong.status_code, slash.status_code, docs.status_code] == [404, 405, 404, 404]
    for response in (missing, wrong):
        assert_contract(response, "api/error")
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-content-type-options"] == "nosniff"


# ── CLI ──


def _record_runs(monkeypatch, cli, started: bool = True) -> list:
    servers = []

    def run(self) -> None:
        self.started = started
        servers.append(self)

    monkeypatch.setattr(cli.Server, "run", run)
    return servers


def test_main_runs_uvicorn_without_its_own_logging(monkeypatch, tmp_path, clean_env):  # noqa: F811
    from kstock.server import __main__ as cli

    servers = _record_runs(monkeypatch, cli)
    monkeypatch.setattr(cli, "settings", make_settings(tmp_path))
    cli.main(["--port", "8123", "--dev"])
    [config] = [server.config for server in servers]
    assert (config.host, config.port, config.log_config, config.access_log) == ("127.0.0.1", 8123, None, False)
    assert config.timeout_graceful_shutdown <= 10
    assert config.app.state.dev


def test_main_exits_nonzero_when_startup_fails(monkeypatch, tmp_path, clean_env):  # noqa: F811
    from kstock.server import __main__ as cli

    _record_runs(monkeypatch, cli, started=False)
    monkeypatch.setattr(cli, "settings", make_settings(tmp_path))
    with pytest.raises(SystemExit) as excinfo:
        cli.main([])
    assert excinfo.value.code == 3


def test_stop_signal_ends_open_event_streams(monkeypatch, tmp_path, clean_env):  # noqa: F811
    """SSE 不會自己結束：停止訊號要先關掉它，否則每次重啟都等滿上限並記一筆假錯誤。"""
    import signal

    from kstock.server import __main__ as cli

    servers = _record_runs(monkeypatch, cli)
    monkeypatch.setattr(cli, "settings", make_settings(tmp_path))
    cli.main([])
    [server] = servers
    server.handle_exit(signal.SIGTERM, None)
    assert server.should_exit and server.config.app.state.event_hub._closed


def test_main_refuses_public_bind_without_token(monkeypatch, tmp_path, clean_env, capsys):  # noqa: F811
    from kstock.server import __main__ as cli

    monkeypatch.setattr(cli, "settings", make_settings(tmp_path))
    monkeypatch.setattr(cli.Server, "run", lambda self: pytest.fail("不應啟動"))
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--host", "0.0.0.0"])
    assert excinfo.value.code == 2
    assert "KSTOCK_API_TOKEN" in capsys.readouterr().err
