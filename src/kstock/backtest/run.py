"""StrategySpec → backtest_result 契約文件。同 spec、同正本、同成本表的兩次結果逐位元相同。

口徑（AGENTS 評估規則、設計文件 D8）：t 日收盤訊號、t 日收盤（盤後定價）成交、t+1 起計損益；
訊號與報酬用向後復權價（含息；正本沒有任何復權事件資料時標為未含息），交易明細成交價為原始價；
主數字為淨績效；基準只用 TAIEX 報酬指數（含息），沒有就從缺。沒有成交價的日期不進序列。
「同標的買進持有」＝同一個引擎、部位恆為 1：同期間、同價格、同成本，與策略期末持倉一樣不計出場成本。
"""

from __future__ import annotations

from bisect import bisect_left
from datetime import date, timedelta

import polars as pl

from kstock.backtest import templates
from kstock.backtest.costs import CostError, load_cost_table
from kstock.backtest.data import BacktestInputError, MarketData, load_market
from kstock.backtest.engine import TRADING_DAYS, BacktestResult, run_backtest
from kstock.backtest.spec import SpecError, canonical_spec, check_spec, spec_hash
from kstock.backtest.trades import build_trades
from kstock.config.settings import Settings
from kstock.quality.price_jumps import describe
from kstock.serving.category import classify
from kstock.userstate import StrategySpec

_METRICS = ("total_return", "annual_return", "sharpe", "max_drawdown", "volatility")
_COVERAGE_SLACK = timedelta(days=92)  # 全市場的除權息事件每一季都有
_EDGE_SLACK = timedelta(days=10)  # 要求的起訖日與實際有價日的容許差（假日）
_GAP = timedelta(days=30)
_BENCHMARK_MISSING_RATIO = 100  # 基準缺日超過 1/100 就從缺
_ACTIVE_BOND_EXEMPT = date(2027, 1, 1)

_FIXED_LIMITATIONS = (
    "漲跌停鎖死時無法成交未建模：一律假設訊號日收盤價（盤後定價）可成交。",
    "手續費每筆最低 20 元未建模；手續費按法定上限 0.1425%（未計券商折扣）。",
    "整張／零股限制與流動性衝擊未建模：假設任意金額都能全額進出；處置股、全額交割股的成交限制亦未建模。",
    "單一標的回測：標的由使用者事後挑選，含倖存者偏差與選股偏差，不能推論到其他股票。",
    "參數由使用者指定、未做樣本外驗證；反覆調參後挑最好的一組會高估績效。",
    "指標暖機與模板持倉狀態沿用起始日以前的資料；起始日狀態為持有時，以起始日收盤價進場。",
)


def _metrics(result: BacktestResult) -> dict:
    """指標值原樣取自引擎；`trade_count`＝部位變動次數、`win_rate`＝持倉相關日的正報酬比例。"""
    held = result.positions[1:]
    exposure = sum(p != 0 for p in held) / len(held)
    return {
        **{name: getattr(result, name) for name in _METRICS},
        "trade_count": result.trade_count,
        "win_rate": result.win_rate if exposure else None,
        "exposure": exposure,
    }


