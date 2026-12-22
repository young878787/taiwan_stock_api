"""演練用的官方端點替身：以 `tests/fixtures/http/` 的錄製樣本回應，不連外網。

沒有錄製的日期由 2026-12-21 的樣本改寫日期字串產生（只為了讓補跑有資料可寫，數值無意義）。
`flags/rename-close` 存在時，上市行情表的「收盤價」欄改名，模擬上游改版。
`flags/closed-YYYYMMDD` 存在時，該日的逐日表回「查無資料」，模擬臨時停市。
`flags/truncate` 存在時，上市行情表只回前半段列，讓品質閘門隔離該批。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "http"
_TEMPLATE = date(2026, 12, 21)
_RECORDED = (date(2026, 12, 18), _TEMPLATE)
_APPENDED = (date(2026, 12, 22), date(2026, 12, 23))
_NO_DATA = date(2026, 12, 22)  # 這一天的樣本是發布前錄的「查無資料」回應
_ROUTES = {
    "/afterTrading/MI_INDEX": "twse/mi_index",
    "/fund/T86": "twse/t86",
    "/marginTrading/MI_MARGN": "twse/mi_margn",
    "/block/BFIAUU": "twse/bfiauu",
    "/TAIEX/MI_5MINS_HIST": "twse/mi_5mins_hist",
    "/holidaySchedule/holidaySchedule": "twse/holiday_schedule",
    "/afterTrading/dailyQuotes": "tpex/daily_quotes",
    "/insti/dailyTrade": "tpex/insti_daily",
    "/margin/balance": "tpex/margin_balance",
    "/indexInfo/inx": "tpex/index_inx",
}
_MONTHLY = ("twse/mi_5mins_hist", "tpex/index_inx")


def _forms(day: date) -> tuple[str, ...]:
    roc = day.year - 1911
    return (
        f"{day:%Y%m%d}",
        f"{day:%Y/%m/%d}",
        f"{roc}/{day:%m/%d}",
        f"{roc}年{day:%m}月{day:%d}日",
    )


def _redate(text: str, source: date, target: date) -> str:
    for old, new in zip(_forms(source), _forms(target)):
        text = text.replace(old, new)
    return text


def _monthly(payload: dict) -> dict:
    """月表：以範本日那一列補出之後幾天的列。"""
    for table in payload.get("tables") or [payload]:
        rows = table.get("data") or []
        for row in [r for r in rows if r and str(r[0]) in _forms(_TEMPLATE)]:
            for day in _APPENDED:
                rows.append([_redate(str(row[0]), _TEMPLATE, day), *row[1:]])
    return payload


def _rename_close(payload: dict) -> dict:
    for table in payload.get("tables") or []:
        fields = table.get("fields") or []
        if fields[:1] == ["證券代號"]:
            table["fields"] = ["收盤價(元)" if f == "收盤價" else f for f in fields]
    return payload


def _truncate(payload: dict) -> dict:
    for table in payload.get("tables") or []:
        if (table.get("fields") or [])[:1] == ["證券代號"]:
            table["data"] = table["data"][: len(table["data"]) // 2]
    return payload


def _load(folder: str, name: str) -> dict:
    return json.loads((FIXTURES / folder / name).read_text(encoding="utf-8"))


def payload_for(folder: str, day: date) -> dict:
    if folder == "twse/holiday_schedule":
        return _load(folder, f"rwd_{day.year}.json")
    if folder in _MONTHLY:
        return _monthly(_load(folder, f"{day:%Y%m}.json"))
    if day in _RECORDED and (FIXTURES / folder / f"{day:%Y%m%d}.json").exists():
        return _load(folder, f"{day:%Y%m%d}.json")
    # 沒有錄到的日期（含 12/18 的鉅額交易）一律由範本改寫
    text = (FIXTURES / folder / f"{_TEMPLATE:%Y%m%d}.json").read_text(encoding="utf-8")
    return json.loads(_redate(text, _TEMPLATE, day))


def transport(flags: Path) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        folder = next((f for suffix, f in _ROUTES.items() if request.url.path.endswith(suffix)), None)
        if folder is None:
            return httpx.Response(404, text=f"演練替身沒有這個端點：{request.url.path}")
        raw = request.url.params["date"].replace("/", "")
        day = date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
        closed = folder not in (*_MONTHLY, "twse/holiday_schedule") and (flags / f"closed-{day:%Y%m%d}").exists()
        payload = _load(folder, f"{_NO_DATA:%Y%m%d}.json") if closed else payload_for(folder, day)
        if folder == "twse/mi_index" and (flags / "rename-close").exists():
            payload = _rename_close(payload)
        if folder == "twse/mi_index" and (flags / "truncate").exists():
            payload = _truncate(payload)
        return httpx.Response(200, content=json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    return httpx.MockTransport(handler)
