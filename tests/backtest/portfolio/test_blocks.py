"""策略積木：目錄、參數檢查、沒有前視（截斷測試）、與指標及第一版引擎一致。"""

from __future__ import annotations

import json

import numpy as np
import polars as pl
import pytest
from portfolio_market import DAYS, SYMBOLS, copy_until, seed_everything
from portfolio_support import CONTRACTS, golden, make_settings, seed_market

from kstock import indicators
from kstock.backtest.blocks import kernels
from kstock.backtest.blocks.__main__ import render
from kstock.backtest.blocks.base import REGISTRY
from kstock.backtest.blocks.check import SpecError, label, resolve, spec_hash
from kstock.backtest.blocks.evaluate import Evaluator, StrategyError, compute
from kstock.backtest.engine import run_backtest
from kstock.backtest.panel import View, load_panel
from kstock.userstate.backtests.spec import StrategySpec

COSTS = json.loads((CONTRACTS / "cost_schedule.json").read_text(encoding="utf-8"))["entries"]
CUT = 200


def spec_of(**changes) -> dict:
    """補齊預設值的策略設定；預設為全部普通股、EMA 交叉。"""
    base = {
        "schema_version": 2,
        "universe": {"block": "all_common", "params": {}},
        "period": {"start": "2020-01-01", "end": "2020-12-31"},
        "entry": {"block": "ema_cross", "params": {"fast": 3, "slow": 8}},
        "exits": [{"block": "signal_off", "params": {}}],
        "portfolio": {"max_positions": 4},
        "capital_twd": 1_000_000.0,
    }
    return resolve(StrategySpec.model_validate({**base, **changes}), CONTRACTS)


_BUILT: dict[str, object] = {}  # 資料庫每個測試一個，所以只在第一次用到時建，之後共用面板


@pytest.fixture
def panel(tmp_path_factory):
    if "full" not in _BUILT:
        settings, cut = (make_settings(tmp_path_factory.mktemp(name)) for name in ("full", "cut"))
        days = seed_everything(settings)
        copy_until(settings, cut, days[CUT - 1])
        _BUILT.update(full=load_panel(settings), cut=load_panel(cut))
    return _BUILT["full"]


@pytest.fixture
def truncated(panel):
    return _BUILT["cut"]


# ---------------------------------------------------------------- 目錄


def test_catalog_is_generated_from_the_code():
    """失敗時重產：uv run python -m kstock.backtest.blocks"""
    assert (CONTRACTS / "strategy_blocks.json").read_text(encoding="utf-8") == render()


# ---------------------------------------------------------------- V3 沒有前視


@pytest.mark.parametrize("name", sorted(name for name, block in REGISTRY.items() if not block.setting))
def test_blocks_never_look_ahead(panel, truncated, name):
    """用「只有前 200 天資料」重算，前 200 天的結果必須完全相同。"""
    block = REGISTRY[name]
    small = {"int": 5, "float": None}
    params = {key: small.get(param.type) or param.default for key, param in block.params.items()}
    params |= {"short": 2, "mid": 4, "long": 8} if name == "ma_bull" else {}
    params |= {"fast": 3, "slow": 6} if "slow" in params else {}
    params |= {"symbols": ["1101", "0050"]} if "symbols" in params else {}
    params |= {"low": 2.0, "high": 8.0} if name == "mcap_range" else {}
    states = [np.asarray(p.close > 60) if block.kind == "exit" else None for p in (panel, truncated)]
    full, cut = (compute(block, View(p), params, s) for p, s in zip((panel, truncated), states, strict=True))
    np.testing.assert_array_equal(full[:CUT], cut)
    if block.kind != "ranking" and name != "all_common":
        assert 0 < full.sum() < full.size  # 有成立也有不成立，測試才有意義


@pytest.mark.parametrize("timeframe", ["1d", "1w"])
def test_whole_backtest_never_looks_ahead(panel, truncated, timeframe):
    """完整回測：截斷日以前的每日權益與已結束的交易完全相同。"""
    spec = spec_of(
        timeframe=timeframe,
        filters=[{"block": "min_turnover", "params": {"days": 5, "amount": 1e6}}],
        ranking={"block": "momentum", "params": {"days": 10}},
        exits=[{"block": "signal_off", "params": {}}, {"block": "stop_loss", "params": {"pct": 0.06}}, {"block": "atr_stop", "params": {"days": 5}},
               {"block": "atr_trail", "params": {"days": 5}}, {"block": "breakeven", "params": {"pct": 0.05}}, {"block": "rank_out", "params": {"n": 8}}],
    )
    outcomes = []
    for source in (panel, truncated):
        evaluator = Evaluator(source, COSTS)
        outcomes.append(evaluator.prepare(spec, 0, len(source.days) - 1).run())
    # 截斷資料最後一週還沒走完，訊號不算；最後 20 天無法判斷是否下市
    until = CUT - 20
    full, cut = outcomes
    np.testing.assert_array_equal(full.equity[:until], cut.equity[:until])
    closed = [o.trades[(o.trades["exit_row"] >= 0) & (o.trades["exit_row"] < until)] for o in outcomes]
    assert closed[0].size > 10 and closed[0].tobytes() == closed[1].tobytes()