def _benchmark(dates: list[date], index: dict[date, float]) -> tuple[BacktestResult | None, list, list[str]]:
    """回傳 (買進持有的引擎結果, 淨值欄, 限制標註)。不以其他指數或等權替代。"""
    empty: list = [None] * len(dates)
    label = "TAIEX 報酬指數（含息）"
    if not index:
        return None, empty, [f"基準從缺：正本沒有 {label}資料（不以未含息指數或宇宙等權替代）。"]
    if dates[0] not in index or dates[-1] not in index:
        span = f"{min(index).isoformat()}～{max(index).isoformat()}"
        return None, empty, [f"基準從缺：{label}未涵蓋回測期間（指數資料 {span}）。"]
    missing = sum(day not in index for day in dates)
    if missing > max(1, len(dates) // _BENCHMARK_MISSING_RATIO):
        return None, empty, [f"基準從缺：{label}在回測期間缺 {missing} 個交易日。"]
    values, last = [], index[dates[0]]
    for day in dates:
        last = index.get(day, last)
        values.append(last)
    held = run_backtest([1] * len(values), values, fee_rate=0.0, tax_rate=0.0)
    curve = [equity if day in index else None for day, equity in zip(dates, held.equity, strict=True)]
    notes = [f"{label}缺 {missing} 個交易日，缺日沿用前一日指數值。"] if missing else []
    return held, curve, notes


def _adjustment_notes(market: MarketData, dates: list[date]) -> list[str]:
    if market.event_coverage is None:
        return ["無復權事件資料，報酬未含息／未處理減資分割。"]
    first, last = market.event_coverage
    notes = ["價格依 adj_event 表復權；普通股仍超過漲跌幅上限的跳動以 0 計並逐筆列出；ETF 不做這項判定。"]
    if first > dates[0] + _COVERAGE_SLACK:
        notes.append(f"復權事件資料僅自 {first.isoformat()} 起：之前的除權息、減資未反映（該段報酬未含息）。")
    if last < dates[-1] - _COVERAGE_SLACK:
        notes.append(f"復權事件資料僅至 {last.isoformat()}：之後的除權息、減資未反映。")
    if not any(dates[0] < day <= dates[-1] for day in market.symbol_events):
        notes.append("本標的在期間內沒有除權息／減資事件紀錄；若實際有配息，報酬未含息。")
    return notes


def _anomaly_notes(market: MarketData, dates: list[date]) -> list[str]:
    """B8、B10：排除與歸零的資料逐筆列出。"""
    notes = []
    if market.pre_listing:
        notes.append(f"已排除 {market.pre_listing} 列早於第一筆官方行情的資料（興櫃時期為議價成交，不是上市櫃價格）。")
    notes += [describe(jump) for jump in market.jumps if dates[0] < jump["date"] <= dates[-1]]
    return notes


def _cost_notes(spec: StrategySpec, market: MarketData, category: str, dates: list[date], applied: list) -> list[str]:
    notes = []
    automatic = classify(spec.symbol, market.industry)
    if not market.in_instrument:
        notes.append("instrument 表查無此代碼，成本以股票稅率計（保守）。")
    if spec.cost.category_override and spec.cost.category_override != automatic:
        notes.append(f"成本類別由使用者指定為 {category}（依 instrument 判定為 {automatic}）。")
    for item in applied:
        if item["status"] == "pending_legislation":
            notes.append(
                f"成本含 pending_legislation 區段（稅制尚未定案的假設）：{item['effective_from']} 起"
                f" {category} 證交稅以 {item['sell_tax_rate']:.2%} 計。"
            )
    active_bond = automatic == "etf" and category == "etf" and spec.symbol.endswith("D")
    if active_bond and dates[-2] >= _ACTIVE_BOND_EXEMPT:
        notes.append("主動式債券 ETF（尾碼 D）2027-01-01 起停徵證交稅，本結果仍以 0.1% 計，成本高估。")
    return notes


def _sample_notes(spec: StrategySpec, market: MarketData, dates: list[date], pending_exit: bool) -> list[str]:
    notes = []
    start, end = date.fromisoformat(spec.start), date.fromisoformat(spec.end)
    if len(dates) < TRADING_DAYS:
        notes.append(f"樣本期間短於一年（{len(dates)} 個交易日）：年化報酬與 Sharpe 不具參考意義。")
    if dates[0] - start > _EDGE_SLACK:
        notes.append(f"第一個有成交價的日期是 {dates[0].isoformat()}，晚於要求的起始日。")
    if end - dates[-1] > _EDGE_SLACK:
        notes.append(f"最後一個有成交價的日期是 {dates[-1].isoformat()}，早於要求的結束日。")
    unpriced = sum(dates[0] <= day <= dates[-1] for day in market.unpriced)
    if unpriced:
        notes.append(
            f"期間內 {unpriced} 個交易日沒有成交價（停牌或有量無價），已自序列剔除："
            "不產生訊號、不計報酬，恢復交易日的報酬以前一個有價日收盤計。"
        )
    gaps = sum(b - a > _GAP for a, b in zip(dates, dates[1:]))
    if gaps:
        notes.append(f"期間內有 {gaps} 段超過 30 天的無成交缺口（停牌或代碼重用等）：缺口後的報酬以缺口前最後收盤計。")
    if pending_exit:
        notes.append("最後一根收盤出現出場訊號：引擎於下一根才記帳，本結果視為持倉中（未計出場成本）。")
    return notes


def run_strategy(spec: StrategySpec, settings: Settings) -> dict:
    """執行一次回測；做不了時 raise `BacktestInputError`（訊息可給使用者看）。"""
    try:
        check_spec(spec, settings.contracts_dir)
    except SpecError as exc:
        raise BacktestInputError(exc.reason, "invalid_spec") from None
    market = load_market(settings, spec.symbol, date.fromisoformat(spec.end))
    first = bisect_left(market.dates, date.fromisoformat(spec.start))
    dates = market.dates[first:]
    if len(dates) < 2:
        raise BacktestInputError(f"{spec.symbol} 在 {spec.start}～{spec.end} 內有成交價的交易日不足 2 天")

    # 訊號用全部歷史計算（暖機、持倉狀態）後裁切
    params = canonical_spec(spec)["params"]
    history = pl.Series("close", market.adjusted, dtype=pl.Float64)
    signals = templates.signals(spec.template, history, params, contracts_dir=settings.contracts_dir)[first:]
    raw, adjusted = market.raw[first:], market.adjusted[first:]

    category = spec.cost.category_override or classify(spec.symbol, market.industry)
    table = load_cost_table(settings.contracts_dir)
    try:
        fees, taxes = table.bar_rates(category, dates)
        applied = table.applied(category, dates, slippage_bps=spec.cost.slippage_bps)
    except CostError as exc:
        raise BacktestInputError(str(exc)) from None
    slippage = spec.cost.slippage_bps / 10_000
    net = run_backtest(signals, adjusted, fee_rate=fees, tax_rate=taxes, slippage_rate=slippage)
    hold = run_backtest([1] * len(dates), adjusted, fee_rate=fees, tax_rate=taxes, slippage_rate=slippage)
    gross = run_backtest(signals, adjusted, fee_rate=0.0, tax_rate=0.0)
    held, benchmark_curve, benchmark_notes = _benchmark(dates, market.benchmark)
    trades, pending_exit = build_trades(dates, raw, adjusted, signals, net.daily_returns)

    return {
        "schema_version": 1,
        "data_version": market.data_version,
        "spec_hash": spec_hash(spec),
        "symbol": spec.symbol,
        "category": category,
        "period": {"start": dates[0].isoformat(), "end": dates[-1].isoformat(), "bars": len(dates)},
        "conventions": {
            "execution": "signal_t_close_effective_t1",
            "returns": "unadjusted_price_return" if market.event_coverage is None else "backward_adjusted_total_return",
            "benchmark": "unavailable" if held is None else "taiex_total_return",
            "direction": "long_only",
        },
        "costs_applied": applied,
        "metrics": {
            "net": _metrics(net),
            "gross": _metrics(gross),
            "buy_and_hold": _metrics(hold),
            "benchmark": None if held is None else {name: getattr(held, name) for name in _METRICS},
            "excess_annual_return_net": None if held is None else net.annual_return - held.annual_return,
        },
        "equity": {
            "date": [day.isoformat() for day in dates],
            "net": net.equity,
            "gross": gross.equity,
            "buy_and_hold": hold.equity,
            "benchmark": benchmark_curve,
        },
        "trades": trades,
        "limitations": [
            *_adjustment_notes(market, dates),
            *_anomaly_notes(market, dates),
            *benchmark_notes,
            *_cost_notes(spec, market, category, dates, applied),
            *_sample_notes(spec, market, dates, pending_exit),
            *_FIXED_LIMITATIONS,
        ],
    }
