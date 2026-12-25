"""TWSE 官方端點（公開、免金鑰）。

- `TWSEAdapter`／`normalize_daily_snapshot`：逐檔月日K與 OpenAPI 最新一天（校驗、補資料用）。
- 檔案下半部：www.twse.com.tw/rwd 的全市場逐日表（每日入庫與回補的主來源）。`fetch_*` 只抓取、
  `parse_*` 只解析；查無資料回 None（或空表），休市與尚未公告由呼叫端依交易日曆判斷。
  欄位對照與版式差異見 docs/design/trading_terminal_endpoints.md。
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

import httpx
import polars as pl

from kstock.adapters.base import DataSourceAdapter
from kstock.adapters.official import (
    OfficialClient,
    check_payload_date,
    daily_frame,
    field_index,
    matching_tables,
    parse_date,
    parse_int,
    parse_number,
)
from kstock.adapters.symbols import is_listed_universe, lot_shares
from kstock.config.settings import settings
from kstock.models.schema import TABLE_DTYPES, empty_dataframe
from kstock.normalizers.volume import volume_to_shares
from kstock.obs import UpstreamSchemaChanged, get_logger, log_event

_log = get_logger("ingest", "official")

_FIELDS_EXPECTED = ("日期", "成交股數", "成交金額", "開盤價", "最高價", "最低價", "收盤價", "漲跌價差", "成交筆數")


def roc_date_to_iso(value: str) -> str:
    """民國年日期 '112/08/28' → ISO '2023-08-28'。"""
    parts = value.replace(" ", "").split("/")
    if len(parts) != 3:
        raise ValueError(f"無法解析民國日期: {value!r}")
    year = int(parts[0]) + 1911
    return f"{year:04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"


def _iter_months(start_date: str, end_date: str) -> list[tuple[int, int]]:
    start = datetime.strptime(start_date, "%Y-%m-%d").date()
    end = datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else date.today()
    months: list[tuple[int, int]] = []
    cursor = date(start.year, start.month, 1)
    while cursor <= end:
        months.append((cursor.year, cursor.month))
        if cursor.month == 12:
            cursor = date(cursor.year + 1, 1, 1)
        else:
            cursor = date(cursor.year, cursor.month + 1, 1)
    return months


class TWSEAdapter(DataSourceAdapter):
    name = "twse"

    def __init__(
        self,
        base_url: str | None = None,
        volume_unit: str = "shares",
        session: httpx.Client | None = None,
    ) -> None:
        self.base_url = (base_url or settings.twse_base_url).rstrip("/")
        self.volume_unit = volume_unit
        self._session = session or httpx.Client(timeout=30.0)

    def get_instruments(self) -> pl.DataFrame:
        return empty_dataframe("instrument")

    def _get_json(self, url: str, params: dict) -> dict:
        resp = self._session.get(url, params=params)
        resp.raise_for_status()
        return resp.json()

    def get_daily_bars(
        self,
        symbol: str,
        start_date: str | None = None,
        end_date: str | None = None,
        market: str = "TSE",
    ) -> pl.DataFrame:
        if not start_date:
            start_date = "2000-01-01"
        end_date = end_date or date.today().isoformat()
        records = []
        for year, month in _iter_months(start_date, end_date):
            payload = self._get_json(
                f"{self.base_url}/exchangeReport/STOCK_DAY",
                {"response": "json", "date": f"{year}{month:02d}01", "stockNo": symbol},
            )
            if payload.get("stat") != "OK":
                continue
            header = payload.get("fields") or list(_FIELDS_EXPECTED)
            records.extend(_parse_month_rows(payload.get("data") or [], header, symbol, market, self.volume_unit))
        if not records:
            return empty_dataframe("daily")
        df = pl.DataFrame(records)
        return df.with_columns(pl.col("date").str.strptime(pl.Date, "%Y-%m-%d"))


def _parse_month_rows(rows: list[list], fields: list[str], symbol: str, market: str, volume_unit: str) -> list[dict]:
    def idx(name: str) -> int | None:
        try:
            return fields.index(name)
        except ValueError:
            return None

    _d = idx("日期")
    _price = (idx("開盤價"), idx("最高價"), idx("最低價"), idx("收盤價"))
    _volume = idx("成交股數")
    _turnover = idx("成交金額")
    _tickets = idx("成交筆數")

    out = []
    for r in rows:
        iso = roc_date_to_iso(r[_d])
        o, h, low, c = (_to_float(r[i]) if i is not None else None for i in _price)
        out.append(
            {
                "symbol": symbol,
                "market": market,
                "date": iso,
                "open": o,
                "high": h,
                "low": low,
                "close": c,
                "volume_shares": volume_to_shares(_to_float(r[_volume]) if _volume is not None else 0, unit=volume_unit),
                "turnover_twd": _to_float(r[_turnover]) if _turnover is not None else None,
                "trade_count": _to_int(r[_tickets]) if _tickets is not None else None,
                "source": "twse",
            }
        )
    return out


def _to_float(value) -> float | None:
    if value is None:
        return None
    text = str(value).replace(",", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _to_int(value) -> int | None:
    f = _to_float(value)
    return int(f) if f is not None else None


DAILY_SNAPSHOT_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"


def normalize_daily_snapshot(rows: list[dict]) -> pl.DataFrame:
    """全市場 OpenAPI JSON → 既有 daily schema；保留官方日期與股數單位。"""
    required = {"Date", "Code", "TradeVolume", "TradeValue", "OpeningPrice", "HighestPrice",
                "LowestPrice", "ClosingPrice", "Transaction"}
    if not isinstance(rows, list) or not rows:
        raise ValueError("TWSE 資料必須是非空 JSON 陣列")

    def number(value, integer=False):
        text = str(value).replace(",", "").strip() if value is not None else ""
        if text in ("", "--", "---"):
            return None
        return int(text) if integer else float(text)

    records = []
    for row in rows:
        if not isinstance(row, dict) or not required.issubset(row):
            raise ValueError("TWSE 資料缺少必要欄位")
        raw_date = str(row["Date"])
        if len(raw_date) != 7 or not raw_date.isdigit():
            raise ValueError(f"無法解析 TWSE 日期: {raw_date!r}")
        trade_date = date(int(raw_date[:3]) + 1911, int(raw_date[3:5]), int(raw_date[5:]))
        records.append({
            "symbol": row["Code"], "market": "TSE", "date": trade_date,
            "open": number(row["OpeningPrice"]), "high": number(row["HighestPrice"]),
            "low": number(row["LowestPrice"]), "close": number(row["ClosingPrice"]),
            "volume_shares": number(row["TradeVolume"], integer=True),
            "turnover_twd": number(row["TradeValue"]),
            "trade_count": number(row["Transaction"], integer=True), "source": "twse",
        })
    frame = pl.DataFrame(records, schema=TABLE_DTYPES["daily"])
    if frame.unique(subset=["symbol", "date"]).height != frame.height:
        raise ValueError("TWSE 資料包含重複的 symbol 與 date")
    return frame


# ---------------------------------------------------------------- rwd 全市場逐日表

_RWD_PATHS = {
    "MI_INDEX": "afterTrading/MI_INDEX",
    "T86": "fund/T86",
    "TWT38U": "fund/TWT38U",
    "TWT44U": "fund/TWT44U",
    "TWT43U": "fund/TWT43U",
    "MI_MARGN": "marginTrading/MI_MARGN",
    "BFIAUU": "block/BFIAUU",
    "MI_5MINS_HIST": "TAIEX/MI_5MINS_HIST",
    "MFI94U": "TAIEX/MFI94U",
    "MI_QFIIS": "fund/MI_QFIIS",
    "holidaySchedule": "holidaySchedule/holidaySchedule",
}
T86_START = date(2012, 5, 2)  # 之前要用 TWT38U／44U／43U 三張分表
_QUOTE_COLUMNS = ("證券代號", "開盤價", "最高價", "最低價", "收盤價", "成交股數", "成交金額", "成交筆數")
_INDEX_NAMES = {("指數", "發行量加權股價指數"): "TAIEX", ("報酬指數", "發行量加權股價報酬指數"): "TAIEX_TRI"}
_TRADING_DAY_MARKERS = ("開始交易日", "最後交易日")  # 休市日清單裡混有的交易日


def fetch_rwd(client: OfficialClient, endpoint: str, params: dict[str, str], base_url: str | None = None) -> dict:
    url = f"{(base_url or settings.twse_base_url).rstrip('/')}/rwd/zh/{_RWD_PATHS[endpoint]}"
    return client.get_json("twse", endpoint, url, {**params, "response": "json"})


def _one_table(payload: dict, day: date, endpoint: str, first_field: str) -> tuple[list[str], list[list]] | None:
    """`stat` 為 OK 且表有列才算有資料。"""
    if payload.get("stat") != "OK":
        return None
    tables = matching_tables(payload, first_field, endpoint)
    if not tables or not tables[0][1]:
        return None
    check_payload_date(payload, day, endpoint)
    return tables[0]


def mi_index_quote_table(payload: dict, day: date) -> tuple[list[str], list[list]] | None:
    """MI_INDEX 的「每日收盤行情」原表（`prices_final` 比對兩次抓取用）。"""
    return _one_table(payload, day, "MI_INDEX", "證券代號")


def parse_mi_index_quotes(payload: dict, day: date) -> pl.DataFrame | None:
    table = mi_index_quote_table(payload, day)
    return None if table is None else daily_frame([table], _QUOTE_COLUMNS, day, "TSE", "twse")


def _index_frame(records: list[dict]) -> pl.DataFrame:
    return pl.DataFrame(records, schema=TABLE_DTYPES["index_daily"])


def parse_mi_index_indices(payload: dict, day: date) -> pl.DataFrame:
    """MI_INDEX 指數表裡的加權指數與加權報酬指數（只有收盤）；早期回應沒有指數表 → 空表。"""
    records = []
    for table in payload.get("tables") or []:
        fields = [str(f).strip() for f in table.get("fields") or []]
        if not fields or fields[0] not in ("指數", "報酬指數"):
            continue
        close = field_index(fields, "收盤指數", "MI_INDEX 指數表")
        for row in table.get("data") or []:
            index_id = _INDEX_NAMES.get((fields[0], str(row[0]).strip()))
            if index_id:
                records.append({"index_id": index_id, "date": day, "open": None, "high": None, "low": None,
                                "close": parse_number(row[close]), "source": "twse"})
    return _index_frame(records)


def parse_taiex_history(payload: dict, day: date) -> pl.DataFrame:
    """MI_5MINS_HIST（按月）中 `day` 那一列的加權指數開高低收；沒有該日 → 空表。"""
    if payload.get("stat") != "OK":
        return _index_frame([])
    records = []
    for fields, rows in matching_tables(payload, "日期", "MI_5MINS_HIST"):
        names = ("開盤指數", "最高指數", "最低指數", "收盤指數")
        columns = [field_index(fields, n, "MI_5MINS_HIST") for n in names]
        for row in rows:
            if parse_date(row[0]) == day:
                open_, high, low, close = (parse_number(row[i]) for i in columns)
                records.append({"index_id": "TAIEX", "date": day, "open": open_, "high": high, "low": low,
                                "close": close, "source": "twse"})
    return _index_frame(records)


def parse_tri_history(payload: dict) -> pl.DataFrame:
    """MFI94U（按月）的加權報酬指數，整月全部列（只有收盤）；查無資料 → 空表。"""
    if payload.get("stat") != "OK":
        return _index_frame([])
    fields = [str(f).strip() for f in payload.get("fields") or []]
    day = field_index(fields, "日\u3000期", "MFI94U")
    close = field_index(fields, "發行量加權股價報酬指數", "MFI94U")
    return _index_frame([
        {"index_id": "TAIEX_TRI", "date": parse_date(row[day]), "open": None, "high": None, "low": None,
         "close": parse_number(row[close]), "source": "twse"}
        for row in payload.get("data") or []
    ])


def parse_bfiauu_rows(payload: dict, day: date) -> int:
    """鉅額交易單一證券明細的列數（含「總計」列）。0 ＝ 尚未公布（`stat` 仍是 OK）。"""
    table = _one_table(payload, day, "BFIAUU", "證券代號")
    return 0 if table is None else len(table[1])


def parse_holidays(payload: dict, year: int) -> dict[date, str] | None:
    """休市日公告 → {日期: 名稱}。回應不是所要的年度（或尚未公布）→ None。

    清單混有交易日（名稱含「開始交易日」「最後交易日」），要排除。
    """
    if str(payload.get("stat", "")).lower() != "ok" or str(payload.get("date"))[:4] != str(year):
        return None
    holidays = {}
    for fields, rows in matching_tables(payload, "日期", "holidaySchedule"):
        name = field_index(fields, "名稱", "holidaySchedule")
        for row in rows:
            day, title = parse_date(row[0]), str(row[name]).strip()
            if day.year != year:
                raise UpstreamSchemaChanged(f"holidaySchedule {year} 年度清單出現 {day}")
            if not any(marker in title for marker in _TRADING_DAY_MARKERS):
                holidays[day] = title
    return holidays or None


# ---------------------------------------------------------------- 三大法人

_INSTI_COLUMNS = ("foreign_buy", "foreign_sell", "investment_trust_buy", "investment_trust_sell",
                  "dealer_buy", "dealer_sell")


def _insti_record(symbol: str, day: date, values: tuple[int, ...]) -> dict:
    return {"symbol": symbol, "date": day, **dict(zip(_INSTI_COLUMNS, values, strict=True)), "source": "twse"}


def parse_t86(payload: dict, day: date) -> pl.DataFrame | None:
    """T86（2012-05-02 起，12／16／19 欄三種版式）。

    外資＝外陸資（不含外資自營商）；自營商＝自行買賣＋避險。與庫內舊資料（source='finmind'）口徑一致。
    """
    table = _one_table(payload, day, "T86", "證券代號")
    if table is None:
        return None
    fields, rows = table
    col = {name: i for i, name in enumerate(fields)}

    def value(row: list, name: str) -> int:
        return parse_int(row[field_index(fields, name, "T86")])

    foreign = "外陸資{}股數(不含外資自營商)" if "外陸資買進股數(不含外資自營商)" in col else "外資{}股數"
    dealers = ["(自行買賣)", "(避險)"] if "自營商買進股數(自行買賣)" in col else [""]
    records = []
    for row in rows:
        symbol = str(row[0]).strip()
        buy_sell = [value(row, foreign.format(side)) for side in ("買進", "賣出")]
        buy_sell += [value(row, f"投信{side}股數") for side in ("買進", "賣出")]
        buy_sell += [sum(value(row, f"自營商{side}股數{d}") for d in dealers) for side in ("買進", "賣出")]
        dealer_net = value(row, "自營商買賣超股數")
        net = buy_sell[0] - buy_sell[1] + buy_sell[2] - buy_sell[3] + dealer_net
        foreign_dealer = value(row, "外資自營商買賣超股數") if "外資自營商買賣超股數" in col else 0
        total = value(row, "三大法人買賣超股數")
        if dealer_net != buy_sell[4] - buy_sell[5] or total not in (net, net + foreign_dealer):
            raise UpstreamSchemaChanged(f"T86 {day} {symbol} 的買賣超恆等式不成立，欄位可能已改版")
        if is_listed_universe(symbol, market="TSE"):
            records.append(_insti_record(symbol, day, tuple(buy_sell)))
    return pl.DataFrame(records, schema=TABLE_DTYPES["institutional"])


def parse_institutional_split(foreign: dict, trust: dict, dealer: dict, day: date) -> pl.DataFrame | None:
    """2012-05-02 以前：外資、投信、自營商三張分表依代號合併；缺席的法人當天沒有交易，補 0。

    任一張沒有資料 → None（不得把抓不到當成 0）。
    """
    sides = []
    for endpoint, payload in (("TWT38U", foreign), ("TWT44U", trust), ("TWT43U", dealer)):
        if payload.get("stat") != "OK":
            return None
        check_payload_date(payload, day, endpoint)
        fields = [str(f).strip() for f in payload.get("fields") or []]
        code, buy, sell = (field_index(fields, n, endpoint) for n in ("證券代號", "買進股數", "賣出股數"))
        sides.append({
            str(row[code]).strip(): (parse_int(row[buy]), parse_int(row[sell])) for row in payload.get("data") or []
        })
    symbols = sorted(s for s in set().union(*sides) if is_listed_universe(s, market="TSE"))
    records = [_insti_record(s, day, tuple(v for side in sides for v in side.get(s, (0, 0)))) for s in symbols]
    return pl.DataFrame(records, schema=TABLE_DTYPES["institutional"]) if records else None


# ---------------------------------------------------------------- 融資融券

# MI_MARGN 欄名重複，只能依位置；這裡列出位置與該位置應有的欄名
_MARGN_LAYOUT = {2: "買進", 3: "賣出", 4: "現金償還", 5: "前日餘額", 6: "今日餘額",
                 8: "買進", 9: "賣出", 10: "現券償還", 11: "前日餘額", 12: "今日餘額"}


def parse_mi_margn(payload: dict, day: date) -> pl.DataFrame | None:
    """融資融券彙總（單位張 → 股）。"""
    table = _one_table(payload, day, "MI_MARGN", "代號")
    if table is None:
        return None
    fields, rows = table
    if len(fields) != 16 or any(fields[i] != name for i, name in _MARGN_LAYOUT.items()):
        raise UpstreamSchemaChanged(f"MI_MARGN 欄位版式改變：{fields}")
    records = []
    for row in rows:
        symbol = str(row[0]).strip()
        v = {i: parse_int(row[i]) for i in _MARGN_LAYOUT}
        if v[6] != v[5] + v[2] - v[3] - v[4] or v[12] != v[11] + v[9] - v[8] - v[10]:
            raise UpstreamSchemaChanged(f"MI_MARGN {day} {symbol} 的餘額恆等式不成立，欄位可能已改版")
        if not is_listed_universe(symbol, market="TSE"):
            continue
        lot = lot_shares(symbol)
        records.append({
            "symbol": symbol, "date": day, "margin_balance": v[6] * lot, "margin_buy": v[2] * lot,
            "margin_sell": v[3] * lot, "short_balance": v[12] * lot, "short_sell": v[9] * lot,
            "short_cover": v[8] * lot, "source": "twse",
        })
    return pl.DataFrame(records, schema=TABLE_DTYPES["margin"], strict=False)


# ---------------------------------------------------------------- 發行股數


def issued_shares_frame(rows: Iterable[tuple[str, object]], day: date, market: str, source: str) -> pl.DataFrame:
    """(代號, 官方發行股數) → `issued_shares` schema（上櫃 adapter 共用）。

    只留入庫宇宙；股數 ≤ 0 或不是整數的列剔除並記一筆警告。
    """
    records, dropped = [], []
    for symbol, value in rows:
        if not is_listed_universe(symbol, market=market):
            continue
        text = str(value).replace(",", "").strip()
        if not text.isdecimal() or int(text) == 0:
            dropped.append(symbol)
            continue
        records.append(
            {"symbol": symbol, "market": market, "date": day, "shares_issued": int(text), "source": source}
        )
    if dropped:
        log_event(_log, "WARNING", "issued_shares_dropped",
                  f"{source} {day} 發行股數剔除 {len(dropped)} 列（≤ 0 或非整數）：{dropped[:10]}",
                  source=source, trade_date=day, rows=len(dropped))
    return pl.DataFrame(records, schema=TABLE_DTYPES["issued_shares"])


def parse_mi_qfiis(payload: dict, day: date) -> pl.DataFrame | None:
    """MI_QFIIS（外資持股統計）的發行股數；依欄名解析（2008 年與 2012 年起欄數不同）。

    休市日回 `stat=OK` 但沒有列，尚未公布回「查詢日期大於可查詢最大日期」：兩者都回 None。
    """
    table = _one_table(payload, day, "MI_QFIIS", "證券代號")
    if table is None:
        return None
    fields, rows = table
    shares = field_index(fields, "發行股數", "MI_QFIIS")
    return issued_shares_frame(((str(row[0]).strip(), row[shares]) for row in rows), day, "TSE", "twse")
