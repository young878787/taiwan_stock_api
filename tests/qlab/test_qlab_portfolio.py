import numpy as np
import pandas as pd
import polars as pl
import pytest

from kstock.models.schema import TABLE_DTYPES
from qlab.backtest import benchmark


def _flat_close(n_days=10, n_sym=4, start=100.0):
    idx = pd.date_range("2024-01-01", periods=n_days, freq="D")
    cols = [f"S{i}" for i in range(n_sym)]
    return pd.DataFrame(start, index=idx, columns=cols, dtype=float)


def test_build_signals_rebalance_and_bottom_picks():
    from qlab.backtest.portfolio import build_signals

    idx = pd.date_range("2024-01-01", periods=6, freq="D")
    factor = pd.DataFrame(
        {"A": [1.0, 1, 1, 1, 1, 1], "B": [0.0, 0, 0, 0, 0, 0], "C": [-1.0, -1, -1, -1, -1, -1]},
        index=idx,
    )
    sig, turnover = build_signals(factor, top_n=1, rebalance_days=3, direction="bottom")

    # 每個再平衡窗（3 列）只選因子最小者：C → C
    assert (sig["C"] == 1.0).all()
    assert (sig["A"] == 0.0).all() and (sig["B"] == 0.0).all()
    # 兩次再平衡，第二次完全重疊 → 平均換倉比例 0
    assert turnover == pytest.approx(0.0)

    sig_top, _ = build_signals(factor, top_n=1, rebalance_days=3, direction="top")
    assert (sig_top["A"] == 1.0).all()
    assert (sig_top["C"] == 0.0).all()


def test_portfolio_backtest_no_lookahead():
    """改 t 日因子值，投組在 t+1 日（含）之前報酬不得改變（引擎延後一天生效）。"""
    from qlab.backtest.portfolio import portfolio_daily_returns

    close = _flat_close(n_days=10)
    close["S0"] = 100.0 * (1.10 ** np.arange(10))  # S0 每日 +10%
    close["S1"] = 100.0 * (0.90 ** np.arange(10))  # S1 每日 -10%
    factor = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    factor.iloc[5] = [0.0, 0.0, 0.0, 0.0]
    base = factor.copy()
    base.iloc[5, 0] = 1.0  # 第 5 日（再平衡日）持有 S0
    variant = factor.copy()
    variant.iloc[5, 1] = 1.0  # 改持有 S1

    daily_base, _ = portfolio_daily_returns(base, close, top_n=1, fee_rate=0.0)
    daily_var, _ = portfolio_daily_returns(variant, close, top_n=1, fee_rate=0.0)

    # 訊號在第 5 列產生，引擎 shift 一天 → 第 6 列才反映差異
    assert np.allclose(daily_base.iloc[:6].values, daily_var.iloc[:6].values)
    assert not np.isclose(daily_base.iloc[6], daily_var.iloc[6])
    assert daily_base.iloc[6] == pytest.approx(0.10)  # base 持有 S0
    assert daily_var.iloc[6] == pytest.approx(-0.10)  # variant 持有 S1


def test_portfolio_backtest_fees_reduce_return():
    from qlab.backtest.portfolio import portfolio_daily_returns

    close = _flat_close(n_days=12)
    close["S0"] = 100.0 * (1.05 ** np.arange(12))
    factor = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    factor["S0"] = 1.0  # 永遠持有 S0（進場一次）

    free, _ = portfolio_daily_returns(factor, close, top_n=1, fee_rate=0.0)
    costed, _ = portfolio_daily_returns(factor, close, top_n=1, fee_rate=0.002925)
    assert costed.sum() < free.sum()
    # 進場一次、之後無換倉 → 只在進場日扣一次費
    assert free.sum() - costed.sum() == pytest.approx(0.002925, rel=1e-6)


