"""API v2 app factory（設計文件 D9、§6.1）。匯入本模組沒有副作用；檔案與連線在啟動時才建立。

認證規則（D9）：

- 綁定位址不是 loopback 時**必須**設 `KSTOCK_API_TOKEN`，否則拒絕啟動。
- 有設 token 時所有路徑（`/api/*`、`/metrics`、開發模式的 `/serve/*`）都要 `Authorization: Bearer`；
  綁 loopback 也一樣，因為經 Caddy 反向代理時 API 仍綁 loopback。
- loopback 且未設 token：不驗證，但 `Host` 必須是本機名稱（擋 DNS rebinding）。
  反向代理要對外提供服務時因此一定得設 token。
- 不開 CORS；寫入方法若帶 `Origin` 且與 `Host` 不同源回 403，POST／PUT 要求 `application/json`。
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from kstock.backtest.jobs import BacktestQueue
from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings
from kstock.live.service import LiveService
from kstock.obs import get_logger, log_event, setup_logging, shutdown_logging
from kstock.server import server_logs
from kstock.server.middleware import BodyLimit, Guard, RequestContext, is_loopback
from kstock.server.responses import error
from kstock.server.routers import backtest, indicators, live, market, research, serve, system, universe, user
from kstock.server.routers.user.events import EventHub
from kstock.server.sources import CollectorSource, ForwardAdjuster, SystemSource, forward_adjust
from kstock.userstate import UserStateStore

API_VERSION = "2.0.0"
_log = get_logger("api", "app")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    setup_logging(settings)
    server_logs.capture()
    try:
        store = UserStateStore(settings.app_db_path)
        interrupted = store.fail_interrupted_runs()
        queue = BacktestQueue(store, settings)
    except Exception as exc:
        # 保留日誌設定，讓 uvicorn 接下來的啟動失敗訊息也經過遮罩
        log_event(_log, "ERROR", "startup_failed", f"{type(exc).__name__}: {exc}", exc_info=exc)
        raise
    app.state.user_store = store
    app.state.backtest_queue = queue
    if settings.live_source != "off":
        live_service = LiveService(
            settings,
            watched=lambda: (symbol for item in store.list_watchlists() for symbol in item.symbols),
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


def create_app(
    settings: Settings | None = None,
    *,
    host: str | None = None,
    dev: bool = False,
    system_source: SystemSource | None = None,
    forward_adjuster: ForwardAdjuster | None = None,
) -> FastAPI:
    """`host` 是預計綁定的位址（None 視同本機）；`dev` 另掛 `/serve`（正式環境由 Caddy 送靜態檔）。"""
    settings = settings or default_settings
    if host is not None and not is_loopback(host) and not settings.api_token:
        raise ValueError(f"綁定 {host!r} 會對外開放，必須先設定 KSTOCK_API_TOKEN")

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
    app.state.dev = dev
    app.state.event_hub = EventHub()
    app.state.live = None  # 盤中行情服務；未啟用時為 None
    app.state.system_source = system_source or CollectorSource(settings)
    app.state.forward_adjuster = forward_adjuster or forward_adjust

    app.add_exception_handler(HTTPException, _on_http_error)
    app.add_exception_handler(RequestValidationError, _on_validation_error)
    # 後加的在外層
    app.add_middleware(BodyLimit)
    app.add_middleware(Guard, token=settings.api_token)
    app.add_middleware(RequestContext)

    for module in (market, live, universe, indicators, research, backtest, user, system):
        app.include_router(module.router)
    if dev:
        app.include_router(serve.router)
    return app
