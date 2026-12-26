"""不計算的指令：`new`、`list`、`fields`、`status`。"""

from __future__ import annotations

import argparse
import inspect
import re
import shutil
from pathlib import Path

import polars as pl

from kstock.backtest.blocks.base import REGISTRY
from kstock.backtest.cli import store
from kstock.backtest.cli.config import CONFIG_NAMES, read, strategies_dir, strategy_names
from kstock.backtest.cli.session import backtests_dir
from kstock.backtest.cli.text import Say, Table, number, percent, plain, share, table_text
from kstock.backtest.panel.fields import ATTRIBUTES, EXECUTIONS, FIELDS
from kstock.backtest.strategy import ta
from kstock.backtest.strategy.errors import StrategyProblem
from kstock.backtest.strategy.loader import SETTINGS
from kstock.config.settings import Settings
from kstock.models.schema import TABLE_DATE_COLUMN
from kstock.storage.parquet import ParquetStore

_TABLES = {
    "daily": "日K（價格、成交量）", "adj_event": "除權息、減資、分割", "index_daily": "指數（TAIEX 含息報酬）", "institutional": "三大法人",
    "margin": "融資融券", "issued_shares": "發行股數（市值）", "monthly_revenue": "月營收（所屬月份）",
    "instrument": "股票清單",
}

TEMPLATES = Path(__file__).parent / "templates"


def new(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    if not re.fullmatch(r"\w[\w-]{0,59}", args.strategy):
        raise StrategyProblem(f"名稱只能用文字、數字、底線與連字號，最多 60 個字；收到「{args.strategy}」")
    folder = strategies_dir(settings) / args.strategy
    if folder.exists():
        raise StrategyProblem(f"{folder} 已經存在，請換一個名稱")
    folder.mkdir(parents=True)
    for path in sorted((TEMPLATES / args.template).iterdir()):
        if path.is_file():
            shutil.copyfile(path, folder / path.name)
    print(f"已建立 {folder}")
    print("  strategy.py  買賣規則與參數")
    print("  config.toml  股票、期間、資金與成本")
    print(f"現在就能跑：kbt run {args.strategy}")
    return 0


def list_strategies(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    names = strategy_names(settings)
    if not names:
        print(f"{strategies_dir(settings)} 裡還沒有策略；用 kbt new <名稱> 建立")
        return 0
    latest = {}
    for run in store.history(settings):
        latest.setdefault(run.meta["strategy"], run)
    rows = []
    for name in names:
        run = latest.get(name)
        shown = run.meta["headline"] if run else {}
        rows.append([
            name, _stocks(strategies_dir(settings) / name), run.id if run else "還沒有跑過", percent(shown.get("annual_return")),
            percent(shown.get("excess_annual_return")), number(shown.get("sharpe")), share(shown.get("max_drawdown")),
        ])
    print("\n".join(table_text(Table(["策略", "股票", "最近一次結果", "淨年化", "超額", "Sharpe", "最大回撤"], rows, frozenset({1, 2})), indent="")))
    print("\n報酬已扣成本；超額是與 TAIEX 含息報酬指數相比。最佳化顯示的是保留期的數字。")
    return 0


def _stocks(folder: Path) -> str:
    """設定檔有錯時照樣列出策略，並指出要先修設定。"""
    path = folder / CONFIG_NAMES[0]
    if not path.is_file():
        return "沒有 config.toml"
    try:
        symbols = read(path)["stocks"].get("symbols", "沒有設定")
    except StrategyProblem:
        return "config.toml 有錯"
    if not isinstance(symbols, list):
        return str(symbols)
    return "、".join(map(str, symbols[:3])) + (f" 等 {len(symbols)} 檔" if len(symbols) > 3 else "")


def fields(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    print('data["欄位"]：日期 × 股票 的矩陣，沒有資料的格子是 NaN；名稱前面有 data. 的直接照寫')
    rows = []
    for name, field in FIELDS.items():
        first = "same_close" if field.available in EXECUTIONS["same_close"][1] else "next_open"
        rows.append([f"data.{name}" if name in ATTRIBUTES else name, field.title, field.available_text, f"{first}（{EXECUTIONS[first][0].split('（')[0]}）"])
    print("\n".join(table_text(Table(["欄位", "內容", "何時可得", "最早可用的 [execution] price"], rows, frozenset({1, 2, 3})))))
    print("\ndata.members：當天在股票名單內為真。和其他股票比較時一定要用它排除名單外的股票。")
    print("\n出場設定：寫在策略類別、config.toml 的 [exits]，或 --set 名稱=數值；比率寫小數，10% 是 0.1")
    rows = []
    for name, setting in SETTINGS.items():
        param = setting.param
        what = REGISTRY[setting.block].description if setting.main else f"{setting.block} 的附屬參數：{param.title}"
        rows.append([name, "不用" if setting.main else plain(param.default), f"{plain(param.min)}～{plain(param.max)}", what])
    print("\n".join(table_text(Table(["名稱", "省略時", "可用範圍", "說明"], rows, frozenset({1, 2, 3})))))
    print("\nta 函式（也可以直接用 numpy）")
    rows = []
    for name in ta.__all__:
        found = getattr(ta, name)
        rows.append([f"ta.{name}({', '.join(inspect.signature(found).parameters)})", inspect.getdoc(found).replace("\n", " ")])
    print("\n".join(table_text(Table(["寫法", "說明"], rows, frozenset({1})))))
    return 0


def status(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    parquet = ParquetStore(settings_=settings)
    version = parquet.data_version()
    print(f"行情資料夾：{settings.normalized_dir}")
    if version is None:
        raise StrategyProblem("這個資料夾沒有日K。行情在別的地方時，請設定環境變數 KSTOCK_DATA_DIR")
    print(f"資料版本：{version}")
    print(f"結果資料夾：{backtests_dir(settings)}")
    rows = []
    for table, title in _TABLES.items():
        files = parquet.normalized_files(table)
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
