"""恢復交易日的官方基準價：減資表起點以前，補回停牌期間價格調整的唯一官方來源。純解析，不連網。

- 上市 TWT84U「股價升降幅度」：「前日收盤價」欄在恢復交易日是官方算出的平盤基準，不是停牌前收盤
  （2357 於 2010-06-24 為 225.00，停牌前收盤 50.40）。較晚的回應沒有這一欄，改列「開盤競價基準」，
  本日與前日各一欄，取前面的本日欄（2026-12-25 實測 2010 年底以前與 2016 年底以後各一種）。
- 上櫃 dailyQuotes：恢復交易日的基準＝收盤－漲跌（4506 於 2008-03-28：15.95－0.90＝15.05）。

基準價已依升降單位取檔位，與理論參考價最多差半檔。
"""

from __future__ import annotations

from datetime import date

from kstock.adapters.official import OfficialClient, check_payload_date, field_index, matching_tables, parse_number
from kstock.adapters.tpex import fetch as fetch_tpex
from kstock.obs import UpstreamSchemaChanged

TWSE_URL = "https://www.twse.com.tw/rwd/zh/variation/TWT84U"


def fetch(client: OfficialClient, market: str, day: date) -> dict:
    if market == "OTC":
        return fetch_tpex(client, "dailyQuotes", day)
    params = {"date": f"{day:%Y%m%d}", "selectType": "ALL", "response": "json"}
    return client.get_json("twse", "TWT84U", TWSE_URL, params)


def parse(payload: dict, market: str, day: date) -> dict[str, float]:
    """當日各代碼的基準價；沒有基準價或當日沒有成交價的代碼不在結果裡。"""
    return _parse_tpex(payload, day) if market == "OTC" else _parse_twse(payload, day)


def _parse_twse(payload: dict, day: date) -> dict[str, float]:
    where = "twse TWT84U"
    if payload.get("stat") != "OK":
        raise UpstreamSchemaChanged(f"{where} stat={payload.get('stat')!r}")
    check_payload_date(payload, day, where)
    result: dict[str, float] = {}
    for fields, rows in matching_tables(payload, "證券代號", where):
        # 兩種欄位配置；「開盤競價基準」有兩欄，第一欄屬於「本日」
        base = field_index(fields, "前日收盤價" if "前日收盤價" in fields else "開盤競價基準", where)
        for row in rows:
            if price := parse_number(row[base]):
                result[str(row[0]).strip()] = price
    return result


def _parse_tpex(payload: dict, day: date) -> dict[str, float]:
    where = "tpex dailyQuotes"
    if payload.get("stat") != "ok":
        raise UpstreamSchemaChanged(f"{where} stat={payload.get('stat')!r}")
    check_payload_date(payload, day, where)
    result: dict[str, float] = {}
    for fields, rows in matching_tables(payload, "代號", where):
        close_at, change_at = field_index(fields, "收盤", where), field_index(fields, "漲跌", where)
        for row in rows:
            change = str(row[change_at]).replace("+", "").strip()
            close = parse_number(row[close_at])
            # 除權息日的漲跌欄是文字（除權、除息），不是恢復交易的情況
            if not close or change.startswith("--") or not change.replace("-", "").replace(".", "").isdigit():
                continue
            result[str(row[0]).strip()] = round(close - float(change), 2)
    return result