# ---------------------------------------------------------------- 訊號內容


def _indicator(panel, name: str, params: dict, c: int, output: str = "value") -> np.ndarray:
    """既有的單檔指標實作（黃金樣本驗證過），逐檔算好放回日期位置。"""
    close = panel.close[:, c] * panel.factor[:, c]
    at = np.flatnonzero(~np.isnan(close))
    out = np.full(close.size, np.nan)
    bars = pl.DataFrame({"close": close[at]})
    out[at] = indicators.compute(name, bars, params, contracts_dir=CONTRACTS)[output].fill_null(np.nan).to_numpy()
    return out


def test_kernels_match_the_shared_indicators(panel):
    close = panel.close * panel.factor
    for c in range(len(panel.symbols)):
        for got, want in (
            (kernels.ema(close, 12), _indicator(panel, "ema", {"n": 12}, c)),
            (kernels.mean(close, 20), _indicator(panel, "sma", {"n": 20}, c)),
            (kernels.rsi(close, 14), _indicator(panel, "rsi", {"n": 14}, c)),
        ):
            np.testing.assert_allclose(got[:, c], want, rtol=1e-9)


def test_running_total_does_not_drift():
    """價格不動時，不同長度的均線必須相等，否則會產生假訊號。"""
    flat = np.concatenate([np.full(50, 1e9), np.full(4000, 0.1)]).reshape(-1, 1)
    assert not (kernels.mean(flat, 5) > kernels.mean(flat, 20))[100:].any()


def test_breakout_and_rsi_band_keep_their_state(panel):
    close = panel.close * panel.factor
    for c in (0, 4):
        x = [v for v in close[:, c] if not np.isnan(v)]
        holding, want = False, []
        for i, now in enumerate(x):
            up = i > 5 and now > max(x[i - 6 : i - 1] + [x[i - 1]])
            down = i > 3 and now < min(x[i - 3 : i])
            holding = not down if holding else up
            want.append(holding)
        got = compute(REGISTRY["breakout"], View(panel), {"entry_n": 6, "exit_n": 3})[:, c]
        assert got[~np.isnan(close[:, c])].tolist() == want


def test_new_symbols_without_enough_history_give_no_signal(tmp_path):
    """B19：黃金樣本的均線多頭，訊號與參考實作相同；暖機不足的那檔完全沒有訊號。"""
    case = golden()["warmup"]
    settings = make_settings(tmp_path)
    seed_market(settings, case["market"])
    panel = load_panel(settings)
    state = compute(REGISTRY["ma_bull"], View(panel), case["strategy"]["entry"]["params"])
    np.testing.assert_array_equal(state.T, np.array(case["signals"]["entry"], dtype=bool))
    assert state[:, 0].any() and not state[:, 1].any()


def test_liquidity_ranking_uses_common_stocks_only(panel):
    member = compute(REGISTRY["liquidity_top"], View(panel), {"n": 3, "days": 5})
    assert (member.sum(axis=1)[5:] == 3).all() and not member[:4].any()
    assert not member[:, SYMBOLS.index("0050") if panel.symbols[0] != "0050" else 0].any()


def test_ranking_can_be_reversed(panel):
    high = compute(REGISTRY["momentum"], View(panel), {"days": 5, "order": "high"})
    low = compute(REGISTRY["momentum"], View(panel), {"days": 5, "order": "low"})
    np.testing.assert_array_equal(high, -low)


def test_same_result_when_signals_come_from_the_cache(panel):
    evaluator = Evaluator(panel, COSTS)
    first, second = (evaluator.prepare(spec_of(), 0, DAYS - 1).run() for _ in range(2))
    fresh = Evaluator(panel, COSTS, cache_bytes=1).prepare(spec_of(), 0, DAYS - 1).run()
    assert first.trades.size > 10
    assert first.equity.tobytes() == second.equity.tobytes() == fresh.equity.tobytes()


# ---------------------------------------------------------------- V2 與第一版引擎一致


@pytest.mark.parametrize(
    ("block", "params"),
    [
        ("ema_cross", {"fast": 3, "slow": 8}),
        ("macd_cross", {"fast": 3, "slow": 8, "signal": 3, "rule": "dif_above_signal"}),
        ("rsi_band", {"n": 5, "buy_below": 40, "sell_above": 60}),
        ("breakout", {"entry_n": 8, "exit_n": 4}),
    ],
)
def test_single_symbol_matches_the_first_engine(panel, block, params):
    """單檔、當日收盤、1 股、不計成本、資金很大：日報酬與 `run_backtest` 相差 ≤ 1e-6。"""
    spec = spec_of(
        universe={"block": "symbols", "params": {"symbols": ["1101"]}},
        entry={"block": block, "params": params},
        portfolio={"max_positions": 1},
        execution={"price": "same_close"},
        cost={"min_commission_twd": 0.0},
        capital_twd=1e12,
    )
    evaluator = Evaluator(panel, [{**entry, "commission_rate": 0.0, "sell_tax_rate": 0.0} for entry in COSTS])
    prepared = evaluator.prepare(spec, 0, DAYS - 1)
    outcome = prepared.run()
    close = (panel.close * panel.factor)[:, panel.column("1101")]
    old = run_backtest(prepared.signals.state[:, 0].tolist(), close.tolist(), fee_rate=0.0, tax_rate=0.0)
    got = np.diff(outcome.equity) / outcome.equity[:-1]
    assert outcome.trades.size >= 3
    np.testing.assert_allclose(got, old.daily_returns[1:], atol=1e-6)


