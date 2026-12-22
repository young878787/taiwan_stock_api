"""TPEx（櫃買中心）新版網站的全市場逐日表（公開、免金鑰）。

`fetch` 只抓取、`parse_*` 只解析；`stat` 恆為 ok，沒有資料時表是空的（回 None 或空表），
休市與尚未公告由呼叫端依交易日曆判斷。欄位對照與版式差異見
docs/design/trading_terminal_endpoints.md。
"""

from __future__ import annotations

from datetime import date

import polars as pl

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
from kstock.adapters.twse import issued_shares_frame
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import UpstreamSchemaChanged

BASE_URL = "https://www.tpex.org.tw/www/zh-tw"
_PATHS = {
    "dailyQuotes": "afterTrading/dailyQuotes",
    "insti": "insti/dailyTrade",
    "margin": "margin/balance",
    "inx": "indexInfo/inx",
    "deListed": "company/deListed",
}
_DELISTED_PAGE = 500  # 不帶分頁參數只回 10 筆；單一年度遠低於此數
_QUOTE_COLUMNS = ("代號", "開盤", "最高", "最低", "收盤", "成交股數", "成交金額(元)", "成交筆數")
_INSTI_COLUMNS = ("foreign_buy", "foreign_sell", "investment_trust_buy", "investment_trust_sell",
                  "dealer_buy", "dealer_sell")


def fetch(client: OfficialClient, endpoint: str, day: date, base_url: str = BASE_URL) -> dict:
    """`endpoint` 為 dailyQuotes／insti／margin／inx（inx 按月，`day` 取該月任一日）。"""
    params = {"date": f"{day:%Y/%m/01}" if endpoint == "inx" else f"{day:%Y/%m/%d}", "response": "json"}
    if endpoint == "insti":
        params |= {"type": "Daily", "sect": "EW"}
    return client.get_json("tpex", endpoint, f"{base_url.rstrip('/')}/{_PATHS[endpoint]}", params)


def fetch_delisted(client: OfficialClient, year: int, base_url: str = BASE_URL) -> dict:
    """某年度的終止上櫃公司清單。"""
    params = {
        "date": str(year), "response": "json", "paging-table": "0", "paging-size": str(_DELISTED_PAGE),
        "paging-offset": "0", "paging-order": "0", "paging-dir": "asc",
    }
    return client.get_json("tpex", "deListed", f"{base_url.rstrip('/')}/{_PATHS['deListed']}", params)


def parse_delisted(payload: dict) -> list[dict]:
    """終止上櫃清單 → [{symbol, name, delist_date}]。欄位依位置：代號、名稱、日期（民國）。"""
    if payload.get("stat") != "ok":
        raise UpstreamSchemaChanged(f"deListed 回應 stat={payload.get('stat')!r}")
    table = payload["tables"][0] if payload.get("tables") else payload
    data, total = table.get("data"), table.get("totalCount")
    if data is None:
        raise UpstreamSchemaChanged("deListed 回應缺少 data")
    if total is not None and int(total) > len(data):
        raise UpstreamSchemaChanged(f"deListed 只回 {len(data)} 筆，共 {total} 筆（分頁參數失效？）")
    return [
        {"symbol": str(row[0]).strip(), "name": str(row[1]).strip(), "delist_date": parse_date(row[2])}
        for row in data
    ]


def _tables(payload: dict, day: date, endpoint: str, first_field: str) -> list[tuple[list[str], list[list]]]:
    """有列的表（早期行情另有「管理股票」表，呼叫端要全部合併）。"""
    if payload.get("stat") != "ok":
        return []
    tables = [t for t in matching_tables(payload, first_field, endpoint) if t[1]]
    if tables:
        check_payload_date(payload, day, endpoint)
    return tables


def parse_daily_quotes(payload: dict, day: date) -> pl.DataFrame | None:
    """上櫃行情（17／19 欄版式皆依欄名解析）；回應含權證，只留宇宙內代碼。"""
    tables = _tables(payload, day, "dailyQuotes", "代號")
    return daily_frame(tables, _QUOTE_COLUMNS, day, "OTC", "tpex") if tables else None


def parse_issued_shares(payload: dict, day: date) -> pl.DataFrame | None:
    """上櫃行情表附帶的「發行股數」欄（2007-04-23 起都有）。"""
    tables = _tables(payload, day, "dailyQuotes", "代號")
    if not tables:
        return None
    pairs = []
    for fields, rows in tables:
        code, shares = (field_index(fields, n, "tpex 行情表") for n in ("代號", "發行股數"))
        pairs += [(str(row[code]).strip(), row[shares]) for row in rows]
    return issued_shares_frame(pairs, day, "OTC", "tpex")


