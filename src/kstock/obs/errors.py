"""錯誤分類（D12）：每個例外都歸入一個 `error_type`，未歸類一律 `bug`。

ingest／daemon 可直接 raise 這裡的例外。httpx 例外以模組與類別名稱判斷（obs 不 import httpx）。
只看例外本身，不追 `__cause__`：包裝例外時，請改丟這裡對應的例外。
"""

from __future__ import annotations

import http.client
import socket
import ssl
from enum import StrEnum
from pathlib import Path


class ErrorType(StrEnum):
    """值與順序對齊 contracts/api/common.schema.json 的 `error_type`。"""

    NETWORK = "network"
    RATE_LIMITED = "rate_limited"
    UPSTREAM_NOT_READY = "upstream_not_ready"
    HOLIDAY = "holiday"
    UPSTREAM_SCHEMA_CHANGED = "upstream_schema_changed"
    QUALITY_GATE = "quality_gate"
    DATA_CONFLICT = "data_conflict"
    BUG = "bug"


class KstockError(Exception):
    """有分類的例外基底。`payload_path` 是現場保存的原始回應，記日誌時自動帶出。"""

    error_type = ErrorType.BUG

    def __init__(self, message: str = "", *, payload_path: str | Path | None = None) -> None:
        super().__init__(message)
        self.payload_path = payload_path


class NetworkError(KstockError):
    error_type = ErrorType.NETWORK


class RateLimited(KstockError):
    """含 TWSE HTTP 200 的 HTML 封鎖頁。`retry_after` 為建議等待秒數。"""

    error_type = ErrorType.RATE_LIMITED

    def __init__(
        self, message: str = "", *, retry_after: float | None = None, payload_path: str | Path | None = None
    ) -> None:
        super().__init__(message, payload_path=payload_path)
        self.retry_after = retry_after


class UpstreamNotReady(KstockError):
    error_type = ErrorType.UPSTREAM_NOT_READY


class HolidayError(KstockError):
    error_type = ErrorType.HOLIDAY


class UpstreamSchemaChanged(KstockError):
    error_type = ErrorType.UPSTREAM_SCHEMA_CHANGED


class QualityGateFailed(KstockError):
    error_type = ErrorType.QUALITY_GATE


class DataConflict(KstockError):
    error_type = ErrorType.DATA_CONFLICT


_RATE_LIMIT_STATUS = {402, 428, 429}  # 402：額度用完（部分資料商）；428：TWSE
_NETWORK_ERRORS = (ConnectionError, TimeoutError, socket.gaierror, ssl.SSLError, http.client.HTTPException)


def _classify_httpx(exc: BaseException) -> ErrorType:
    names = {cls.__name__ for cls in type(exc).__mro__}
    if "HTTPStatusError" in names:
        status = getattr(getattr(exc, "response", None), "status_code", 0)
        if status in _RATE_LIMIT_STATUS:
            return ErrorType.RATE_LIMITED
        return ErrorType.NETWORK if status == 408 or status >= 500 else ErrorType.BUG
    # 本端用法錯誤雖屬 TransportError，仍是程式問題
    if names & {"LocalProtocolError", "UnsupportedProtocol"}:
        return ErrorType.BUG
    if names & {"TransportError", "DecodingError"}:
        return ErrorType.NETWORK
    return ErrorType.BUG


def classify(exc: BaseException) -> ErrorType:
    if isinstance(exc, KstockError):
        return exc.error_type
    if any(cls.__module__.split(".")[0] == "httpx" for cls in type(exc).__mro__):
        return _classify_httpx(exc)
    return ErrorType.NETWORK if isinstance(exc, _NETWORK_ERRORS) else ErrorType.BUG
