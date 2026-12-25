"""不計算的指令：`status`。"""

from __future__ import annotations

import argparse

import polars as pl

from kstock.backtest.cli.session import backtests_dir
from kstock.backtest.cli.text import Say, Table, table_text
from kstock.backtest.strategy.errors import StrategyProblem
from kstock.config.settings import Settings
from kstock.models.schema import TABLE_DATE_COLUMN
from kstock.storage.parquet import ParquetStore

_TABLES = {
    "daily": "日K（價格、成交量）", "adj_event": "除權息、減資、分割", "index_daily": "指數（TAIEX 含息報酬）", "institutional": "三大法人",
    "margin": "融資融券", "issued_shares": "發行股數（市值）", "instrument": "股票清單",
}


def status(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    store = ParquetStore(settings_=settings)
    version = store.data_version()
    print(f"行情資料夾：{settings.normalized_dir}")
    if version is None:
        raise StrategyProblem("這個資料夾沒有日K。行情在別的地方時，請設定環境變數 KSTOCK_DATA_DIR")
    print(f"資料版本：{version}")
    print(f"結果資料夾：{backtests_dir(settings)}")
    rows = []
    for table, title in _TABLES.items():
        files = store.normalized_files(table)
        column = TABLE_DATE_COLUMN.get(table)
        if not files:
            rows.append([title, "沒有資料", "", ""])
            continue
        count, first, last = 0, None, None
        for path in files:
            wanted = [pl.len(), *([pl.col(column).min().alias("a"), pl.col(column).max().alias("b")] if column else [])]
            found = pl.scan_parquet(path, hive_partitioning=False).select(wanted).collect().row(0)
            count += found[0]
            if column and found[1] is not None:
                first, last = min(first or found[1], found[1]), max(last or found[2], found[2])
        rows.append([title, str(first or "—"), str(last or "—"), f"{count:,}"])
    print("\n".join(["", *table_text(Table(["資料", "最早", "最晚", "列數"], rows))]))
    return 0
