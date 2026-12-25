"""每個路由都要有 Schema 驗證案例（成功與錯誤），並一律受登入（401）與管理者權限（403）保護。"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import pytest
from fastapi.routing import iter_route_contexts
from conftest import USER_PASSWORD
from server_support import (
    ITEM_ID,
    LAYOUT_ID,
    WATCHLIST_ID,
    assert_contract,
    chunk_url,
    clean_env,  # noqa: F401  （fixture）
    client,  # noqa: F401
    drawing_doc,
    layout_doc,
    make_settings,
    seed_market_cap,
    settings,  # noqa: F401
    sign_in,
    user_store,
    watchlist_doc,
)

from kstock.backtest.blocks.check import resolve
from kstock.db import open_database
from kstock.server import create_app
from kstock.userstate.backtests.spec import StrategySpecV2


@dataclass(frozen=True)
class Case:
    method: str
    route: str
    path: str
    status: int
    check: str | None = "api/error"
    body: object = None


def _case(method, route, status, check="api/error", *, path=None, body=None) -> Case:
    return Case(method, route, path or route, status, check, body)


_UNKNOWN_ID = "99999999-9999-4999-8999-999999999999"
_SYMBOLS = "/api/v2/symbols"
_META = "/api/v2/symbols/{symbol}/meta"
_BARS = "/api/v2/bars/{symbol}"
_INTRADAY = "/api/v2/bars/{symbol}/intraday"
_LIVE = "/api/v2/live/quotes"
_FOCUS = "/api/v2/live/focus"
_CHIPS = "/api/v2/chips/{symbol}"
_QUOTES = "/api/v2/quotes"
_CATALOG = "/api/v2/indicators"
_COMPUTE = "/api/v2/indicators/compute"
_STRATEGIES = "/api/v2/strategies"
_BACKTESTS = "/api/v2/backtests"
_BACKTEST = "/api/v2/backtests/{job_id}"
_BACKTEST_TRADES = "/api/v2/backtests/{job_id}/trades"
_BACKTEST_CANCEL = "/api/v2/backtests/{job_id}/cancel"
_OPTIMIZATIONS = "/api/v2/optimizations"
_REPORTS = "/api/v2/research/reports"
_REPORT = "/api/v2/research/reports/{name}"
_TRADES = "/api/v2/research/reports/{name}/trades/{file}"
_WATCHLISTS = "/api/v2/user/watchlists"
_WATCHLIST = "/api/v2/user/watchlists/{watchlist_id}"
_LAYOUTS = "/api/v2/user/layouts"
_LAYOUT = "/api/v2/user/layouts/{layout_id}"
_DRAWINGS = "/api/v2/user/drawings/{symbol}"
_OPS = "/api/v2/user/drawings/{symbol}/ops"
_EVENTS = "/api/v2/user/events"
_SYSTEM = "/api/v2/system"
_SERVE = "/serve/bars/daily/{name}"
_MARKET_CAP = "/api/v2/universe/market-cap"
_QUERY_BARS = "/api/v2/query/bars"
_QUERY_CHIPS = "/api/v2/query/chips"
_LOGIN = "/api/v2/auth/login"
_LOGOUT = "/api/v2/auth/logout"
_ME = "/api/v2/auth/me"
_PASSWORD = "/api/v2/auth/password"
_PREFERENCE = "/api/v2/user/preferences/{key}"
ADMIN_ROUTES = {f"{_SYSTEM}/jobs", f"{_SYSTEM}/alerts", f"{_SYSTEM}/logs", "/metrics"}

_WL = f"/api/v2/user/watchlists/{WATCHLIST_ID}"
_LO = f"/api/v2/user/layouts/{LAYOUT_ID}"
_DR = "/api/v2/user/drawings/2330"
_CLIENT = "aaaaaaaa-0000-4000-8000-000000000001"
_OP = {"op_id": "bbbbbbbb-0000-4000-8000-000000000001", "type": "delete", "id": ITEM_ID, "base_rev": 1}
_REQUEST = {"symbol": "2330", "indicators": [{"id": "sma", "params": {"n": 5}}]}
_JOB_ID = "44444444-4444-4444-8444-444444444444"
_JOB = f"/api/v2/backtests/{_JOB_ID}"
_SPEC = {
    "schema_version": 2,
    "universe": {"block": "symbols", "params": {"symbols": ["2330"]}},
    "period": {"start": "2026-01-02", "end": "2026-02-12"},
    "entry": {"block": "breakout", "params": {"entry_n": 5, "exit_n": 3}},
    "exits": [{"block": "signal_off", "params": {}}],
}
_UNKNOWN_SYMBOL = {**_SPEC, "universe": {"block": "symbols", "params": {"symbols": ["9999"]}}}
_BAD_BLOCK = {**_SPEC, "entry": {"block": "breakout", "params": {"entry_n": 0}}}
_SEARCH = {
    "schema_version": 1,
    "base": {**_SPEC, "period": {"start": "2020-01-02", "end": "2026-02-12"}},
    "space": [{"path": "entry.entry_n", "values": [5, 10, 20]}],
}
_BAD_SEARCH = {**_SEARCH, "space": [{"path": "entry.nope", "values": [5, 10]}]}

CASES = [
    _case("POST", _LOGIN, 200, "api/auth_user", body={"username": "OWNER", "password": USER_PASSWORD}),
    _case("POST", _LOGIN, 401, body={"username": "owner", "password": "wrong"}),
    _case("POST", _LOGIN, 422, body={"username": "owner"}),
    _case("GET", _ME, 200, "api/auth_user"),
    _case("POST", _LOGOUT, 204, "empty", body={}),
    _case("POST", _LOGOUT, 415),
    _case("POST", _PASSWORD, 200, "api/auth_user", body={"current_password": USER_PASSWORD, "new_password": "another-pass"}),
    _case("POST", _PASSWORD, 403, body={"current_password": "wrong", "new_password": "another-pass"}),
    _case("POST", _PASSWORD, 422, body={"current_password": USER_PASSWORD, "new_password": "short"}),
    _case("GET", _PREFERENCE, 200, "api/preference", path="/api/v2/user/preferences/theme"),
    _case("GET", _PREFERENCE, 422, path="/api/v2/user/preferences/nope"),
    _case("PUT", _PREFERENCE, 200, "api/preference", path="/api/v2/user/preferences/theme", body={"value": "light"}),
    _case("PUT", _PREFERENCE, 422, path="/api/v2/user/preferences/theme", body={"value": None}),
    _case("GET", _SYMBOLS, 200, "api/symbol_list"),
    _case("GET", _META, 200, "api/symbol_meta", path="/api/v2/symbols/2330/meta"),
    _case("GET", _META, 404, path="/api/v2/symbols/9999/meta"),
    _case("GET", _META, 422, path="/api/v2/symbols/abc/meta"),
    _case("GET", _BARS, 200, "api/bars_json", path="/api/v2/bars/2330"),
    _case("GET", _BARS, 200, "api/bars_json", path="/api/v2/bars/2330?adjust=forward"),
    _case("GET", _BARS, 200, "kbr", path="/api/v2/bars/2330?format=kbr"),
    _case("GET", _BARS, 404, path="/api/v2/bars/9999"),
    _case("GET", _BARS, 422, path="/api/v2/bars/2330?start=2026-02-01&end=2026-01-01"),
    _case("GET", _INTRADAY, 200, "api/bars_intraday", path="/api/v2/bars/2330/intraday"),
    _case("GET", _INTRADAY, 404, path="/api/v2/bars/9999/intraday"),
    _case("GET", _INTRADAY, 422, path="/api/v2/bars/2330/intraday?start=2026-02-01&end=2026-01-01"),
    _case("GET", _LIVE, 200, "api/live_quotes", path=f"{_LIVE}?symbols=2330"),
    _case("GET", _LIVE, 422),
    _case("POST", _FOCUS, 200, "api/live_quotes", body={"client_id": _CLIENT, "symbol": "2330"}),
    _case("POST", _FOCUS, 422, body={"client_id": _CLIENT, "symbol": "t00"}),
    _case("GET", _CHIPS, 200, "api/chips_json", path="/api/v2/chips/2330?kind=institutional"),
    _case("GET", _CHIPS, 200, "api/chips_json", path="/api/v2/chips/2330?kind=margin"),
    _case("GET", _CHIPS, 404, path="/api/v2/chips/9999?kind=margin"),
    _case("GET", _CHIPS, 422, path="/api/v2/chips/2330?kind=broker"),
    _case("GET", _QUOTES, 200, "api/quotes", path=f"{_QUOTES}?symbols=2330,9999"),
    _case("GET", _QUOTES, 422),
    _case("GET", _QUOTES, 422, path=f"{_QUOTES}?symbols=2330,abc"),
    _case("GET", _MARKET_CAP, 200, "api/market_cap"),
    _case("GET", _MARKET_CAP, 404, path=f"{_MARKET_CAP}?date=2026-01-02"),
    _case("GET", _MARKET_CAP, 422, path=f"{_MARKET_CAP}?limit=501"),
    _case("GET", _MARKET_CAP, 503, path=f"{_MARKET_CAP}?market=TSE"),  # 尚無發行股數
    _case("GET", _CATALOG, 200, "indicators"),
    _case("POST", _COMPUTE, 200, "api/indicator_compute_response", body=_REQUEST),
    _case("POST", _COMPUTE, 404, body={**_REQUEST, "symbol": "9999"}),
    _case("POST", _COMPUTE, 422, body={**_REQUEST, "indicators": [{"id": "sma", "params": {"n": 0}}]}),
    _case("GET", _STRATEGIES, 200, "api/strategies"),
    _case("POST", _BACKTESTS, 202, "api/backtest_job", body=_SPEC),
    _case("POST", _BACKTESTS, 422, body=_UNKNOWN_SYMBOL),
    _case("POST", _BACKTESTS, 422, body=_BAD_BLOCK),
    _case("POST", _OPTIMIZATIONS, 202, "api/backtest_job", body=_SEARCH),
    _case("POST", _OPTIMIZATIONS, 422, body=_BAD_SEARCH),
    _case("GET", _BACKTESTS, 200, "api/backtest_list"),
    _case("GET", _BACKTESTS, 422, path=f"{_BACKTESTS}?limit=101"),
    _case("GET", _BACKTEST, 200, "api/backtest_job", path=_JOB),
    _case("GET", _BACKTEST, 404, path=f"{_BACKTESTS}/{_UNKNOWN_ID}"),
    _case("GET", _BACKTEST, 422, path=f"{_BACKTESTS}/not-a-uuid"),
    _case("PATCH", _BACKTEST, 200, "api/backtest_job", path=_JOB, body={"pinned": True}),
    _case("PATCH", _BACKTEST, 404, path=f"{_BACKTESTS}/{_UNKNOWN_ID}", body={"pinned": True}),
    _case("PATCH", _BACKTEST, 422, path=_JOB, body={}),
    _case("GET", _BACKTEST_TRADES, 200, "api/backtest_trades", path=f"{_JOB}/trades"),
    _case("GET", _BACKTEST_TRADES, 404, path=f"{_BACKTESTS}/{_UNKNOWN_ID}/trades"),
    _case("POST", _BACKTEST_CANCEL, 202, "api/backtest_job", path=f"{_JOB}/cancel", body={}),
    _case("POST", _BACKTEST_CANCEL, 404, path=f"{_BACKTESTS}/{_UNKNOWN_ID}/cancel", body={}),
    _case("DELETE", _BACKTEST, 204, "empty", path=_JOB),
    _case("DELETE", _BACKTEST, 404, path=f"{_BACKTESTS}/{_UNKNOWN_ID}"),
    _case("GET", _REPORTS, 200, "api/research_reports"),
    _case("GET", _REPORT, 200, "api/research_report", path=f"{_REPORTS}/backtest_report.md"),
    _case("GET", _REPORT, 404, path=f"{_REPORTS}/nope.md"),
    _case("GET", _TRADES, 200, "csv", path=f"{_REPORTS}/backtest_report.md/trades/trades_alpha_5d.csv"),
    _case("GET", _TRADES, 404, path=f"{_REPORTS}/backtest_report.md/trades/oos_trades_alpha_5d.csv"),
    _case("GET", _WATCHLISTS, 200, "api/watchlist_list"),
    _case("GET", _WATCHLIST, 200, "api/watchlist", path=_WL),
    _case("GET", _WATCHLIST, 404, path=f"{_WATCHLISTS}/{_UNKNOWN_ID}"),
    _case("PUT", _WATCHLIST, 200, "api/watchlist", path=_WL, body=watchlist_doc(name="改名")),
    _case("PUT", _WATCHLIST, 422, path=f"{_WATCHLISTS}/{_UNKNOWN_ID}", body=watchlist_doc()),
    _case("DELETE", _WATCHLIST, 204, "empty", path=_WL),
    _case("DELETE", _WATCHLIST, 404, path=f"{_WATCHLISTS}/{_UNKNOWN_ID}"),
    _case("GET", _LAYOUTS, 200, "api/layout_list"),
    _case("GET", _LAYOUT, 200, "api/layout", path=_LO),
    _case("GET", _LAYOUT, 404, path=f"{_LAYOUTS}/{_UNKNOWN_ID}"),
    _case("PUT", _LAYOUT, 200, "api/layout", path=_LO, body=layout_doc(interval="1w")),
    _case("PUT", _LAYOUT, 422, path=_LO, body=layout_doc(interval="5m")),
    _case("DELETE", _LAYOUT, 204, "empty", path=_LO),
    _case("DELETE", _LAYOUT, 422, path=f"{_LAYOUTS}/not-a-uuid"),
    _case("GET", _DRAWINGS, 200, "drawing", path=_DR),
    _case("GET", _DRAWINGS, 422, path="/api/v2/user/drawings/abc"),
    _case("GET", _DRAWINGS, 200, "drawing", path=f"{_DR}?since_rev=1"),
    _case("PUT", _DRAWINGS, 200, "drawing", path=f"{_DR}?base_rev=1", body=drawing_doc()),
    _case("PUT", _DRAWINGS, 409, path=f"{_DR}?base_rev=0", body=drawing_doc()),
    _case("PUT", _DRAWINGS, 422, path=f"{_DR}?base_rev=1", body=drawing_doc("2317")),
    _case("POST", _OPS, 200, "api/drawing_ops_response", path=f"{_DR}/ops", body={"client_id": _CLIENT, "ops": [_OP]}),
    _case("POST", _OPS, 422, path=f"{_DR}/ops", body={"client_id": _CLIENT, "ops": []}),
    _case("GET", _EVENTS, 200, "sse"),
    _case("DELETE", _DRAWINGS, 204, "empty", path=_DR),
    _case("DELETE", _DRAWINGS, 404, path="/api/v2/user/drawings/2317"),
    _case("GET", f"{_SYSTEM}/status", 200, "api/system_status"),
    _case("GET", f"{_SYSTEM}/jobs", 200, "api/job_runs"),
    _case("GET", f"{_SYSTEM}/jobs", 422, path=f"{_SYSTEM}/jobs?state=nope"),
    _case("GET", f"{_SYSTEM}/alerts", 200, "api/alerts"),
    _case("GET", f"{_SYSTEM}/alerts", 422, path=f"{_SYSTEM}/alerts?open=maybe"),
    _case("GET", f"{_SYSTEM}/logs", 200, "api/logs"),
    _case("GET", f"{_SYSTEM}/logs", 422, path=f"{_SYSTEM}/logs?limit=0"),
    _case("GET", "/metrics", 200, "metrics"),
    _case("GET", _QUERY_BARS, 200, "api/query_bars", path=f"{_QUERY_BARS}?symbols=2330,2317&limit=7"),
    _case("GET", _QUERY_BARS, 422),
    _case("GET", _QUERY_CHIPS, 200, "api/query_chips", path=f"{_QUERY_CHIPS}?kind=margin&symbols=2330"),
    _case("GET", _QUERY_CHIPS, 200, "api/query_chips", path=f"{_QUERY_CHIPS}?kind=institutional&symbols=2330&limit=2"),
    _case("GET", _QUERY_CHIPS, 422, path=f"{_QUERY_CHIPS}?symbols=2330"),
    _case("GET", _SERVE, 200, "kbr", path="{chunk}"),
    _case("GET", _SERVE, 404, path="/serve/bars/daily/2330.tail.0000000000000000.kbr"),
]

_WRITE = ("PUT", "POST", "PATCH", "DELETE")


def _seed_run(api, state: str) -> None:
    conf = api.app.state.settings
    spec = resolve(StrategySpecV2.model_validate(_SPEC), conf.contracts_dir)
    created, _ = user_store(conf).backtests.submit(
        "backtest", spec, name="", spec_hash="0" * 64, data_version="2026-02-12+00000000", request_id=None
    )
    with open_database(conf).connection() as conn:
        conn.execute("UPDATE app.backtest_runs SET job_id = %s, state = %s WHERE job_id = %s", (_JOB_ID, state, created))


def _routes() -> set[tuple[str, str]]:
    app = create_app(make_settings_for_listing(), host="127.0.0.1")
    return {
        (method, context.path)
        for context in iter_route_contexts(app.routes)
        for method in context.methods
        if method != "HEAD"
    }


def make_settings_for_listing():
    """只列舉路由，不啟動 lifespan，不會碰磁碟。"""
    from pathlib import Path

    return make_settings(Path("/nonexistent-kstock-listing"))


ROUTES = sorted(_routes())


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c.method} {c.path} {c.status}")
def test_response_matches_contract(client, case):  # noqa: F811
    if case.route == _MARKET_CAP and case.status != 503:
        seed_market_cap(client.app.state.settings)
    if _JOB_ID in case.path:
        _seed_run(client, state="cancelled" if case.method == "DELETE" else "queued")
    if case.check == "sse":  # 串流不會自己結束：稍後由伺服器端關閉，TestClient 才拿得到回應
        threading.Timer(0.2, client.app.state.event_hub.close).start()
    path = chunk_url(client) if case.path == "{chunk}" else case.path
    kwargs = {} if case.body is None else {"json": case.body}
    response = client.request(case.method, path, **kwargs)
    assert response.status_code == case.status, response.text
    assert_contract(response, case.check)


def test_every_route_has_a_success_case():
    covered = {(c.method, c.route) for c in CASES if c.status < 300}
    assert set(ROUTES) - covered == set(), "新路由要在 CASES 補成功案例"
    assert covered - set(ROUTES) == set(), "CASES 指到不存在的路由"


def test_every_parameterised_or_write_route_has_an_error_case():
    covered = {(c.method, c.route) for c in CASES if c.status >= 400}
    needed = {(m, r) for m, r in ROUTES if "{" in r or m in _WRITE}
    assert needed - covered == set()


def _url(route: str) -> str:
    for name, value in (
        ("{symbol}", "2330"),
        ("{watchlist_id}", WATCHLIST_ID),
        ("{layout_id}", LAYOUT_ID),
        ("{file}", "trades_alpha_5d.csv"),
        ("{job_id}", _JOB_ID),
        ("{key}", "theme"),
    ):
        route = route.replace(name, value)
    return route.replace("{name}", "2330.tail.0000000000000000.kbr" if "/serve/" in route else "backtest_report.md")


@pytest.mark.parametrize(("method", "route"), [item for item in ROUTES if item[1] != _LOGIN])
def test_every_route_requires_sign_in(client, method, route):  # noqa: F811
    """未登入與登入已失效都是 401；公開的只有登入端點。"""
    for cookie in (None, "not-a-session"):
        client.cookies.clear()
        if cookie:
            client.cookies.set("kstock_session", cookie)
        response = client.request(method, _url(route), json={})
        assert response.status_code == 401
        assert_contract(response, "api/error")


@pytest.mark.parametrize(("method", "route"), ROUTES)
def test_only_admin_routes_reject_members(client, settings, method, route):  # noqa: F811
    sign_in(client, settings, "family", "member")
    if route == _EVENTS:
        threading.Timer(0.2, client.app.state.event_hub.close).start()
    response = client.request(method, _url(route), json={})
    if route in ADMIN_ROUTES:
        assert response.status_code == 403
        assert_contract(response, "api/error")
    else:
        assert response.status_code not in (401, 403), response.text


@pytest.mark.parametrize(("method", "route"), ROUTES)
def test_every_route_rejects_foreign_origin_or_host(client, method, route):  # noqa: F811
    if method in _WRITE:
        response = client.request(method, _url(route), json={}, headers={"Origin": "http://evil.example"})
    else:
        response = client.request(method, _url(route), headers={"Host": "evil.example"})
    assert response.status_code == 403, response.text
    assert_contract(response, "api/error")
