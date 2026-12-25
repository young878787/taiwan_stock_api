"""證交所 ISIN 一覽表（`isin.twse.com.tw`）→ `instrument` schema：代碼、名稱、市場、產業、上市日。

本模組只解析、不連網；抓取與寫入在 `kstock.instruments`。
頁面是 cp950 的 HTML 表格，一個市場一頁，以「分段列」標示證券種類（興櫃頁沒有分段列）。
**ETF、ETN、存託憑證、受益證券的產業別在頁面上是空白**，要由分段補上，
否則 `serving/category.py` 會把它們當成股票，算錯證交稅與升降單位。
"""

from __future__ import annotations

import re
from datetime import date

import polars as pl

from kstock.adapters.official import parse_date
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import RateLimited, UpstreamSchemaChanged

URL = "https://isin.twse.com.tw/isin/C_public.jsp"
MODES = {"TSE": "2", "OTC": "4", "EMG": "5"}  # strMode 參數
_LABELS = {"TSE": "上市", "OTC": "上櫃", "EMG": "興櫃"}  # 市場別欄的開頭（創新板為「上市臺灣創新板」）
_TITLE = "國際證券辨識號碼一覽表"
_FIELDS = ["有價證券代號及名稱", "國際證券辨識號碼(ISIN Code)", "上市日", "市場別", "產業別", "CFICode", "備註"]
_SKIP = "不收"
# 分段 → 寫入的 industry；None ＝ 用頁面的產業別。值要能被 contracts/cost_schedule.json 的產業名單認得
_SEGMENTS: dict[str, str | None] = {
    "股票": None,
    "創新板": None,
    "特別股": None,
    "興櫃": None,
    "ETF": "ETF",
    "ETN": "ETN",
    "臺灣存託憑證(TDR)": "存託憑證",
    "受益證券-不動產投資信託": "受益證券",
    "受益證券-資產基礎證券": "受益證券",
    "上市認購(售)權證": _SKIP,
    "上櫃認購(售)權證": _SKIP,
}
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_CODE = re.compile(r"[0-9A-Z]{4,6}")


def parse(body: bytes, market: str, snapshot: date) -> pl.DataFrame:
    """一個市場的頁面 → `instrument` 列（不含權證）；版面與預期不符一律拒收，不猜測。"""
    where = f"ISIN 一覽表（{_LABELS[market]}）"
    text = body.decode("cp950", errors="replace")
    if _TITLE not in text:
        raise RateLimited(f"{where} 回應不是一覽表（封鎖頁，{len(body)} bytes）")
    rows = [[_TAG.sub("", cell).strip() for cell in _CELL.findall(row)] for row in _ROW.findall(text)]
    if not rows or rows[0] != _FIELDS:
        raise UpstreamSchemaChanged(f"{where} 欄名不符：{rows[0] if rows else '沒有表格'}")

    segment = "興櫃" if market == "EMG" else None
    records = []
    for cells in rows[1:]:
        if len(cells) == 1:
            segment = cells[0]
            if segment not in _SEGMENTS:
                raise UpstreamSchemaChanged(f"{where} 出現沒看過的分段「{segment}」")
            continue
        if len(cells) != len(_FIELDS) or segment is None:
            raise UpstreamSchemaChanged(f"{where} 的列不符合版面：{cells[:3]}")
        if _SEGMENTS[segment] == _SKIP:
            continue
        code, _, name = cells[0].partition("\u3000")
        if not _CODE.fullmatch(code) or not name.strip() or not cells[3].startswith(_LABELS[market]):
            raise UpstreamSchemaChanged(f"{where} 的列無法解析：{cells[:4]}")
        records.append({
            "symbol": code, "name": name.strip(), "market": market, "industry": _SEGMENTS[segment] or cells[4],
            "list_date": parse_date(cells[2]), "delist_date": None, "status": "active", "snapshot_date": snapshot,
        })
    if not records:
        raise UpstreamSchemaChanged(f"{where} 沒有任何證券")
    return pl.DataFrame(records, schema=TABLE_DTYPES["instrument"])
