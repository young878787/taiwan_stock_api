"""API v2 app factory（設計文件 D9、§6.1）。匯入本模組沒有副作用；檔案與連線在啟動時才建立。

把關規則見 `kstock.server.auth.guard`：除登入外一律要登入；`Host` 限本機名稱與 `KSTOCK_ALLOWED_HOSTS`。
綁定本機以外的位址時必須設定 TLS 憑證，否則拒絕啟動：密碼不得以明文在區網上傳送。
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from kstock.backtest.jobs import BacktestQueue
from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings
from kstock.db import DatabaseBusy, DatabaseUnavailable
from kstock.live.service import LiveService
from kstock.obs import get_logger, log_event, setup_logging, shutdown_logging
from kstock.server import server_logs
from kstock.server.auth import router as auth
from kstock.server.auth.guard import DATABASE_DOWN, Guard, is_loopback
from kstock.server.auth.throttle import LoginThrottle
from kstock.server.auth.watch import SessionWatch
from kstock.server.middleware import BodyLimit, RequestContext
from kstock.server.responses import ResponseCache, error
from kstock.server.routers import backtest, indicators, live, market, query, research, system, universe, user
from kstock.server.routers.query import QuerySlots
from kstock.server.routers.user.events import EventHub
from kstock.server.sources import CollectorSource, ForwardAdjuster, SystemSource, forward_adjust
from kstock.server.static import chunks
from kstock.server.static.frontend import Frontend
from kstock.userstate import Accounts, HashBusy, UnstorableText, UserStates

API_VERSION = "2.0.0"
_log = get_logger("api", "app")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    setup_logging(settings)
    server_logs.capture()
    try:
        states: UserStates = app.state.user_states
        interrupted = states.fail_interrupted_runs()
        queue = BacktestQueue(settings)
    except Exception as exc:
        # 保留日誌設定，讓 uvicorn 接下來的啟動失敗訊息也經過遮罩
        log_event(_log, "ERROR", "startup_failed", f"{type(exc).__name__}: {exc}", exc_info=exc)
        raise
    app.state.backtest_queue = queue
    watch = SessionWatch(app.state.accounts, app.state.event_hub)
    watch.start()
    if settings.live_source != "off":
        live_service = LiveService(
            settings,
            watched=states.watched_symbols,
            publish=app.state.event_hub.publish_quotes,
        )
        if live_service.start():
            app.state.live = live_service
    log_event(_log, "INFO", "server_started", "API 啟動", interrupted_runs=interrupted)
    try:
        yield
    finally:
        if app.state.live is not None:
            app.state.live.close()
            app.state.live = None
        app.state.event_hub.close()
        watch.close()
        app.state.backtest_queue.close()
        log_event(_log, "INFO", "server_stopped", "API 停止")
        server_logs.release()
        shutdown_logging()


async def _on_http_error(request: Request, exc: HTTPException) -> Response:
    return error(exc.status_code, exc.detail, dict(exc.headers or {}))


async def _on_validation_error(request: Request, exc: RequestValidationError) -> Response:
    # 不回傳 input／ctx：避免把請求內容原樣反射回去
    detail = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return error(422, detail)


async def _on_unavailable(request: Request, exc: Exception) -> Response:
    if isinstance(exc, DatabaseBusy):
        log_event(_log, "WARNING", "database_busy", str(exc), exc_info=exc)
        return error(503, "資料庫忙碌中，請稍後再試")
    if isinstance(exc, HashBusy):
        return error(503, str(exc))
    log_event(_log, "ERROR", "database_unavailable", str(exc), exc_info=exc)
    return error(503, DATABASE_DOWN)


async def _on_unstorable(request: Request, exc: UnstorableText) -> Response:
    return error(422, str(exc))


def create_app(
    settings: Settings | None = None,
    *,
    host: str | None = None,
    system_source: SystemSource | None = None,
    forward_adjuster: ForwardAdjuster | None = None,
) -> FastAPI:
    """`host` 是預計綁定的位址（None 視同本機）。同一個程序送出 API、K 線分塊與前端。"""
    settings = settings or default_settings
    if host is not None and not is_loopback(host) and not (settings.tls_cert and settings.tls_key):
        raise ValueError(f"綁定 {host!r} 會開放給其他裝置，必須先設定 KSTOCK_TLS_CERT 與 KSTOCK_TLS_KEY")

    app = FastAPI(
        title="kstock API v2",
        description="台股看盤終端 API。量一律為股、日期 ISO YYYY-MM-DD；規格以 contracts/ 的 JSON Schema 為準。",
        version=API_VERSION,
        lifespan=_lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
        separate_input_output_schemas=False,
    )
    app.state.settings = settings
    app.state.user_states = UserStates(settings)
    app.state.accounts = Accounts(settings)
    app.state.login_throttle = LoginThrottle()
    app.state.event_hub = EventHub()
    app.state.cache = ResponseCache()
    app.state.query_slots = QuerySlots()
    app.state.live = None  # 盤中行情服務；未啟用時為 None
    app.state.system_source = system_source or CollectorSource(settings)
    app.state.forward_adjuster = forward_adjuster or forward_adjust

    app.add_exception_handler(HTTPException, _on_http_error)
    app.add_exception_handler(RequestValidationError, _on_validation_error)
    app.add_exception_handler(DatabaseUnavailable, _on_unavailable)
    app.add_exception_handler(DatabaseBusy, _on_unavailable)
    app.add_exception_handler(HashBusy, _on_unavailable)
    app.add_exception_handler(UnstorableText, _on_unstorable)
    # 後加的在外層
    app.add_middleware(BodyLimit)
    app.add_middleware(Guard, accounts=app.state.accounts, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(RequestContext)

    for module in (auth, market, query, live, universe, indicators, research, backtest, user, system, chunks):
        app.include_router(module.router)
    app.router.default = Frontend(settings.project_root / "web" / "dist")
    return app
