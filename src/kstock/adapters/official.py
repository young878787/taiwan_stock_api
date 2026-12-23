"""官方端點（TWSE／TPEx／公開資訊觀測站）共用的 HTTP 客戶端：節流、限流判別、原始回應保存。

所有官方來源 adapter 都經這裡連線，錯誤一律轉成 `kstock.obs` 的分類例外（設計文件 D12）：

- 連線失敗、逾時、5xx、JSON 讀到一半斷線 → NetworkError
- HTTP 402／403／428／429，或 HTTP 200 卻回 HTML（封鎖頁）→ RateLimited
- 其他 4xx、不是 HTML 也不是 JSON 的內容 → UpstreamSchemaChanged

「交易日但尚未公告」與「休市」由各 adapter 依回應內容判斷，不在這一層。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date

import httpx
import polars as pl

from kstock.adapters.symbols import is_listed_universe
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import KstockError, NetworkError, RateLimited, UpstreamSchemaChanged

MIN_INTERVAL_S = 6.0  # 每個主機 ≤ 10 次/分（計畫 §4 P4）
_BLOCKED_STATUS = {402, 403, 428, 429}
_BLANKS = {"", "--", "---", "----"}
_DATE = re.compile(r"(\d{2,4})\D(\d{1,2})\D(\d{1,2})")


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


# ---------------------------------------------------------------- 回應解析共用（依欄名、缺值、日期）


def parse_number(value: object) -> float | None:
    """千分位字串或 JSON 數字 → float；缺值符號 → None；其他文字視為改版。"""
    if value is None or isinstance(value, (int, float)):
        return value
    text = str(value).replace(",", "").strip()
    if text in _BLANKS:
        return None
    try:
        return float(text)
    except ValueError:
        raise UpstreamSchemaChanged(f"無法解析數值：{value!r}") from None


def parse_int(value: object) -> int:
    """股數、筆數等必填整數。"""
    number = parse_number(value)
    if number is None or number != int(number):
        raise UpstreamSchemaChanged(f"應為整數：{value!r}")
    return int(number)


def parse_date(value: str) -> date:
    """`115/12/21`、`115年12月21日`、`2026/12/21`、`2026-12-21` → date（3 碼以下視為民國年）。"""
    match = _DATE.search(str(value))
    if not match:
        raise UpstreamSchemaChanged(f"無法解析日期：{value!r}")
    year, month, day = (int(part) for part in match.groups())
    return date(year + 1911 if year < 1911 else year, month, day)


def matching_tables(payload: dict, first_field: str, where: str) -> list[tuple[list[str], list[list]]]:
    """第一欄名為 `first_field` 的表（欄名已去空白）。

    單表回應的 fields／data 在頂層，多表在 `tables[]`（可能夾空物件）。
    整份回應沒有任何欄名 → 空清單（尚無資料）；有欄名卻對不上 → 改版。
    """
    tables = payload.get("tables") or [payload]
    named = [([str(f).strip() for f in t["fields"]], t.get("data") or []) for t in tables if t.get("fields")]
    found = [(fields, rows) for fields, rows in named if fields[0] == first_field]
    if named and not found:
        raise UpstreamSchemaChanged(f"{where} 找不到以「{first_field}」開頭的表")
    return found


def field_index(fields: list[str], name: str, where: str) -> int:
    try:
        return fields.index(name)
    except ValueError:
        raise UpstreamSchemaChanged(f"{where} 缺少欄位「{name}」") from None


def check_payload_date(payload: dict, day: date, where: str) -> None:
    """交易日取回應內的值；與請求不符代表端點忽略了參數。"""
    if str(payload.get("date")) != f"{day:%Y%m%d}":
        raise UpstreamSchemaChanged(f"{where} 回應日期 {payload.get('date')!r} 與請求 {day} 不符")


def daily_frame(
    tables: list[tuple[list[str], list[list]]], columns: tuple[str, ...], day: date, market: str, source: str
) -> pl.DataFrame:
    """官方價量表 → `daily` schema（只留宇宙內代碼）。

    `columns` 依序為代號、開、高、低、收、成交股數、成交金額、成交筆數的官方欄名。
    價格欄是缺值符號或 0 → null；量照實保留（只有零股成交的證券會有量無價）。
    """
    records = []
    for fields, rows in tables:
        code, *prices, volume, turnover, count = (field_index(fields, n, f"{source} 行情表") for n in columns)
        for row in rows:
            symbol = str(row[code]).strip()
            if not is_listed_universe(symbol, market=market):
                continue
            open_, high, low, close = (parse_number(row[i]) or None for i in prices)
            records.append({
                "symbol": symbol, "market": market, "date": day,
                "open": open_, "high": high, "low": low, "close": close,
                "volume_shares": parse_int(row[volume]), "turnover_twd": parse_number(row[turnover]),
                "trade_count": parse_int(row[count]), "source": source,
            })
    return pl.DataFrame(records, schema=TABLE_DTYPES["daily"])
