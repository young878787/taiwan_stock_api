"""官方端點（TWSE／TPEx／公開資訊觀測站）共用的 HTTP 客戶端：節流、限流判別、原始回應保存。

所有官方來源 adapter 都經這裡連線，錯誤一律轉成 `kstock.obs` 的分類例外（設計文件 D12）：

- 連線失敗、逾時、5xx、JSON 讀到一半斷線 → NetworkError
- HTTP 402／403／428／429，或 HTTP 200 卻回 HTML（封鎖頁）→ RateLimited
- 其他 4xx、不是 HTML 也不是 JSON 的內容 → UpstreamSchemaChanged

「交易日但尚未公告」與「休市」由各 adapter 依回應內容判斷，不在這一層。
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import httpx

from kstock.obs import KstockError, NetworkError, RateLimited, UpstreamSchemaChanged

MIN_INTERVAL_S = 6.0  # 每個主機 ≤ 10 次/分（計畫 §4 P4）
_BLOCKED_STATUS = {402, 403, 428, 429}


@dataclass(frozen=True)
class RawResponse:
    """一次官方回應；`body` 是原始位元組，解析失敗時整份存成現場檔。"""

    source: str  # twse／tpex／mops
    endpoint: str  # 例 MI_INDEX、dailyQuotes；用於日誌與現場檔名
    url: str
    params: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""

    def json(self) -> dict | list:
        try:
            return json.loads(self.body)
        except ValueError as exc:
            raise self._not_json() from exc

    def _not_json(self) -> KstockError:
        head = self.body.lstrip()[:1]
        where = f"{self.source} {self.endpoint}"
        if head == b"<":
            return RateLimited(f"{where} 回 HTML 而非 JSON（封鎖頁）")
        if head in (b"{", b"["):
            return NetworkError(f"{where} 的 JSON 不完整（{len(self.body)} bytes）")
        return UpstreamSchemaChanged(f"{where} 回應不是 JSON（{len(self.body)} bytes）")


class OfficialClient:
    """依主機節流的 GET。

    `last` 是最近一次收到的回應（含封鎖頁與解析不了的內容），工作失敗時用它保存現場。
    不做重試：重試窗與退避由 daemon／回補程式依 `error_type` 決定。
    """

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        min_interval_s: float = MIN_INTERVAL_S,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client or httpx.Client(timeout=60.0, follow_redirects=True)
        self._min_interval_s = min_interval_s
        self._sleep = sleep
        self._monotonic = monotonic
        self._next_at: dict[str, float] = {}
        self.last: RawResponse | None = None
        self.requests = 0

    def get(self, source: str, endpoint: str, url: str, params: Mapping[str, str] | None = None) -> RawResponse:
        """取得原始回應（CSV／HTML 端點用）；HTTP 狀態錯誤已分類，內容不檢查。"""
        params = dict(params or {})
        self._throttle(httpx.URL(url).host)
        self.requests += 1
        self.last = None
        try:
            response = self._client.get(url, params=params)
        except httpx.TransportError as exc:
            raise NetworkError(f"{source} {endpoint} 連線失敗：{type(exc).__name__}") from exc
        raw = RawResponse(source, endpoint, url, params, response.content)
        self.last = raw
        status = response.status_code
        if status in _BLOCKED_STATUS:
            raise RateLimited(f"{source} {endpoint} 限流（HTTP {status}）")
        if status >= 500 or status == 408:
            raise NetworkError(f"{source} {endpoint} 伺服器錯誤（HTTP {status}）")
        if status >= 400:
            raise UpstreamSchemaChanged(f"{source} {endpoint} 回 HTTP {status}，端點可能已改版")
        return raw

    def get_json(self, source: str, endpoint: str, url: str, params: Mapping[str, str] | None = None) -> dict | list:
        return self.get(source, endpoint, url, params).json()

    def _throttle(self, host: str) -> None:
        now = self._monotonic()
        wait = self._next_at.get(host, now) - now
        if wait > 0:
            self._sleep(wait)
            now += wait
        self._next_at[host] = now + self._min_interval_s
