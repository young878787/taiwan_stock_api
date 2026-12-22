"""除權息、減資、面額變更、ETF 分割的官方表解析（欄位對照見 docs/design/trading_terminal_endpoints.md §5）。

本模組只把回應 JSON 轉成 `adj_event` 列，不連網；抓取、同日合併與寫入在 `kstock.ingest.corporate`。
欄位一律依欄名取值（各年代欄數不同）。版式對不上時 raise `UpstreamSchemaChanged`。

kind 的判定：

- 除權息表依「權/息」欄：權＝stock_dividend、息＝cash_dividend、權息＝cash_and_stock。
- 除權包含現金增資（有償認股）。沒有無償配股的現金增資不是股利，標成 other：
  - 上櫃依「每仟股無償配股」＝0 且「現金增資股數」> 0（權、權息皆適用）。
  - 上市沒有這兩欄，只能辨認純「權」：官方公式「減除股利參考價＝(前收－息值)/(1＋無償配股率)」
    在息值 0 時等於前收，即代表沒有無償配股。上市「權息」列分不出配股與認股，依官方欄位。
  kind 只供顯示，復權因子只看價格。
- 減資 → capital_reduction；面額變更、ETF 分割與反分割 → split。

減資併現金增資時，參考價取「除權參考價」（官方公式：恢復買賣參考價再計入認股）。官方的漲停價依
恢復買賣參考價、跌停價依除權參考價，與除權息表的現金增資列（漲停依減除股利參考價、跌停依除權息
參考價）同一規則，即恢復買賣日就是除權日。

減資與分割表一列代表一個事件，但官方會把同一事件列多次（改名、重新公告；2015-03-20 的 3536 列三次，
早期公告沒有除權參考價）。同 (symbol, ex_date) 只收一列：有除權參考價者優先，其次取最後列。
除權息表不這樣處理：同日分列的現金與股票股利是兩個事件，由 `ingest.corporate` 合併。
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date

from kstock.obs import UpstreamSchemaChanged

# 宇宙（附錄 §7）：普通股、特別股、TDR、ETF、ETN、受益證券；權證、可轉債、封閉式基金等排除
INCLUDE_SYMBOL = re.compile(
    r"^(?:00[5-9]\d|00\d{3}[0-9A-Z]?|01\d{3}T|02\d{3}[0-9A-Z]|91\d{4}|[1-9]\d{3}(?:[A-Z]\d?)?)$"
)

# `115年12月18日`、`115/12/18`、`1150112` 三種民國日期
_ROC_DATE = re.compile(r"(\d{2,3})[年/]?(\d{2})[月/]?(\d{2})日?")
_NO_PRICE = ("", "--", "---")
_NO_DATA = "沒有符合條件的資料"

_TWSE = "https://www.twse.com.tw/rwd/zh"
_TPEX = "https://www.tpex.org.tw/www/zh-tw/bulletin"


def parse_roc_date(text: str) -> date:
    match = _ROC_DATE.fullmatch(text.strip())
    if not match:
        raise ValueError(f"無法解析民國日期：{text!r}")
    year, month, day = (int(part) for part in match.groups())
    return date(year + 1911, month, day)


def _number(value: object) -> float:
    """千分位字串或 JSON 數字 → float。"""
    number = float(str(value).replace(",", "").strip())
    if not math.isfinite(number):
        raise ValueError(f"不是有限數值：{value!r}")
    return number


def _price(value: object) -> float | None:
    """價格欄；缺值符號與 0 代表尚無參考價。"""
    if value is None or str(value).strip() in _NO_PRICE:
        return None
    number = _number(value)
    return number if number > 0 else None


def _code_kind(column: str, mapping: Mapping[str, str]) -> Callable[[Mapping[str, object]], str]:
    def kind(row: Mapping[str, object]) -> str:
        return mapping[str(row[column]).strip()]

    return kind


_twse_code_kind = _code_kind("權/息", {"權": "stock_dividend", "息": "cash_dividend", "權息": "cash_and_stock"})
_tpex_code_kind = _code_kind("權/息", {"除權": "stock_dividend", "除息": "cash_dividend", "除權息": "cash_and_stock"})


def _twse_ex_kind(row: Mapping[str, object]) -> str:
    kind = _twse_code_kind(row)
    if kind == "stock_dividend":
        previous = _price(row["除權息前收盤價"])
        if previous is not None and _price(row["減除股利參考價"]) == previous:
            return "other"
    return kind


def _tpex_ex_kind(row: Mapping[str, object]) -> str:
    kind = _tpex_code_kind(row)
    if kind != "cash_dividend" and _number(row["現金增資股數"]) > 0 and _number(row["每仟股無償配股"]) == 0:
        return "other"
    return kind


@dataclass(frozen=True)
class ParsedEvents:
    events: list[dict]  # 鍵同 adj_event 欄位
    skipped: list[tuple[str, date]]  # 宇宙內但官方尚未給參考價的 (symbol, ex_date)
    excluded: int  # 宇宙外代碼的列數
    revised: list[tuple[str, date]]  # 重複列舉且數值不同、只收一列的 (symbol, ex_date)


@dataclass(frozen=True)
class EventEndpoint:
    """一個官方事件端點。`available_from` 是查得到資料的起點；None＝起點早於該類事件出現。"""

    source: str  # twse／tpex
    name: str
    url: str
    symbol_column: str
    date_column: str
    prev_column: str
    ref_column: str
    kind_of: Callable[[Mapping[str, object]], str]
    available_from: date | None = None
    # 減資併現金增資時另有除權參考價（官方公式已含減資與認股），有值就以它為準
    override_column: str | None = None
    one_per_day: bool = False  # 同 (symbol, ex_date) 的多列是同一事件的重複公告
    extra_columns: tuple[str, ...] = ()

    def params(self, start: date, end: date) -> dict[str, str]:
        fmt = "%Y%m%d" if self.source == "twse" else "%Y/%m/%d"
        return {"startDate": start.strftime(fmt), "endDate": end.strftime(fmt), "response": "json"}

    def parse(self, payload: object) -> ParsedEvents:
        fields, data = self._table(payload)
        required = [self.symbol_column, self.date_column, self.prev_column, self.ref_column, *self.extra_columns]
        if self.override_column:
            required.append(self.override_column)
        if missing := [c for c in required if c not in fields]:
            raise self._changed(f"缺少欄位 {missing}")

        events: list[dict] = []
        listed: dict[tuple[str, date], tuple[int, bool]] = {}  # (symbol, ex_date) → (events 索引, 有除權參考價)
        revised: set[tuple[str, date]] = set()
        skipped: list[tuple[str, date]] = []
        excluded = 0
        for values in data:
            try:
                row = dict(zip(fields, values, strict=True))
                symbol = str(row[self.symbol_column]).strip()
                if not INCLUDE_SYMBOL.match(symbol):
                    excluded += 1
                    continue
                ex_date = parse_roc_date(str(row[self.date_column]))
                prev_close = _price(row[self.prev_column])
                ref_price = self._reference(row)
                if prev_close is None or ref_price is None:
                    skipped.append((symbol, ex_date))
                    continue
                event = {
                    "symbol": symbol,
                    "ex_date": ex_date,
                    "prev_close": prev_close,
                    "ref_price": ref_price,
                    "kind": self.kind_of(row),
                    "source": self.source,
                }
                if not self.one_per_day:
                    events.append(event)
                    continue
                key = (symbol, ex_date)
                overrides = self.override_column is not None and _price(row[self.override_column]) is not None
                if key not in listed:
                    listed[key] = (len(events), overrides)
                    events.append(event)
                    continue
                index, had_override = listed[key]
                if events[index] != event:
                    revised.add(key)
                if overrides >= had_override:
                    events[index], listed[key] = event, (index, overrides)
            except (KeyError, ValueError, TypeError) as exc:
                raise self._changed(f"資料列無法解析（{type(exc).__name__}: {exc}）") from exc
        return ParsedEvents(events, skipped, excluded, sorted(revised))

    def _reference(self, row: Mapping[str, object]) -> float | None:
        if self.override_column and (override := _price(row[self.override_column])) is not None:
            return override
        return _price(row[self.ref_column])

    def _table(self, payload: object) -> tuple[list[str], list[list]]:
        if not isinstance(payload, dict):
            raise self._changed("回應不是物件")
        stat = str(payload.get("stat", ""))
        if self.source == "twse":
            if stat != "OK":
                if _NO_DATA in stat:
                    return self._no_data_fields(), []
                raise self._changed(f"stat={stat!r}")
            table = payload
        else:
            tables = [t for t in payload.get("tables") or [] if t.get("fields")]
            if stat.lower() != "ok" or not tables:
                raise self._changed(f"stat={stat!r}、有欄名的表 {len(tables)} 張")
            table = tables[0]
        fields, data = table.get("fields"), table.get("data")
        if not isinstance(fields, list) or not isinstance(data, list):
            raise self._changed("缺少 fields／data")
        return fields, data

    def _no_data_fields(self) -> list[str]:
        columns = [self.symbol_column, self.date_column, self.prev_column, self.ref_column, *self.extra_columns]
        return columns + ([self.override_column] if self.override_column else [])

    def _changed(self, detail: str) -> UpstreamSchemaChanged:
        return UpstreamSchemaChanged(f"{self.source} {self.name} 版式不符：{detail}")


def _tpex_resume(name: str, ref_column: str = "恢復買賣開始參考價") -> EventEndpoint:
    """上櫃的面額變更與 ETF 分割表欄名相同。"""
    return EventEndpoint(
        "tpex",
        name,
        f"{_TPEX}/{name}",
        "證券代號",
        "恢復買賣日期",
        "最後交易日之收盤價格",
        ref_column,
        lambda row: "split",
        one_per_day=True,
    )


ENDPOINTS: dict[str, EventEndpoint] = {
    e.name: e
    for e in (
        EventEndpoint(
            "twse", "TWT49U", f"{_TWSE}/exRight/TWT49U", "股票代號", "資料日期", "除權息前收盤價", "除權息參考價",
            _twse_ex_kind, available_from=date(2003, 5, 5), extra_columns=("權/息", "減除股利參考價"),
        ),
        EventEndpoint(
            "tpex", "exDailyQ", f"{_TPEX}/exDailyQ", "代號", "除權息日期", "除權息前收盤價", "除權息參考價",
            _tpex_ex_kind, available_from=date(2008, 1, 1), extra_columns=("權/息", "每仟股無償配股", "現金增資股數"),
        ),
        EventEndpoint(
            "twse", "TWTAUU", f"{_TWSE}/reducation/TWTAUU", "股票代號", "恢復買賣日期", "停止買賣前收盤價格",
            "恢復買賣參考價", lambda row: "capital_reduction", available_from=date(2011, 1, 1),
            override_column="除權參考價", one_per_day=True,
        ),
        EventEndpoint(
            "tpex", "revivt", f"{_TPEX}/revivt", "股票代號", "恢復買賣日期", "最後交易日之收盤價格",
            "減資恢復買賣開始日參考價格", lambda row: "capital_reduction", available_from=date(2013, 1, 1),
            override_column="除權參考價", one_per_day=True,
        ),
        EventEndpoint(
            "twse", "TWTB8U", f"{_TWSE}/change/TWTB8U", "股票代號", "恢復買賣日期", "停止買賣前收盤價格",
            "恢復買賣參考價", lambda row: "split", one_per_day=True,
        ),
        _tpex_resume("pvChgRslt"),
        EventEndpoint(
            "twse", "TWTCAU", f"{_TWSE}/split/TWTCAU", "ETF代號", "恢復買賣日期", "停止買賣前收盤價格",
            "恢復買賣參考價", lambda row: "split", one_per_day=True,
        ),
        _tpex_resume("etfSplitRslt"),
        _tpex_resume("etfRvsRslt"),
    )
}