# ---------------------------------------------------------------- 設定檢查


@pytest.mark.parametrize(
    ("changes", "loc", "word"),
    [
        ({"entry": {"block": "nope"}}, ("entry", "block"), "沒有這個積木"),
        ({"entry": {"block": "momentum"}}, ("entry", "block"), "沒有這個積木"),
        ({"entry": {"block": "ema_cross", "params": {"n": 1}}}, ("entry", "params", "n"), "沒有這個參數"),
        ({"entry": {"block": "ema_cross", "params": {"fast": 0}}}, ("entry", "params", "fast"), "介於"),
        ({"entry": {"block": "ema_cross", "params": {"fast": 3.5}}}, ("entry", "params", "fast"), "整數"),
        ({"entry": {"block": "ema_cross", "params": {"fast": "3"}}}, ("entry", "params", "fast"), "數字"),
        ({"entry": {"block": "ema_cross", "params": {"fast": 30, "slow": 20}}}, ("entry", "params", "fast"), "小於"),
        ({"entry": {"block": "macd_cross", "params": {"rule": "x"}}}, ("entry", "params", "rule"), "其中之一"),
        ({"universe": {"block": "symbols", "params": {"symbols": ["../x"]}}}, ("universe", "params", "symbols"), "格式"),
        ({"universe": {"block": "symbols", "params": {"symbols": []}}}, ("universe", "params", "symbols"), "1～50"),
        ({"period": {"start": "2020-02-01", "end": "2020-02-01"}}, ("period", "end"), "晚於"),
        ({"period": {"start": "2007-01-01", "end": "2020-02-01"}}, ("period", "start"), "成本表"),
        ({"exits": [{"block": "rank_out"}]}, ("exits", 0, "block"), "排名"),
        ({"exits": [{"block": "stop_loss"}, {"block": "stop_loss"}]}, ("exits", 1, "block"), "一次"),
        ({"entry": {"block": "always"}, "exits": [{"block": "stop_loss"}]}, ("portfolio", "reentry"), "再進場"),
    ],
)
def test_bad_settings_are_rejected_with_a_location(changes, loc, word):
    with pytest.raises(SpecError) as caught:
        spec_of(**changes)
    assert caught.value.loc == loc and word in caught.value.reason


@pytest.mark.parametrize("name", ["inst_net_buy", "inst_buy_streak", "margin_change", "min_turnover", "volume_surge", "revenue_growth"])
def test_evening_data_cannot_trade_at_the_same_close(name):
    with pytest.raises(SpecError) as caught:
        spec_of(filters=[{"block": name}], execution={"price": "same_close"})
    assert caught.value.loc == ("execution", "price")
    spec_of(filters=[{"block": name}], execution={"price": "next_open"})
    spec_of(ranking={"block": "momentum"}, execution={"price": "same_close"})  # 只用價格就可以


def test_hash_ignores_name_and_spelled_out_defaults():
    short = spec_of(entry={"block": "ema_cross"})
    long = spec_of(entry={"block": "ema_cross", "params": {"slow": 26.0, "fast": 12}}, name="我的策略", timeframe="1d")
    assert spec_hash(short) == spec_hash(long) != spec_hash(spec_of())


def test_label_follows_the_catalog_order():
    # jsonb 讀回來的鍵依長度排序，與設定時的順序不同
    entry = {"block": "ma_bull", "params": {"mid": 20, "long": 60, "short": 5}}
    text = label({"universe": {"block": "mcap_top", "params": {"n": 100}}, "entry": entry, "timeframe": "1w"}, CONTRACTS)
    assert text.endswith("5/20/60｜週線")


def test_resolved_settings_still_fit_the_contract():
    resolved = spec_of(ranking={"block": "bias"})
    assert StrategySpec.model_validate(resolved).model_dump(mode="json") == resolved


def test_unknown_symbols_and_empty_periods_are_explained(panel):
    evaluator = Evaluator(panel, COSTS)
    with pytest.raises(StrategyError, match="9999"):
        evaluator.prepare(spec_of(universe={"block": "symbols", "params": {"symbols": ["9999"]}}), 0, DAYS - 1)
    with pytest.raises(StrategyError, match="不足 2 天"):
        evaluator.rows("2030-01-01", "2031-01-01")
    with pytest.raises(StrategyError, match="沒有任何股票"):
        evaluator.prepare(spec_of(universe={"block": "liquidity_top", "params": {"n": 5, "days": 20}}), 0, 3)
