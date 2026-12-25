"""登錄 → 積木目錄（`contracts/strategy_blocks.json`）。會載入積木本體，只給產生指令與測試用。"""

from __future__ import annotations

from kstock.backtest.blocks import library  # noqa: F401  載入就會登錄全部積木
from kstock.backtest.blocks.base import KINDS, REGISTRY, Block, Param
from kstock.backtest.panel.fields import EXECUTIONS, FIELDS

FILE_NAME = "strategy_blocks.json"

# 結果頁的名詞說明（計畫書 2.5）；id 對應 backtest_result 的欄位
METRICS = (
    ("net_profit_twd", "淨損益", "期末權益 − 期初資金，已扣手續費、證交稅與滑價"),
    ("total_return", "總報酬", "期末權益 ÷ 期初資金 − 1"),
    ("annual_return", "年化報酬", "（1＋總報酬）^（365.25 ÷ 日曆天數）− 1"),
    ("sharpe", "Sharpe", "日報酬平均 ÷ 標準差 × √252，無風險利率 0"),
    ("sortino", "Sortino", "日報酬平均 ÷ 下跌日的波動 × √252"),
    ("volatility", "年化波動", "日報酬標準差 × √252"),
    ("max_drawdown", "最大回撤", "逐日權益從先前高點回落的最大幅度"),
    ("longest_drawdown_days", "最長回撤", "從高點到再創新高（或期末）經過最久的日曆天數"),
    ("calmar", "Calmar", "年化報酬 ÷ 最大回撤"),
    ("excess_annual_return", "超額報酬", "年化報酬 − 同期間 TAIEX 報酬指數（含息）的年化報酬"),
    ("closed_trades", "完整交易", "已經賣出的買賣各一次算一筆；期末仍持有的另列"),
    ("win_rate", "逐筆勝率", "完整交易中，扣成本後賺錢的比例"),
    ("profit_factor", "獲利因子", "賺錢交易的獲利總和 ÷ 賠錢交易的虧損總和"),
    ("avg_holding_days", "平均持有", "完整交易從買進到賣出的交易日數平均"),
    ("exposure", "平均持股比重", "每日持股市值 ÷ 權益的平均"),
    ("turnover_annual", "年換手率", "（買進金額＋賣出金額）÷ 2 ÷ 平均權益 ÷ 年數"),
    ("total_cost_twd", "總成本", "手續費＋證交稅＋滑價；滑價已含在成交價裡"),
)


def _param(name: str, param: Param) -> dict:
    return {
        "name": name,
        "title": param.title,
        "type": param.type,
        "default": param.default,
        "min": param.min,
        "max": param.max,
        "step": param.step,
        "unit": param.unit,
        "choices": None if param.choices is None else [{"value": value, "title": title} for value, title in param.choices],
        "description": param.description,
    }


def _block(item: Block) -> dict:
    return {
        "id": item.id,
        "kind": item.kind,
        "title": item.title,
        "description": item.description,
        "fields": list(item.fields),
        "available": item.available,
        "params": [_param(name, param) for name, param in item.params.items()],
        "ordered": [list(pair) for pair in item.ordered],
    }


def build_catalog() -> dict:
    blocks = sorted(REGISTRY.values(), key=lambda item: (KINDS.index(item.kind), item.id))
    return {
        "schema_version": 1,
        "fields": [
            {"id": name, "title": f.title, "available": f.available, "available_text": f.available_text, "source": f.table}
            for name, f in FIELDS.items()
        ],
        "executions": [{"id": name, "title": title, "accepts": list(accepts)} for name, (title, accepts) in EXECUTIONS.items()],
        "blocks": [_block(item) for item in blocks],
        "metrics": [{"id": id_, "title": title, "definition": definition} for id_, title, definition in METRICS],
    }
