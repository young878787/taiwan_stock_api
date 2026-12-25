"""登入、登出、改密碼、暫停登入、停用立即生效，以及資料庫停掉時的回應。"""

from __future__ import annotations

import json
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server_support import (  # noqa: E402
    assert_contract,
    clean_env,  # noqa: F401
    make_client,
    make_settings,
    sign_in,
)

from conftest import USER_PASSWORD, ensure_user  # noqa: E402

from kstock import db  # noqa: E402
from kstock.server.auth.throttle import LIMIT, WINDOW_S, LoginThrottle  # noqa: E402
from kstock.server.auth.watch import SessionWatch  # noqa: E402
from kstock.userstate import Accounts, passwords  # noqa: E402
from kstock.userstate.accounts import token_hash  # noqa: E402

LOGIN, LOGOUT, ME, PASSWORD = (f"/api/v2/auth/{name}" for name in ("login", "logout", "me", "password"))


@pytest.fixture
def settings(tmp_path, clean_env):  # noqa: F811
    return make_settings(tmp_path)


@pytest.fixture
def client(settings):
    ensure_user(settings)
    with make_client(settings, user=None) as test_client:
        yield test_client


def login(client, username: str = "owner", password: str = USER_PASSWORD):
    return client.post(LOGIN, json={"username": username, "password": password})


def test_login_sets_a_cookie_scripts_cannot_read(client):
    assert client.get(ME).status_code == 401
    response = login(client, " ＯＷＮＥＲ ")  # 不分大小寫與全半形
    assert response.status_code == 200 and response.json()["username"] == "owner"
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"].lower()
    for flag in ("httponly", "samesite=strict", "path=/"):
        assert flag in cookie
    assert "secure" not in cookie  # 本機是 http；加了瀏覽器就不送
    assert client.get(ME).json() == response.json()


def test_cookie_is_secure_over_https(client):
    client.base_url = "https://127.0.0.1:8443"
    assert "secure" in login(client).headers["set-cookie"].lower()


def test_wrong_password_unknown_user_and_disabled_look_the_same(client, settings):
    disabled = ensure_user(settings, "gone", "member")
    Accounts(settings).set_disabled(disabled.id, True)
    replies = [login(client, "owner", "nope"), login(client, "nobody"), login(client, "gone"), login(client, "a\0b")]
    assert {r.status_code for r in replies} == {401}
    assert len({r.json()["detail"] for r in replies}) == 1
    assert not client.cookies


def test_password_and_username_never_reach_the_logs(client, settings):
    login(client, "typed-my-password-here", "s3cret-password")
    login(client)
    text = "".join(path.read_text(encoding="utf-8") for path in settings.log_dir.rglob("*.jsonl"))
    assert "login_failed" in text and "login_succeeded" in text
    for secret in ("typed-my-password-here", "s3cret-password", USER_PASSWORD, client.cookies["kstock_session"]):
        assert secret not in text


def test_too_many_failures_pause_that_account_only(client, settings):
    ensure_user(settings, "family", "member")
    for _ in range(LIMIT):
        assert login(client, "owner", "nope").status_code == 401
    paused = login(client)
    assert paused.status_code == 429 and 0 < int(paused.headers["retry-after"]) <= WINDOW_S
    assert_contract(paused, "api/error")
    assert login(client, "family").status_code == 200


def test_throttle_counts_concurrent_attempts_and_expires():
    now = [0.0]
    throttle = LoginThrottle(lambda: now[0])
    assert [throttle.admit("a") for _ in range(LIMIT)] == [None] * LIMIT  # 結果還沒出來也算一次
    assert throttle.admit("a") == WINDOW_S and throttle.admit("b") is None
    now[0] = WINDOW_S
    assert throttle.admit("a") is None
    throttle.clear("a")
    assert [throttle.admit("a") for _ in range(LIMIT)] == [None] * LIMIT


def test_logout_only_ends_this_browser(client, settings):
    login(client)
    first = client.cookies["kstock_session"]
    second = sign_in(client, settings)
    client.cookies.set("kstock_session", first)
    response = client.post(LOGOUT, json={})
    assert response.status_code == 204 and "max-age=0" in response.headers["set-cookie"].lower()
    for token, status in ((first, 401), (second, 200)):
        client.cookies.clear()
        client.cookies.set("kstock_session", token)
        assert client.get(ME).status_code == status


