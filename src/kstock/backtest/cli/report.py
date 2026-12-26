"""一次回測的摘要；終端機、`report.md` 與 `kbt show` 用同一份內容。

順序依 `AGENTS.md` 的評估規則：口徑 → 含成本淨績效與大盤 → 交易 → 逐年 → 限制事項（一律全部列出）。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from kstock.backtest.cli.store import EXIT_REASONS
from kstock.backtest.cli.text import Section, Table, money, number, percent, plain, share

TIMEFRAMES = {"1d": "日線", "1w": "週線", "1mo": "月線"}
EXECUTIONS = {"next_open": "次日開盤", "next_close": "次日收盤", "same_close": "當日收盤（盤後定價）"}
CATEGORIES = {"stock": "股票", "etf": "ETF", "etn": "ETN", "bond_etf": "債券 ETF"}
_EXITS = {  # 主設定 → 說明；用到的附屬參數不在裡面時（最佳化正在搜尋它）寫「搜尋中」
    "stop_loss": "停損 {stop_loss:.1%}", "take_profit": "停利 {take_profit:.1%}", "trailing_stop": "移動停損 {trailing_stop:.1%}",
    "max_hold": "最長持有 {max_hold} 個交易日", "rank_out": "跌出前 {rank_out} 名就賣",
    "breakeven": "漲過 {breakeven:.1%} 後跌回保本線就賣",
    "stale_exit": "抱滿 {stale_exit} 個交易日、最高漲幅不到 {stale_exit_gain:.1%}，回到保本線就賣",
    "profit_lock": "漲過 {profit_lock:.1%} 後從最高價回落 {profit_lock_trail:.1%} 就賣",
    "atr_stop": "跌破成本 − {atr_stop:g} × ATR（{atr_stop_days} 日）就賣",
    "atr_trail": "跌破最高價 − {atr_trail:g} × ATR（{atr_trail_days} 日）就賣",
    "time_exit": "抱滿 {time_exit} 個交易日、獲利不到 {time_exit_gain:.1%} 就賣",
}


class _Searching:
    """正在搜尋的參數：怎麼排版都是同一句話。"""

    def __format__(self, _: str) -> str:
        return "（搜尋中）"


def exits_text(exits: Mapping[str, Any]) -> str:
    given = defaultdict(_Searching, exits)
    listed = [text.format_map(given) for name, text in _EXITS.items() if exits.get(name)]
    return "、".join(listed) or "無"


def execution_text(execution: Mapping[str, Any]) -> str:
    """成交時點、滑價與漲跌停；`price_limits` 是後來才有的設定，舊結果沒有這一欄。"""
    limits = "模擬漲跌停" if execution.get("price_limits") else "不模擬漲跌停"
    return f"{EXECUTIONS[execution['price']]}；滑價 {execution['slippage_bps']:g} bps；{limits}"


def sizing_text(config: Mapping[str, Any], fields: Mapping[str, Any]) -> str:
    """每檔買多少；`fields` 的鍵是策略寫了哪些方法。"""
    if "weight" not in fields:
        return "平均分配"
    limit = config.get("max_weight")
    return "平均的一份 × weight 的倍數，" + (f"單檔買進不超過權益的 {limit:.1%}" if limit else "沒有設單檔上限")


def params_text(params: Mapping[str, Any]) -> str:
    return "、".join(f"{name}={plain(value)}" for name, value in params.items()) or "無"


def conventions(meta: Mapping[str, Any], config: Mapping[str, Any]) -> list[str]:
    """回測與最佳化共用的口徑。"""
    execution, cost = config["execution"], config["cost"]
    git = meta["git"]
    version = f"{git['commit'][:8]}{'（有未提交的修改）' if git['dirty'] else ''}" if git else "不明"
    return [
        f"策略：{meta['strategy']}（{meta['title']}，{TIMEFRAMES[meta['timeframe']]}）",
        f"成交：{execution_text(execution)}；每 {execution['lot']:,} 股為單位",
        f"成本：手續費 0.1425% × {cost['commission_discount']:g}，每筆最低 {cost['min_commission_twd']:g} 元；證交稅依類別與日期查表",
        f"資金：{money(config['capital_twd'])} 元，最多同時持有 {config['max_positions']} 檔，{sizing_text(config, meta['fields'])}{'' if 'weight' in meta['fields'] else _idle(config)}",
        f"資料版本：{meta['data_version']}；程式版本：{version}",
        f"執行：{meta['created_at']}，指令 {meta['command']}",
    ]


def notes(meta: Mapping[str, Any], config: Mapping[str, Any]) -> list[str]:
    """策略檢查的提醒，加上 CLI 才知道的事。"""
    symbols, slots = config["stocks"]["symbols"], config["max_positions"]
    if "rank" in meta["fields"] or (isinstance(symbols, list) and len(symbols) <= slots):
        return meta["notes"]
    return [*meta["notes"], "沒有寫 rank：名額不足時依代碼由小到大買進，會偏向代碼小的股票（多為傳統產業）；請加上 rank 決定先買哪一檔。"]


def _idle(config: Mapping[str, Any]) -> str:
    """指定的股票比持有檔數少時，資金用不完；最容易發生在只測一檔。"""
    symbols, slots = config["stocks"]["symbols"], config["max_positions"]
    if not isinstance(symbols, list) or len(symbols) >= slots:
        return ""
    return f"（只指定 {len(symbols)} 檔，最多只用到 {len(symbols) / slots:.0%} 的資金；要全部投入請把 max_positions 改成 {len(symbols)}）"


def _taxes(costs: list[dict[str, Any]]) -> str:
    rates: dict[str, list[str]] = {}
    for cost in costs:
        known = rates.setdefault(CATEGORIES[cost["category"]], [])
        if (text := f"{cost['sell_tax_rate']:.2%}") not in known:
            known.append(text)
    return "、".join(f"{name} {'→'.join(values)}" for name, values in rates.items())


def sections(meta: Mapping[str, Any], config: Mapping[str, Any], result: Mapping[str, Any]) -> list[Section]:
    period, universe = result["period"], result["universe"]
    return [
        Section(
            "口徑",
            [
                *conventions(meta, config),
                f"股票：{universe['label']}；期間內可買 {universe['symbols']:,} 檔，買過 {universe['traded']:,} 檔",
                f"期間：{period['start']}～{period['end']}（{period['bars']:,} 個交易日）",
                f"參數：{params_text(config['params'])}",
                f"出場設定：{exits_text(config['exits'])}",
                f"賣出證交稅率：{_taxes(result['costs_applied'])}",
            ],
        ),
        Section("淨績效（已扣手續費、證交稅與滑價）", [_performance(result)]),
        Section("交易", _trades(result)),
        Section("逐年", [_yearly(result["yearly"])]),
        Section("注意與限制", [*notes(meta, config), *_anomalies(result["anomalies"]), *result["limitations"]]),
    ]


def _performance(result: Mapping[str, Any]) -> Table:
    metrics = result["metrics"]
    curves = [("策略", metrics["net"]), ("TAIEX 含息報酬指數", metrics["benchmark"])]
    if metrics["buy_and_hold"]:
        curves.append(("買進後一直持有", metrics["buy_and_hold"]))
    capital = result["capital_twd"]
    rows = [
        [
            name, percent(m["annual_return"]), number(m["sharpe"]), share(m["max_drawdown"]), percent(m["total_return"]),
            f"{capital * m['total_return']:+,.0f}",
        ] if m else [name, *["—"] * 5]
        for name, m in curves
    ]
    base = metrics["benchmark"]
    net = metrics["net"]
    rows.insert(
        2,
        ["超額（策略 − TAIEX）", percent(metrics["excess_annual_return"]), "", "", percent(net["total_return"] - base["total_return"]) if base else "—", ""],
    )
    return Table(["", "年化", "Sharpe", "最大回撤", "總報酬", "淨損益（元）"], rows)


def _trades(result: Mapping[str, Any]) -> list[str]:
    orders, net = result["orders"], result["metrics"]["net"]
    out = [
        f"完整交易 {orders['closed_trades']:,} 筆，期末仍持有 {orders['open_positions']} 檔",
        f"勝率 {share(orders['win_rate'])}、獲利因子 {number(orders['profit_factor'])}、平均每筆 {percent(orders['avg_return'], 2)}、"
        f"平均持有 {number(orders['avg_holding_days'], 1)} 個交易日",
        f"年換手率 {number(net['turnover_annual'], 1)} 倍、平均持股比重 {share(net['exposure'])}{_largest(net)}",
        f"總成本 {money(net['total_cost_twd'])} 元（手續費 {money(net['commission_twd'])}、證交稅 {money(net['tax_twd'])}、滑價 {money(net['slippage_twd'])}）",
    ]
    if reasons := result["exit_reasons"]:
        out.append("賣出原因：" + "、".join(f"{EXIT_REASONS[r['reason']]} {r['count']:,} 筆（{r['net_profit_twd']:+,.0f} 元）" for r in reasons))
    limited = result["conventions"].get("price_limits", False)
    missed = {"現金不足": orders["unfilled_cash"], "不足一個交易單位": orders["unfilled_lot"]}
    if limited:
        missed["開在漲停買不到" if result["conventions"]["execution"] == "next_open" else "收在漲停買不到"] = orders["unfilled_limit_up"]
    if total := sum(missed.values()):
        out.append(f"有訊號但沒買成 {total:,} 次：" + "、".join(f"{name} {count:,}" for name, count in missed.items()))
    if limited:
        out.append(f"因跌停而延後賣出 {orders['delayed_limit_down']:,} 筆")
    return out


def _largest(net: Mapping[str, Any]) -> str:
    """舊結果沒有這個數字。"""
    value = net.get("max_position_weight")
    return "" if value is None else f"、單檔最高占權益 {share(value)}（收盤市值，含買進後的漲跌）"


def _yearly(rows: list[dict[str, Any]]) -> Table:
    return Table(
        ["年", "策略", "TAIEX 含息", "超額", "最大回撤", "完整交易"],
        [
            [
                f"{row['year']}{'（不足一年）' if row['partial'] else ''}", percent(row["net_return"]), percent(row["benchmark_return"]),
                percent(row["excess_return"]), share(row["max_drawdown"]), f"{row['closed_trades']:,}",
            ]
            for row in rows
        ],
    )


def _anomalies(rows: list[dict[str, Any]]) -> list[str]:
    """無法解釋的價格跳動以 0 報酬計；持有期間遇到的逐筆列出。"""
    if not rows:
        return []
    held = [row for row in rows if row["held"]]
    out = [f"可買的股票有 {len(rows)} 次無法解釋的價格跳動，當天報酬以 0 計；其中 {len(held)} 次發生在持有期間。"]
    return out + [f"　持有期間：{r['symbol']} 在 {r['date']}，復權後 {r['adjusted_return']:+.1%}（{money(r['prev_close'])} → {money(r['close'])}）" for r in held]


def headline(result: Mapping[str, Any]) -> dict[str, Any]:
    """`history` 與 `list` 用的一行數字。"""
    net = result["metrics"]["net"]
    return {
        **{name: net[name] for name in ("annual_return", "sharpe", "max_drawdown", "total_return")},
        "excess_annual_return": result["metrics"]["excess_annual_return"],
        "closed_trades": result["orders"]["closed_trades"],
    }