def test_evaluate_portfolios_smoke():
    from qlab.backtest.portfolio import evaluate_portfolios

    rng = np.random.default_rng(42)
    idx = pd.date_range("2024-01-01", periods=60, freq="D")
    cols = [f"S{i}" for i in range(8)]
    close = pd.DataFrame(
        100.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.02, (60, 8)), axis=0), index=idx, columns=cols
    )
    factor = pd.DataFrame(rng.normal(size=(60, 8)), index=idx, columns=cols)

    results, combined, bench, dirs = evaluate_portfolios(
        {"f1": factor}, close, top_n=3, rebalance_days=5, direction="bottom"
    )
    assert len(results) == 1 and results[0].factor_name == "f1"
    assert dirs["f1"] == "bottom"
    assert combined.factor_name.startswith("組合")
    assert np.isfinite(combined.total_return)
    # 全部標的長期上漲 → 等權基準總報酬為正
    assert bench["total_return"] > 0
    # 換倉比例介於 0~1
    assert 0.0 <= results[0].avg_turnover <= 1.0


def test_build_signals_buffer_keeps_holding():
    """緩衝帶：持倉跌出 top_n 但仍在 buffer_n 內 → 續抱；跌出 buffer_n → 換股。"""
    from qlab.backtest.portfolio import build_signals

    idx = pd.date_range("2024-01-01", periods=4, freq="D")
    # A 最強 → C 最弱（bottom=買最小者 → C 排名 1）
    factor = pd.DataFrame(
        {"A": [9.0, 9, 9, 9], "B": [5.0, 5, 5, 5], "C": [1.0, 1, 1, 1], "D": [2.0, 2, 2, 2], "E": [3.0, 3, 3, 3]},
        index=idx,
    )
    # 無緩衝（top_n=1）：每次都抱 C，換倉 0
    sig0, t0 = build_signals(factor, top_n=1, rebalance_days=1, direction="bottom")
    assert (sig0["C"] == 1.0).all() and t0 == pytest.approx(0.0)

    # 有緩衝（top_n=1, buffer=3）：第 2 天 C 變成第 4 名（跌出緩衝帶）→ 換成 B
    f2 = factor.copy()
    f2.iloc[1:, :] = 0.0
    f2.iloc[1:, 0] = [9.0, 9.0, 9.0]  # A
    f2.iloc[1:, 1] = [3.0, 3.0, 3.0]  # B 第 2 名
    f2.iloc[1:, 2] = [8.0, 8.0, 8.0]  # C 掉到第 5 名（跌出緩衝帶 3）
    f2.iloc[1:, 3] = [1.0, 1.0, 1.0]  # D 第 1 名
    f2.iloc[1:, 4] = [2.0, 2.0, 2.0]  # E
    sig1, t1 = build_signals(f2, top_n=1, rebalance_days=1, direction="bottom", buffer_n=3)
    assert sig1["C"].iloc[0] == 1.0  # 第一個再平衡抱 C
    assert sig1["D"].iloc[1] == 1.0  # C 跌出緩衝帶 → 換成排名 1 的 D
    assert t1 == pytest.approx(1.0 / 3.0)  # 3 次有前倉的再平衡只換 1 次

    # 緩衝帶內（C 只掉到第 3 名）→ 續抱，換倉 0
    f3 = factor.copy()
    f3.iloc[1:, 2] = [4.0, 4.0, 4.0]  # C 值變 4 → 排名第 3（D=1、E=2、C=3），仍在緩衝帶 3
    sig2, t2 = build_signals(f3, top_n=1, rebalance_days=1, direction="bottom", buffer_n=3)
    assert (sig2["C"] == 1.0).all()
    assert t2 == pytest.approx(0.0)