def parse_index_history(payload: dict, day: date) -> pl.DataFrame:
    """櫃買指數（按月）中 `day` 那一列的開高低收；沒有該日 → 空表。"""
    records = []
    if payload.get("stat") == "ok":
        for fields, rows in matching_tables(payload, "日期", "inx"):
            columns = [field_index(fields, n, "inx") for n in ("開市", "最高", "最低", "收市")]
            for row in rows:
                if parse_date(row[0]) == day:
                    open_, high, low, close = (parse_number(row[i]) for i in columns)
                    records.append({"index_id": "TPEX", "date": day, "open": open_, "high": high, "low": low,
                                    "close": close, "source": "tpex"})
    return pl.DataFrame(records, schema=TABLE_DTYPES["index_daily"])


# 24 欄版（2018-01-15 起）欄名重複：第 2～22 欄是 7 組（買進、賣出、買賣超）
_INSTI_24_TRIPLET = ("買進股數", "賣出股數", "買賣超股數")


def _insti_24(fields: list[str], row: list) -> tuple[int, ...]:
    groups = [tuple(parse_int(v) for v in row[start : start + 3]) for start in range(2, 23, 3)]
    foreign, foreign_dealer, foreign_all, trust, dealer_self, dealer_hedge, dealer = groups
    total = parse_int(row[23])
    if (
        foreign_all != tuple(map(sum, zip(foreign, foreign_dealer, strict=True)))
        or dealer != tuple(map(sum, zip(dealer_self, dealer_hedge, strict=True)))
        or total != foreign_all[2] + trust[2] + dealer[2]
    ):
        raise UpstreamSchemaChanged(f"櫃買三大法人 {row[0]} 的欄組恆等式不成立，欄位可能已改版")
    return (*foreign[:2], *trust[:2], *dealer[:2])


def _insti_16(fields: list[str], row: list) -> tuple[int, ...]:
    def value(name: str) -> int:
        return parse_int(row[field_index(fields, name, "insti")])

    foreign = value("外資及陸資買股數"), value("外資及陸資賣股數")
    trust = value("投信買進股數"), value("投信賣股數")
    dealer = tuple(
        value(f"自營商(自行買賣){side}股數") + value(f"自營商(避險){side}股數") for side in ("買", "賣")
    )
    nets = value("外資及陸資淨買股數"), value("投信淨買股數"), value("自營淨買股數")
    if dealer[0] - dealer[1] != nets[2] or value("三大法人買賣超股數") != sum(nets):
        raise UpstreamSchemaChanged(f"櫃買三大法人 {row[0]} 的買賣超恆等式不成立，欄位可能已改版")
    return (*foreign, *trust, *dealer)


def parse_insti(payload: dict, day: date) -> pl.DataFrame | None:
    """上櫃三大法人（2014-12-01 起）；口徑同上市：外資不含外資自營商、自營商＝自行＋避險。"""
    tables = _tables(payload, day, "insti", "代號")
    if not tables:
        return None
    fields, rows = tables[0]
    if len(fields) == 24:
        if tuple(fields[2:23]) != _INSTI_24_TRIPLET * 7 or "三大法人" not in fields[23]:
            raise UpstreamSchemaChanged(f"櫃買三大法人 24 欄版式改變：{fields}")
        parse_row = _insti_24
    else:
        parse_row = _insti_16
    records = []
    for row in rows:
        values = parse_row(fields, row)
        symbol = str(row[0]).strip()
        if is_listed_universe(symbol, market="OTC"):
            records.append({"symbol": symbol, "date": day,
                            **dict(zip(_INSTI_COLUMNS, values, strict=True)), "source": "tpex"})
    return pl.DataFrame(records, schema=TABLE_DTYPES["institutional"])


def parse_margin(payload: dict, day: date) -> pl.DataFrame | None:
    """上櫃融資融券餘額（單位張 → 股）。"""
    tables = _tables(payload, day, "margin", "代號")
    if not tables:
        return None
    fields, rows = tables[0]
    names = ("前資餘額(張)", "資買", "資賣", "現償", "資餘額", "前券餘額(張)", "券賣", "券買", "券償", "券餘額")
    columns = [field_index(fields, n, "margin") for n in names]
    records = []
    for row in rows:
        symbol = str(row[0]).strip()
        prev, buy, sell, repay, balance, s_prev, s_sell, s_cover, s_repay, s_balance = (
            parse_int(row[i]) for i in columns
        )
        if balance != prev + buy - sell - repay or s_balance != s_prev + s_sell - s_cover - s_repay:
            raise UpstreamSchemaChanged(f"櫃買融資融券 {day} {symbol} 的餘額恆等式不成立，欄位可能已改版")
        if not is_listed_universe(symbol, market="OTC"):
            continue
        lot = lot_shares(symbol)
        records.append({
            "symbol": symbol, "date": day, "margin_balance": balance * lot, "margin_buy": buy * lot,
            "margin_sell": sell * lot, "short_balance": s_balance * lot, "short_sell": s_sell * lot,
            "short_cover": s_cover * lot, "source": "tpex",
        })
    return pl.DataFrame(records, schema=TABLE_DTYPES["margin"], strict=False)
