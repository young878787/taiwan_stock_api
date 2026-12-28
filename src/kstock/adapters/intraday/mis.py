"""證交所盤中行情 MIS（上市、上櫃共用，免金鑰）。限家中成員內部使用、低頻（ADR 0014）；頻率由 `kstock.live` 控制。

端點沒有官方文件，欄位意義見計畫 2026-12-23（官方網頁程式碼與盤中實測）：

- `d`／`t` 快照日期與時間；`tlong` 收盤後會跳到盤後定價的 14:30，不使用。
- 成交價在 `trade`（`z` 價、`t` 時間）；`z` 欄多半是 `-`，有值時與 `trade` 相同。不用買賣中價。
- `v` 當日累計張數，`o`／`h`／`l` 當日開高低，`y` 昨收（除權息當天為參考價）。
- `ts=1` 是試撮，價格不是成交價。
- `queryTime` 的 `sysDate`／`sysTime` 是內容產生的時刻，會和內容一起被快取。個股資料另外落後它 30～90 秒（2026-12-24 實測）。
- 來源有快取：同一份或較舊的快照會重複出現，由呼叫端比時間與累計量後丟棄。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import httpx

from kstock.adapters.official import OfficialClient
from kstock.adapters.symbols import lot_shares
from kstock.config.settings import Settings
from kstock.obs import UpstreamSchemaChanged

SOURCE = "mis"
PATH = "/stock/api/getStockInfo.jsp"
MAX_BATCH = 50
# 沒命中來源快取時常要 10 秒以上（計畫步驟 0 量測）
TIMEOUT_S = 20.0
_PREFIX = {"TSE": "tse", "OTC": "otc"}
_BLANK = (None, "", "-")


@dataclass(frozen=True, slots=True)
class Snapshot:
    """一檔的行情快照；時間為台北時間（naive），價格是原始價，量是股。"""

    symbol: str
    time: datetime
    price: float | None  # 最近一筆成交價；還沒成交或試撮中為 None
    price_time: datetime | None
    open: float | None
    high: float | None
    low: float | None
    base: float | None  # 昨收；除權息當天為參考價
    volume_shares: int


@dataclass(frozen=True, slots=True)
class MisReply:
    snapshots: tuple[Snapshot, ...]
    min_interval_s: float  # 來源宣告的更新週期（`userDelay`）
    generated_at: datetime | None = None  # 來源產生內容的時刻；沒有或讀不懂時為 None


class MisClient:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._url = settings.mis_base_url.rstrip("/") + PATH
        self._http = client or httpx.Client(timeout=TIMEOUT_S, headers={"User-Agent": "Mozilla/5.0"})
        self._official = OfficialClient(self._http, min_interval_s=0)

    def fetch(self, targets: Sequence[tuple[str, str]], at: datetime) -> MisReply:
        """`targets` 是 (代碼, 市場 TSE/OTC)；失敗一律丟 `kstock.obs` 的分類例外，不重試。"""
        if not 1 <= len(targets) <= MAX_BATCH:
            raise ValueError(f"一批須為 1～{MAX_BATCH} 檔：{len(targets)}")
        params = {
            "ex_ch": "|".join(f"{_PREFIX[market]}_{symbol}.tw" for symbol, market in targets),
            "json": "1",
            "delay": "0",
            "_": str(int(at.timestamp() * 1000)),
        }
        return parse(self._official.get_json(SOURCE, "getStockInfo", self._url, params))

    def close(self) -> None:
        self._http.close()


def parse(payload: object) -> MisReply:
    if not isinstance(payload, dict) or payload.get("rtcode") != "0000" or not isinstance(payload.get("msgArray"), list):
        code = payload.get("rtcode") if isinstance(payload, dict) else type(payload).__name__
        raise UpstreamSchemaChanged(f"mis getStockInfo 回應不是行情（rtcode={code}）")
    try:
        rows = [_snapshot(row) for row in payload["msgArray"] if row.get("c") not in _BLANK and row.get("d")]
        delay = float(payload.get("userDelay") or 0) / 1000
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise UpstreamSchemaChanged(f"mis getStockInfo 欄位改變：{type(exc).__name__}: {exc}") from exc
    return MisReply(tuple(rows), delay, _generated_at(payload.get("queryTime")))


def _generated_at(query_time: object) -> datetime | None:
    """只用來補充新鮮度，讀不懂時不當成錯誤。"""
    if not isinstance(query_time, dict):
        return None
    try:
        return datetime.strptime(f"{query_time['sysDate']} {query_time['sysTime']}", "%Y%m%d %H:%M:%S")
    except (KeyError, ValueError):
        return None


def _snapshot(row: dict) -> Snapshot:
    day = datetime.strptime(row["d"], "%Y%m%d")
    now = _at(day, row["t"])
    volume = 0 if row.get("v") in _BLANK else int(row["v"]) * lot_shares(row["c"])
    trade = row.get("trade") or {}
    price, clock = _price(trade.get("z")), trade.get("t")
    if price is None:
        price, clock = _price(row.get("z")), row["t"]
    traded_at = None if price is None else _at(day, clock)
    # 試撮價不是成交價；當日還沒有量，或時刻晚於快照時，帶的是前一日的成交
    if price is None or row.get("ts") == "1" or volume == 0 or traded_at > now:
        price = traded_at = None
    return Snapshot(
        symbol=row["c"],
        time=now,
        price=price,
        price_time=traded_at,
        open=_price(row.get("o")),
        high=_price(row.get("h")),
        low=_price(row.get("l")),
        base=_price(row.get("y")),
        volume_shares=volume,
    )


def _at(day: datetime, clock: str) -> datetime:
    return datetime.combine(day.date(), datetime.strptime(clock, "%H:%M:%S").time())


def _price(value: str | None) -> float | None:
    if value in _BLANK:
        return None
    number = float(value)
    return number if number > 0 else None