def test_evaluate_portfolios_short_negates_top():
    """direction=short：訊號取 top（因子最大者）、日報酬取負（做空）。

    S0 每日 -10%（因子最大）、S1 每日 +10% → 做空 S0 應獲利；
    免成本下 short 日報酬必須恰為 top（做多）日報酬的負值。
    """
    from qlab.backtest.portfolio import evaluate_portfolios

    n = 12
    idx = pd.date_range("2024-01-01", periods=n, freq="D")
    close = pd.DataFrame({"S0": 100.0 * (0.90 ** np.arange(n)), "S1": 100.0 * (1.10 ** np.arange(n))}, index=idx)
    factor = pd.DataFrame({"S0": 1.0, "S1": 0.0}, index=idx)  # S0 恆為因子最大 → short 目標

    top_res, _c, _b, top_dirs = evaluate_portfolios(
        {"f": factor}, close, top_n=1, rebalance_days=n, direction="top", commission=0.0, tax=0.0
    )
    short_res, _c2, _b2, short_dirs = evaluate_portfolios(
        {"f": factor}, close, top_n=1, rebalance_days=n, direction="short", commission=0.0, tax=0.0
    )
    assert top_dirs["f"] == "top" and short_dirs["f"] == "short"
    assert np.allclose(short_res[0].daily.values, -top_res[0].daily.values)
    assert short_res[0].total_return > 0  # 做空下跌股獲利
    assert top_res[0].total_return < 0

    # 成本對稱性：short 淨損益 = -（top 淨損益）不成立（複利非線性），但進出次數應一致
    short_fee, _c3, _b3, _d3 = evaluate_portfolios(
        {"f": factor}, close, top_n=1, rebalance_days=n, direction="short", commission=0.001425, tax=0.003
    )
    assert short_fee[0].trade_count == top_res[0].trade_count


def test_build_signals_rejects_short():
    """short 不是 long-only 訊號層的概念：build_signals 應拒絕，由 evaluate_portfolios 處理。"""
    from qlab.backtest.portfolio import build_signals

    idx = pd.date_range("2024-01-01", periods=4, freq="D")
    factor = pd.DataFrame({"A": [1.0, 1, 1, 1], "B": [0.0, 0, 0, 0]}, index=idx)
    with pytest.raises(ValueError, match="top/bottom"):
        build_signals(factor, top_n=1, rebalance_days=2, direction="short")


def _index_rows(store, index_id: str, closes: dict[str, float]) -> None:
    rows = [
        {"index_id": index_id, "date": pd.Timestamp(day).date(), "open": None, "high": None, "low": None,
         "close": close, "source": "twse"}
        for day, close in closes.items()
    ]
    store.write_normalized("index_daily", pl.DataFrame(rows, schema=TABLE_DTYPES["index_daily"]))


@pytest.fixture
def index_store(store, test_settings, monkeypatch):
    monkeypatch.setattr(benchmark, "kstock_settings", test_settings)
    return store


def test_benchmark_reads_total_return_index_from_the_store(index_store):
    """跨年、只取區間內的日子，且只用含息指數（加權指數不得混入）。"""
    _index_rows(index_store, "TAIEX_TRI", {"2023-12-28": 50.0, "2023-12-29": 100.0, "2024-01-02": 110.0, "2024-01-03": 99.0})
    _index_rows(index_store, "TAIEX", {"2023-12-29": 1.0, "2024-01-02": 9.0})
    returns, label = benchmark.load_taiex_daily_returns(pd.Timestamp("2023-12-29"), pd.Timestamp("2024-01-03"))
    assert label == "臺灣大盤 TAIEX 報酬指數（含息）"
    assert list(returns.index) == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]
    assert returns.tolist() == pytest.approx([0.1, -0.1])


def test_benchmark_without_total_return_index_is_none(index_store):
    span = pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")
    assert benchmark.load_taiex_daily_returns(*span) is None  # 整張表都沒有
    _index_rows(index_store, "TAIEX", {"2024-01-02": 100.0, "2024-01-03": 101.0})
    assert benchmark.load_taiex_daily_returns(*span) is None  # 只有未含息指數，不充數


def test_resolve_benchmark_prefers_the_market_and_falls_back_to_equal_weight(index_store):
    from qlab.backtest.portfolio import _resolve_benchmark

    close = _flat_close(n_days=40)
    assert _resolve_benchmark(close)[2] == "基準"
    _index_rows(index_store, "TAIEX_TRI", {f"{day:%Y-%m-%d}": 100.0 + n for n, day in enumerate(close.index)})
    daily, label, short = _resolve_benchmark(close)
    assert (label, short, len(daily)) == ("臺灣大盤 TAIEX 報酬指數（含息）", "大盤", 39)
