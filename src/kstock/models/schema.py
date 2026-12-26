"""標準 Normalized Schema（資料進 Parquet 前的統一格式）。"""

from __future__ import annotations

import polars as pl

DAILY_BAR_COLUMNS = [
    "symbol",
    "market",
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume_shares",
    "turnover_twd",
    "trade_count",
    "source",
]

MINUTE_BAR_COLUMNS = [
    "symbol",
    "timestamp",
    "open",
    "high",
    "low",
    "close",
    "volume_shares",
    "turnover_twd",
    "source",
]

HOURLY_BAR_COLUMNS = [
    "symbol",
    "market",
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume_shares",
    "turnover_twd",
    "trade_count",
    "source",
]

# 15 分K（盤中看盤用，不進回測）。``complete`` 為 false 代表這根期間行情有缺漏。
BARS_15M_COLUMNS = [
    "symbol",
    "market",
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume_shares",
    "turnover_twd",
    "complete",
    "source",
]

TICK_COLUMNS = [
    "symbol",
    "timestamp",
    "price",
    "size_shares",
    "tick_type",
    "bid",
    "ask",
    "source",
]

INSTRUMENT_COLUMNS = [
    "symbol",
    "name",
    "market",
    "industry",
    "list_date",
    "delist_date",
    "status",
    "snapshot_date",
]

INSTITUTIONAL_COLUMNS = [
    "symbol",
    "date",
    "foreign_buy",
    "foreign_sell",
    "investment_trust_buy",
    "investment_trust_sell",
    "dealer_buy",
    "dealer_sell",
    "source",
]

MARGIN_COLUMNS = [
    "symbol",
    "date",
    "margin_balance",
    "margin_buy",
    "margin_sell",
    "short_balance",
    "short_sell",
    "short_cover",
    "source",
]

ADJ_EVENT_COLUMNS = [
    "symbol",
    "ex_date",
    "prev_close",
    "ref_price",
    "kind",
    "source",
]

CALENDAR_COLUMNS = [
    "date",
    "is_trading_day",
    "market",
    "note",
    "source",
]

INDEX_DAILY_COLUMNS = [
    "index_id",
    "date",
    "open",
    "high",
    "low",
    "close",
    "source",
]

# 每日發行股數（市值排名用）；``market`` 是該日的掛牌市場。
ISSUED_SHARES_COLUMNS = [
    "symbol",
    "market",
    "date",
    "shares_issued",
    "source",
]

# 月營收（元）；``date`` 是所屬月份的第一天。``last_*`` 是同一份報表列的上月與去年當月，算增減率要用它們，
# 不能拿庫內前期的 ``revenue_twd``（2013 年起改為合併營收，口徑不同）。
# ``first_seen`` 是每日採集第一次看到這家公司的日期；回補的列為空。
MONTHLY_REVENUE_COLUMNS = [
    "symbol",
    "market",
    "date",
    "revenue_twd",
    "last_month_twd",
    "last_year_twd",
    "industry",
    "first_seen",
    "source",
]
# 法定申報期限：次月 10 日（遇休市順延到下一個交易日）
REVENUE_DUE_DAY = 10

# ``adj_event.kind`` 的值域：現金股利／股票股利／現金加股票／減資／分割或面額變更／其他。
# 用詞同契約 ``contracts/api/symbol_meta.schema.json``；storage 不檢查值域，由產生事件的 ingest 保證。
ADJ_KINDS = ("cash_dividend", "stock_dividend", "cash_and_stock", "capital_reduction", "split", "other")

# ``index_daily.index_id`` 的值域：加權指數、加權報酬指數、櫃買指數、櫃買報酬指數。
INDEX_IDS = ("TAIEX", "TAIEX_TRI", "TPEX", "TPEX_TRI")

TABLES = {
    "daily": DAILY_BAR_COLUMNS,
    "hourly": HOURLY_BAR_COLUMNS,
    "minute": MINUTE_BAR_COLUMNS,
    "bars_15m": BARS_15M_COLUMNS,
    "tick": TICK_COLUMNS,
    "instrument": INSTRUMENT_COLUMNS,
    "institutional": INSTITUTIONAL_COLUMNS,
    "margin": MARGIN_COLUMNS,
    "adj_event": ADJ_EVENT_COLUMNS,
    "calendar": CALENDAR_COLUMNS,
    "index_daily": INDEX_DAILY_COLUMNS,
    "issued_shares": ISSUED_SHARES_COLUMNS,
    "monthly_revenue": MONTHLY_REVENUE_COLUMNS,
}

# 每張入庫表的冪等鍵（也是正本檔內的排序順序）。minute／tick 尚無入庫路徑，不列。
TABLE_KEYS: dict[str, tuple[str, ...]] = {
    "daily": ("symbol", "date"),
    "hourly": ("symbol", "date"),
    "bars_15m": ("symbol", "date"),
    "institutional": ("symbol", "date"),
    "margin": ("symbol", "date"),
    "adj_event": ("symbol", "ex_date"),
    "calendar": ("date", "market"),
    "index_daily": ("index_id", "date"),
    "issued_shares": ("symbol", "date"),
    "monthly_revenue": ("symbol", "date"),
    "instrument": ("symbol",),
}

# 年分割與日期過濾用的欄位；instrument 沒有日期，走單檔參考表。
TABLE_DATE_COLUMN: dict[str, str] = {
    "daily": "date",
    "hourly": "date",
    "bars_15m": "date",
    "institutional": "date",
    "margin": "date",
    "adj_event": "ex_date",
    "calendar": "date",
    "index_daily": "date",
    "issued_shares": "date",
    "monthly_revenue": "date",
}

