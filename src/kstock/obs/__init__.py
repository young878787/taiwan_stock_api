"""kstock 可觀測性基礎（設計文件 D11／D12）。只依賴標準庫與 `kstock.config`（HB-10）。

一般模組只需要::

    from kstock.obs import get_logger, log_event, run_context

    log = get_logger("ingest", "twse")
    with run_context(job="prices", trade_date=day):
        log_event(log, "INFO", "fetch_done", "完成", source="twse", rows=1082)

handler 由入口程式（daemon／server／CLI）呼叫一次 `setup_logging()` 設定（HB-07）。
告警、燈號、指標、保留期、ops.sqlite3 分別在 `alerts`、`health`、`metrics`、`retention`、`opsdb` 子模組。
"""

from kstock.obs.clock import TAIPEI, Clock, isoformat_ms, now_taipei
from kstock.obs.context import current_context, new_run_id, request_context, run_context
from kstock.obs.errors import (
    DataConflict,
    ErrorType,
    HolidayError,
    KstockError,
    NetworkError,
    QualityGateFailed,
    RateLimited,
    UpstreamNotReady,
    UpstreamSchemaChanged,
    classify,
)
from kstock.obs.logging_setup import get_logger, log_event, setup_logging, shutdown_logging

__all__ = [
    "TAIPEI",
    "Clock",
    "DataConflict",
    "ErrorType",
    "HolidayError",
    "KstockError",
    "NetworkError",
    "QualityGateFailed",
    "RateLimited",
    "UpstreamNotReady",
    "UpstreamSchemaChanged",
    "classify",
    "current_context",
    "get_logger",
    "isoformat_ms",
    "log_event",
    "new_run_id",
    "now_taipei",
    "request_context",
    "run_context",
    "setup_logging",
    "shutdown_logging",
]
