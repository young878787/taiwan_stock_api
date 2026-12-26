"""公開資訊觀測站的月營收彙總報表 → `monthly_revenue` schema（端點見 docs/design/trading_terminal_endpoints.md）。

民國 101 年（2012）以前只有 HTML（cp950），102 年起用 CSV（UTF-8）；兩種都依欄名取值，單位千元在這裡換算成元。
報表會隨時重新產生，並拿掉後來下市的公司；沒有各公司的公告日。營收可以是負數（金融業常見）。
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date

import polars as pl

from kstock.adapters.official import OfficialClient, RawResponse, field_index, parse_number
from kstock.adapters.symbols import is_listed_universe
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import RateLimited, UpstreamSchemaChanged

HOST = "mopsov.twse.com.tw"
SOURCE = "twse_mops"  # 官方來源（`OFFICIAL_SOURCE_PREFIXES`）
CSV_FROM = date(2013, 1, 1)
_FOLDERS = {"TSE": "sii", "OTC": "otc"}
_THOUSAND = 1000
_CSV_FIELDS = ("公司代號", "產業別", "營業收入-當月營收", "營業收入-上月營收", "營業收入-去年當月營收")
_HTML_FIELDS = ("公司代號", "當月營收", "上月營收", "去年當月營收")
_COARSE = {"電子工業", "化學生技醫療"}  # 大類：底下的公司在細類已列過一次
_TITLE = "營業收入統計表"
_NO_DATA = "查無資料"
_CODE = re.compile(r"[0-9A-Z]{4,6}")
_CELL = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")


def fetch(client: OfficialClient, month: date, market: str) -> RawResponse:
    """一個市場一個月的整份報表（一次請求）。"""
    folder, name = _FOLDERS[market], f"t21sc03_{month.year - 1911}_{month.month}"
    endpoint = f"t21sc03-{folder}"
    if month < CSV_FROM:
        return client.get("mops", endpoint, f"https://{HOST}/nas/t21/{folder}/{name}.html")
    params = {"step": "9", "functionName": "show_file2", "filePath": f"/t21/{folder}/", "fileName": f"{name}.csv"}
    return client.get("mops", endpoint, f"https://{HOST}/server-java/FileDownLoad", params)


def parse(body: bytes, month: date, market: str) -> pl.DataFrame | None:
    """回傳宇宙內的公司，`first_seen` 留空；該月還沒有任何公司公告 → None。版式不符一律 raise，不猜測。"""
    rows = _html_rows(body, month) if month < CSV_FROM else _csv_rows(body, month)
    if not rows:
        return None
    records = [
        {
            "symbol": symbol, "market": market, "date": month,
            "revenue_twd": revenue, "last_month_twd": last_month, "last_year_twd": last_year,
            "industry": industry, "first_seen": None, "source": SOURCE,
        }
        for symbol, (industry, revenue, last_month, last_year) in rows.items()
        if is_listed_universe(symbol)
    ]
    return pl.DataFrame(records, schema=TABLE_DTYPES["monthly_revenue"])


Row = tuple[str, int | None, int | None, int | None]  # （產業, 當月, 上月, 去年當月），元


def _where(month: date) -> str:
    return f"月營收報表 {month:%Y-%m}"


def _amount(text: str) -> int | None:
    """千元 → 元；「不適用」與空白是缺值。"""
    if text.strip() == "不適用":
        return None
    number = parse_number(text)
    if number is None:
        return None
    if number != int(number):
        raise UpstreamSchemaChanged(f"月營收應為整數（千元）：{text!r}")
    return int(number) * _THOUSAND


def _csv_rows(body: bytes, month: date) -> dict[str, Row]:
    where = _where(month)
    if body.removeprefix(b"\xef\xbb\xbf").lstrip()[:1] == b"<":  # 限流頁也帶 BOM
        raise RateLimited(f"{where} 回 HTML 而非 CSV（封鎖頁，{len(body)} bytes）")
    try:
        text = body.decode("utf-8").lstrip("\ufeff")  # 還沒有資料的月份會帶兩個 BOM
    except UnicodeDecodeError as exc:
        raise UpstreamSchemaChanged(f"{where} 不是 UTF-8") from exc
    fields, *lines = [line for line in csv.reader(io.StringIO(text)) if line] or [[]]
    code, industry, *amounts = (field_index(fields, name, where) for name in _CSV_FIELDS)
    period = field_index(fields, "資料年月", where)
    rows: dict[str, Row] = {}
    for line in lines:
        if len(line) != len(fields):
            raise UpstreamSchemaChanged(f"{where} 有一列是 {len(line)} 欄，欄名有 {len(fields)} 欄：{line[:4]}")
        if line[period].strip() != f"{month.year - 1911}/{month.month}":
            raise UpstreamSchemaChanged(f"{where} 出現別的月份：{line[period]!r}")
        _add(rows, line[code].strip(), line[industry], [line[i] for i in amounts], where)
    return rows


def _html_rows(body: bytes, month: date) -> dict[str, Row]:
    where = _where(month)
    text = body.decode("cp950", errors="replace")
    if _TITLE not in text:
        raise RateLimited(f"{where} 回應不是營收報表（封鎖頁，{len(body)} bytes）")
    if f"{month.year - 1911}年{month.month}月份" not in text:
        raise UpstreamSchemaChanged(f"{where} 的標題不是這個月份")
    _, *sections = text.split("產業別：")
    if not sections:
        if _NO_DATA in text:
            return {}
        raise UpstreamSchemaChanged(f"{where} 沒有任何產業分段")
    rows: dict[str, Row] = {}
    for section in sections:
        industry = section.partition("<")[0]
        if "單位：千元" not in section:
            raise UpstreamSchemaChanged(f"{where}「{industry}」的單位不是千元")
        columns: list[int] | None = None
        width = 0
        # 有些列漏了 </tr>，所以以 <tr 切開，不能成對比對
        for chunk in re.split(r"<tr", section, flags=re.I)[1:]:
            cells = [re.sub(r"\s", "", _TAG.sub("", cell)) for cell in _CELL.findall(chunk)]
            if "公司代號" in cells:
                columns, width = [field_index(cells, name, where) for name in _HTML_FIELDS], len(cells)
            elif cells and _CODE.fullmatch(cells[0]):
                if columns is None or len(cells) != width:
                    raise UpstreamSchemaChanged(f"{where}「{industry}」的列不符合版面：{cells[:4]}")
                code, *amounts = (cells[i] for i in columns)
                _add(rows, code, industry, amounts, where)
    if not rows:
        raise UpstreamSchemaChanged(f"{where} 有產業分段卻沒有任何公司")
    return rows


def _add(rows: dict[str, Row], symbol: str, industry: str, amounts: list[str], where: str) -> None:
    """同一家公司列兩次（大類與細類）：數字相同就保留細類，不同就報錯。"""
    if not _CODE.fullmatch(symbol):
        raise UpstreamSchemaChanged(f"{where} 的公司代號無法解析：{symbol!r}")
    name = industry.partition("（")[0].strip()  # 金融保險業後面帶一長串說明
    row = (name, *(_amount(text) for text in amounts))
    known = rows.get(symbol)
    if known is None:
        rows[symbol] = row
        return
    if known[1:] != row[1:]:
        raise UpstreamSchemaChanged(f"{where} 的 {symbol} 列了兩次且數字不同：{known} ↔ {row}")
    if known[0] in _COARSE:
        rows[symbol] = row