# 同鍵來源優先序（設計文件 D1）：數字大者勝，同級 last-wins，低級只能補洞。
# 表中沒有的來源（manual、test、空值…）一律為 0，彼此同級。正本裡已停用來源的舊列也在這一級：
# 官方照樣蓋得過；要接新的非官方來源寫 daily／institutional 前，先決定能不能讓它蓋掉這些舊列。
# ``fugle``、``mis`` 只出現在 bars_15m：同一根以 fugle（交易所逐筆彙整）為準，mis（輪詢快照組成）補洞。
SOURCE_PRIORITY: dict[str, int] = {"twse": 3, "tpex": 3, "fugle": 2, "shioaji": 1, "mis": 1}
# 官方來源的變體（例如 ``twse_openapi``）與官方同級。
OFFICIAL_SOURCE_PREFIXES = ("twse_", "tpex_")


def table_columns(table: str) -> list[str]:
    if table not in TABLES:
        raise KeyError(f"unknown table: {table}")
    return list(TABLES[table])


TABLE_DTYPES: dict[str, dict[str, pl.DataType]] = {
    "daily": {
        "symbol": pl.Utf8,
        "market": pl.Utf8,
        "date": pl.Date,
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "volume_shares": pl.Int64,
        "turnover_twd": pl.Float64,
        "trade_count": pl.Int64,
        "source": pl.Utf8,
    },
    "minute": {
        "symbol": pl.Utf8,
        "timestamp": pl.Datetime,
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "volume_shares": pl.Int64,
        "turnover_twd": pl.Float64,
        "source": pl.Utf8,
    },
    "hourly": {
        "symbol": pl.Utf8,
        "market": pl.Utf8,
        # 小時K 以「台北時間、無時區」的小時開始時間標記（例：2026-08-26 09:00）
        "date": pl.Datetime("us"),
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "volume_shares": pl.Int64,
        "turnover_twd": pl.Float64,
        "trade_count": pl.Int64,
        "source": pl.Utf8,
    },
    "bars_15m": {
        "symbol": pl.Utf8,
        "market": pl.Utf8,
        # 台北時間、無時區、K 棒開始時刻（09:00…13:15）；13:30 收盤撮合併入 13:15 那根
        "date": pl.Datetime("us"),
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "volume_shares": pl.Int64,
        "turnover_twd": pl.Float64,
        "complete": pl.Boolean,
        "source": pl.Utf8,
    },
    "tick": {
        "symbol": pl.Utf8,
        "timestamp": pl.Datetime,
        "price": pl.Float64,
        "size_shares": pl.Int64,
        "tick_type": pl.Utf8,
        "bid": pl.Float64,
        "ask": pl.Float64,
        "source": pl.Utf8,
    },
    "instrument": {
        "symbol": pl.Utf8,
        "name": pl.Utf8,
        "market": pl.Utf8,
        "industry": pl.Utf8,
        "list_date": pl.Date,
        "delist_date": pl.Date,
        "status": pl.Utf8,
        # TaiwanStockInfo 的「資料異動快照日」：活躍股日日更新（≈今天），
        # stale 舊列混有已下市/異動歷史 → 判定現活躍需以 max(snapshot_date) 近期為準
        "snapshot_date": pl.Date,
    },
    "institutional": {
        "symbol": pl.Utf8,
        "date": pl.Date,
        "foreign_buy": pl.Float64,
        "foreign_sell": pl.Float64,
        "investment_trust_buy": pl.Float64,
        "investment_trust_sell": pl.Float64,
        "dealer_buy": pl.Float64,
        "dealer_sell": pl.Float64,
        "source": pl.Utf8,
    },
    "margin": {
        "symbol": pl.Utf8,
        "date": pl.Date,
        "margin_balance": pl.Float64,
        "margin_buy": pl.Float64,
        "margin_sell": pl.Float64,
        "short_balance": pl.Float64,
        "short_sell": pl.Float64,
        "short_cover": pl.Float64,
        "source": pl.Utf8,
    },
    "adj_event": {
        "symbol": pl.Utf8,
        "ex_date": pl.Date,
        "prev_close": pl.Float64,
        "ref_price": pl.Float64,
        "kind": pl.Utf8,  # 值域見 ADJ_KINDS
        "source": pl.Utf8,
    },
    "calendar": {
        "date": pl.Date,
        "is_trading_day": pl.Boolean,
        "market": pl.Utf8,
        "note": pl.Utf8,
        "source": pl.Utf8,
    },
    "index_daily": {
        "index_id": pl.Utf8,  # 值域見 INDEX_IDS
        "date": pl.Date,
        # 報酬指數官方只公布收盤值，開高低為 null
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "source": pl.Utf8,
    },
    "issued_shares": {
        "symbol": pl.Utf8,
        "market": pl.Utf8,
        "date": pl.Date,
        "shares_issued": pl.Int64,  # 股（ETF 為受益權單位數）
        "source": pl.Utf8,
    },
    "monthly_revenue": {
        "symbol": pl.Utf8,
        "market": pl.Utf8,
        "date": pl.Date,  # 所屬月份的第一天
        "revenue_twd": pl.Int64,  # 可為負數
        "last_month_twd": pl.Int64,
        "last_year_twd": pl.Int64,
        "industry": pl.Utf8,
        "first_seen": pl.Date,
        "source": pl.Utf8,
    },
}


def empty_dataframe(table: str) -> pl.DataFrame:
    """回傳符合該表 typed schema 的空 DataFrame。"""
    return pl.DataFrame(schema=TABLE_DTYPES[table])


def validate_columns(df: pl.DataFrame, table: str) -> list[str]:
    expected = TABLES[table]
    missing = [c for c in expected if c not in df.columns]
    if missing:
        raise ValueError(f"{table} expected missing columns: {missing}")
    return expected