def test_changing_password_signs_out_every_other_device(client, settings):
    other = sign_in(client, settings)
    client.cookies.clear()
    login(client)
    wrong = client.post(PASSWORD, json={"current_password": "nope", "new_password": "brand-new-pass"})
    assert wrong.status_code == 403
    changed = client.post(PASSWORD, json={"current_password": USER_PASSWORD, "new_password": "brand-new-pass"})
    assert changed.status_code == 200 and client.get(ME).status_code == 200
    client.cookies.clear()
    client.cookies.set("kstock_session", other)
    assert client.get(ME).status_code == 401
    client.cookies.clear()
    assert login(client).status_code == 401 and login(client, password="brand-new-pass").status_code == 200


def test_a_page_left_open_cannot_write_into_the_next_users_account(client, settings):
    """同一個瀏覽器換人登入：舊分頁標明自己是誰，和 Cookie 不同人就拒絕，不會寫進別人的帳號。"""
    ensure_user(settings, "second", "member")
    before = login(client).json()["user_id"]
    after = login(client, "second").json()["user_id"]
    path, body = "/api/v2/user/preferences/theme", {"value": "dark"}
    refused = client.put(path, json=body, headers={"X-Kstock-User": before})
    assert refused.status_code == 401 and "其他帳號" in refused.json()["detail"]
    assert client.get(path).json()["value"] is None
    assert client.put(path, json=body, headers={"X-Kstock-User": after}).status_code == 200


def test_disabling_takes_effect_on_the_next_request(client, settings):
    login(client)
    accounts = Accounts(settings)
    user = ensure_user(settings)
    accounts.set_disabled(user.id, True)
    assert client.get(ME).status_code == 401
    accounts.set_disabled(user.id, False)
    assert client.get(ME).status_code == 401, "停用時已登出，重新啟用後要重新登入"
    assert login(client).status_code == 200


def test_idle_sessions_expire_and_use_extends_them(client, settings, pg):
    login(client)
    digest = token_hash(client.cookies["kstock_session"])

    def age(days: float) -> None:
        with db.open_database(settings).connection() as conn:
            conn.execute(
                "UPDATE app.sessions SET last_used_at = now() - %(d)s, expires_at = now() + interval '30 days' - %(d)s "
                "WHERE token_hash = %(t)s",
                {"d": timedelta(days=days), "t": digest},
            )

    age(29)
    assert client.get(ME).status_code == 200  # 使用後重新計 30 天
    with db.open_database(settings).connection() as conn:
        row = conn.execute("SELECT expires_at > now() + interval '29 days' AS renewed FROM app.sessions").fetchone()
    assert row["renewed"]
    age(30.01)
    assert client.get(ME).status_code == 401


def test_open_stream_ends_when_the_account_is_disabled(client, settings):
    """停用來自另一個程序：巡查發現後要結束已開著的連線。"""
    login(client)
    hub, accounts = client.app.state.event_hub, Accounts(settings)
    watch = SessionWatch(accounts, hub, interval_s=0.02)

    def disable() -> None:
        while hub.subscribers == 0:
            threading.Event().wait(0.01)
        watch.check()
        assert hub.subscribers == 1  # 還有效：不動
        accounts.set_disabled(ensure_user(settings).id, True)
        watch.start()

    worker = threading.Thread(target=disable, daemon=True)
    worker.start()
    assert ": connected" in client.get("/api/v2/user/events").text  # 會結束才拿得到回應
    worker.join(5)
    watch.close()


def test_database_down_is_503_and_recovers(client, pg):
    login(client)
    pg.cluster.stop()
    try:
        for response in (client.get(ME), login(client)):
            assert response.status_code == 503, response.text
            assert_contract(response, "api/error")
            assert "資料庫" in response.json()["detail"]
    finally:
        pg.cluster.resume()
    assert client.get(ME).status_code == 200


def test_busy_hashing_is_503(client, monkeypatch):
    monkeypatch.setattr(passwords, "WAIT_S", 0.01)
    monkeypatch.setattr(passwords, "_slots", threading.BoundedSemaphore(1))
    with passwords._slots:
        assert login(client).status_code == 503


def test_stored_secrets_are_hashes(client, settings):
    login(client)
    with db.open_database(settings).connection() as conn:
        user = conn.execute("SELECT password_hash FROM app.users").fetchone()
        session = conn.execute("SELECT token_hash FROM app.sessions").fetchone()
    assert USER_PASSWORD not in user["password_hash"] and user["password_hash"].startswith("scrypt$")
    assert bytes(session["token_hash"]) == token_hash(client.cookies["kstock_session"])
    assert client.cookies["kstock_session"] not in json.dumps([str(v) for v in session.values()])
