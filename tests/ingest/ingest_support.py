"""`tests/ingest/` 共用：以 WP-A0 錄製樣本重播官方端點的 MockTransport、假時鐘與 JobContext。

不做任何真實連線或等待：`sleep` 只記錄秒數。
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import httpx

from kstock.adapters.official import OfficialClient
from kstock.config.settings import Settings
from kstock.ingest.job import JobContext
from kstock.obs import TAIPEI
from kstock.storage.parquet import ParquetStore

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http"
DAY = date(2026, 12, 21)
PREV_DAY = date(2026, 12, 18)

# 裁切過的樣本列數遠低於正式下限
LOW_FLOORS = {(table, market): 1 for table in ("daily", "institutional", "margin") for market in ("TSE", "OTC")}

# URL 路徑結尾 → 樣本資料夾
_ROUTES = {
    "/afterTrading/MI_INDEX": "twse/mi_index",
    "/fund/T86": "twse/t86",
    "/fund/TWT38U": "twse/twt38u",
    "/fund/TWT44U": "twse/twt44u",
    "/fund/TWT43U": "twse/twt43u",
    "/fund/MI_QFIIS": "twse/mi_qfiis",
    "/marginTrading/MI_MARGN": "twse/mi_margn",
    "/block/BFIAUU": "twse/bfiauu",
    "/TAIEX/MI_5MINS_HIST": "twse/mi_5mins_hist",
    "/holidaySchedule/holidaySchedule": "twse/holiday_schedule",
    "/afterTrading/dailyQuotes": "tpex/daily_quotes",
    "/insti/dailyTrade": "tpex/insti_daily",
    "/margin/balance": "tpex/margin_balance",
    "/indexInfo/inx": "tpex/index_inx",
}


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def route_of(url: httpx.URL) -> tuple[str, str]:
    """回傳 (樣本資料夾, 樣本檔名)。"""
    folder = next(folder for suffix, folder in _ROUTES.items() if url.path.endswith(suffix))
    day = url.params["date"].replace("/", "")
    endpoint = folder.split("/")[1]
    if endpoint in ("mi_5mins_hist", "index_inx"):
        return folder, f"{day[:6]}.json"
    if endpoint == "holiday_schedule":
        return folder, f"rwd_{day[:4]}.json"
    return folder, f"{day}.json"


class Replay:
    """重播樣本。`overrides["twse/mi_index"]` 可換回應：收到 (原 payload, 該端點第幾次) 回傳 dict／bytes／Response。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.overrides: dict[str, Callable] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        folder, name = route_of(request.url)
        self.calls.append((folder, name))
        path = FIXTURES / folder / name
        payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        override = self.overrides.get(folder)
        if override is not None:
            payload = override(copy.deepcopy(payload), self.count(folder))
        if payload is None:
            raise AssertionError(f"沒有樣本也沒有覆寫：{folder}/{name}")
        if isinstance(payload, httpx.Response):
            return payload
        if isinstance(payload, bytes):
            return httpx.Response(200, content=payload)
        return httpx.Response(200, json=payload)

    def count(self, folder: str) -> int:
        return sum(1 for called, _ in self.calls if called == folder)


class Env:
    """一個暫存資料目錄加一組假時鐘；`ctx()` 每次模擬一次工作執行。"""

    def __init__(self, settings: Settings, now: datetime | None = None) -> None:
        self.settings = settings
        self.store = ParquetStore(settings_=settings)
        self.replay = Replay()
        self.slept: list[float] = []
        self.now = now or at(DAY, "14:30")
        self.client = httpx.Client(transport=httpx.MockTransport(self.replay.handler), timeout=5)
        self._runs = 0

    def ctx(self, day: date = DAY) -> JobContext:
        self._runs += 1
        return JobContext(
            trade_date=day,
            run_id=f"run-{self._runs}",
            settings=self.settings,
            store=self.store,
            official=OfficialClient(self.client, min_interval_s=0, sleep=self.slept.append),
            clock=lambda: self.now,
            sleep=self.slept.append,
        )

    def rows(self, table: str, day: date = DAY):
        import polars as pl

        return self.store.read_normalized(table).filter(pl.col("date") == day)

    def row(self, table: str, symbol: str, day: date = DAY) -> dict:
        import polars as pl

        found = self.rows(table, day).filter(pl.col("symbol") == symbol).to_dicts()
        assert len(found) == 1, f"{table} {symbol}: {found}"
        return found[0]

    def hashes(self) -> dict[str, str]:
        import hashlib

        root = self.store.normalized_dir
        return {
            p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*.parquet"))
        }


def at(day: date, hhmm: str) -> datetime:
    hour, minute = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TAIPEI)


def no_data_payload(*_) -> dict:
    """TWSE 休市／尚未公告的回應。"""
    return {"stat": "很抱歉，沒有符合條件的資料!"}
