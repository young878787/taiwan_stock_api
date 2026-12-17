import numpy as np
import pandas as pd
import pytest




def test_forward_returns_uses_adjusted_close():
    """除息日原始價下跌不應計為虧損：前瞻報酬須以 $close × $factor（含息）計算。"""
    from qlab.factor_report import forward_returns

    idx = pd.date_range("2024-01-01", periods=4, freq="D")
    price = pd.DataFrame(
        {
            "$close": [100.0, 100.0, 97.0, 98.0],  # 第 2 列之後為除息 3 元後的原始價
            "$factor": [0.97, 0.97, 1.0, 1.0],
            "instrument": ["TSE0000"] * 4,
        },
        index=idx,
    ).set_index("instrument", append=True)
    fwd = forward_returns(price, days=1)
    # 復權價 = [97, 97, 97, 98] → 除息日報酬 0（非 -3%）
    assert fwd.iloc[0, 0] == pytest.approx(0.0)
    assert fwd.iloc[1, 0] == pytest.approx(0.0)
    assert fwd.iloc[2, 0] == pytest.approx(98 / 97 - 1)

    # 無 $factor 欄（舊資料）→ 退回原始價
    fwd_raw = forward_returns(price.drop(columns="$factor"), days=1)
    assert fwd_raw.iloc[0, 0] == pytest.approx(100 / 100 - 1)
    assert fwd_raw.iloc[1, 0] == pytest.approx(97 / 100 - 1)  # 原始口徑會把除息當虧損


def test_price_wides_adjusted_and_same_mask():
    """復權/原始 wide 需共用同一缺價遮罩，保證明細與引擎壓縮序列一致。"""
    from qlab.backtest.loading import _price_wides

    idx = pd.date_range("2024-01-01", periods=3, freq="D")
    pdf = pd.DataFrame(
        {
            "$close": [100.0, 0.0, 50.0],  # 第 2 列停牌零列
            "$factor": [0.5, 1.0, 1.0],
            "instrument": ["TSE0000"] * 3,
        },
        index=idx,
    ).set_index("instrument", append=True)
    adj, raw = _price_wides(pdf)
    assert adj.iloc[0, 0] == pytest.approx(50.0)
    assert raw.iloc[0, 0] == pytest.approx(100.0)
    assert pd.isna(adj.iloc[1, 0]) and pd.isna(raw.iloc[1, 0])  # 同一遮罩

    # 無 $factor 欄 → 復權價退回原始價
    adj2, _raw2 = _price_wides(pdf.drop(columns="$factor"))
    assert adj2.iloc[0, 0] == pytest.approx(100.0)


def test_open_exec_overrides_flips_and_prices():
    """V1 序列變換：進場訊號日收盤→次日開盤、出場訊號延長一天→當日開盤。"""
    from qlab.backtest.timing import _open_exec_overrides

    idx = pd.date_range("2024-01-01", periods=8, freq="D")
    sig = pd.Series([1.0, 1, 1, 0, 0, 1, 1, 0], index=idx)
    adj_open = pd.Series([10.0, 11, 12, 13, 14, 15, 16, 17], index=idx)
    raw_open = adj_open * 2.0

    flips, entry, exit_ = _open_exec_overrides(sig, adj_open, raw_open)
    # 第 1 個 run（0-2）：進場覆寫在第 0 日（值=次日開盤 11/22）
    assert entry[idx[0]] == pytest.approx((11.0, 22.0))
    # 出場訊號日在 idx[3]：延長一天 + 第 4 日覆寫為當日開盤（14/28）
    assert flips == [idx[3]]
    assert exit_[idx[4]] == pytest.approx((14.0, 28.0))
    # 第 2 個 run（5-6）：進場覆寫在第 5 日（值=次日開盤 16/32）
    assert entry[idx[5]] == pytest.approx((16.0, 32.0))
    # 出場訊號日在末列（idx[7]）：無次日開盤 → 不延長、不覆寫
    assert idx[7] not in flips and idx[7] not in entry and all(k != idx[7] for k in exit_)


def test_execution_timing_variants_overnight_capture():
    """漲幅全在隔夜段（open=close）時：t 收盤進場吃到跳空，t+1 開盤/收盤都吃不到。"""
    from qlab.backtest.timing import execution_timing_variants

    idx = pd.date_range("2024-01-01", periods=8, freq="D")
    close = pd.DataFrame(
        {"A": [100.0, 110, 110, 110, 110, 110, 110, 110], "B": [200.0] * 8}, index=idx
    )
    # 開盤=當日收盤：所有漲幅都發生在前一日收盤→當日開盤之間（純隔夜跳空）
    open_ = close.copy()
    # bottom：第 0 日選 A（1<2）、第 4 日換 B
    factor = pd.DataFrame({"A": [1.0, 1, 1, 1, 2, 2, 2, 2], "B": [2.0, 2, 2, 2, 1, 1, 1, 1]}, index=idx)
    rows = execution_timing_variants(
        factor,
        close,  # adj_close
        close,  # raw_close
        open_,  # adj_open
        open_,  # raw_open
        direction="bottom",
        top_n=1,
        rebalance_days=4,
        commission=0.0,
        tax=0.0,
    )
    by_name = {r["執行時點"]: r for r in rows}
    v0, v1, v2 = (
        by_name["t 收盤（盤後定價，回測假設）"],
        by_name["t+1 開盤"],
        by_name["t+1 收盤"],
    )
    # t 收盤進場（100）吃到 +10% 隔夜跳空；t+1 開盤/收盤進場（110）完全錯過
    assert v0["淨年化"] > v1["淨年化"] == v2["淨年化"]  # 免成本下 V1/V2 淨值全平
    assert v1["淨年化"] == pytest.approx(0.0, abs=1e-9)

    # 明細層驗證：進場價與毛報酬
    from qlab.backtest.ledger import build_trade_ledger

    led0 = build_trade_ledger(
        factor, close, direction="bottom", top_n=1, rebalance_days=4, commission=0.0, tax=0.0,
        adj_close_wide=close,
    )
    a0 = led0[led0["symbol"] == "A"].iloc[0]
    assert a0["entry_price"] == pytest.approx(100.0) and a0["gross_return"] == pytest.approx(0.10)

    # V1：以變換後序列建明細（訊號延長一天、進場價=次日開盤）
    from qlab.backtest.timing import _open_exec_overrides

    sig = pd.DataFrame({"A": [1.0, 1, 1, 1, 0, 0, 0, 0], "B": [0.0, 0, 0, 0, 1, 1, 1, 1]}, index=idx)
    sig1 = sig.copy()
    c1 = close.copy()
    p1 = close.copy()
    flips, entry_ov, exit_ov = _open_exec_overrides(sig1["A"], open_["A"], open_["A"])
    assert flips == [idx[4]]
    assert entry_ov[idx[0]] == pytest.approx((110.0, 110.0))
    assert exit_ov[idx[5]] == pytest.approx((110.0, 110.0))
    for d in flips:
        sig1.loc[d, "A"] = 1.0
    for d, (va, vr) in entry_ov.items():
        c1.loc[d, "A"] = va
        p1.loc[d, "A"] = vr
    for d, (va, vr) in exit_ov.items():
        c1.loc[d, "A"] = va
        p1.loc[d, "A"] = vr
    led1 = build_trade_ledger(
        factor, p1, direction="bottom", top_n=1, rebalance_days=4, commission=0.0, tax=0.0,
        adj_close_wide=c1, signals=sig1,
    )
    a1 = led1[led1["symbol"] == "A"].iloc[0]
    # 進場價 = t+1 開盤 110；出場價 = 延長日開盤 110；全程 0 報酬（隔夜段被跳過）
    assert a1["entry_price"] == pytest.approx(110.0)
    assert a1["exit_price"] == pytest.approx(110.0)
    assert a1["gross_return"] == pytest.approx(0.0)
    assert a1["holding_days"] == 5  # 訊號延長一天 → 帳面持有 0..5


def test_execution_timing_variants_rejects_short():
    from qlab.backtest.timing import execution_timing_variants

    idx = pd.date_range("2024-01-01", periods=6, freq="D")
    close = pd.DataFrame({"A": [100.0] * 6}, index=idx)
    with pytest.raises(ValueError):
        execution_timing_variants(
            pd.DataFrame({"A": [1.0] * 6}, index=idx),
            close, close, close, close,
            direction="short", top_n=1, rebalance_days=3,
        )


def test_dividend_factor_column_formula():
    """FinMind 除權息事件 → 向後調整因子：除權息日 adj 應平滑。"""
    from qlab.dataset.export_h5 import _dividend_factor_column

    dates = pd.date_range("2024-06-20", periods=10, freq="D")
    # S1：ex-day 2024-06-25 現金股利 2 元，除息前收盤 100 → f = 1 - 2/100 = 0.98
    closes = [100.0, 101.0, 99.0, 100.0, 100.0, 98.0, 99.0, 100.0, 101.0, 100.0]
    pdf = pd.DataFrame(
        {
            "datetime": list(dates) * 2,
            "instrument": ["TSE0001"] * 10 + ["TSE0002"] * 10,
            "close": closes + [50.0] * 10,
        }
    )
    events = {"TSE0001": [(pd.Timestamp("2024-06-25").date(), 2.0, 0.0)]}
    fac = _dividend_factor_column(pdf, events)

    got = fac[fac.index[:10]]
    assert got.iloc[-5:].tolist() == [1.0] * 5  # 除息日（含）之後 factor=1
    assert got.iloc[:5].tolist() == [0.98] * 5  # 除息日之前全部乘 0.98（向後調整）
    # adj = close × factor 在除息日平滑：100×0.98 = 98 = 98×1.0
    adj = pdf["close"].iloc[:10] * got.to_numpy()
    assert adj.iloc[4] == pytest.approx(adj.iloc[5])
    # 無事件標的全為 1
    assert (fac[fac.index[10:]] == 1.0).all()

    # 股票股利：配股率 0.1 → f = 1/1.1
    events2 = {"TSE0001": [(pd.Timestamp("2024-06-25").date(), 0.0, 0.1)]}
    fac2 = _dividend_factor_column(pdf, events2)
    assert fac2[fac2.index[0]] == pytest.approx(1 / 1.1)
    assert fac2[fac2.index[9]] == pytest.approx(1.0)


def test_forward_returns_masks_nonpositive_close():
    """close<=0（壞資料）視為缺價：前瞻報酬不得出現 inf（與回測端口徑一致）。"""
    from qlab.factor_report import forward_returns

    idx = pd.date_range("2024-01-01", periods=6, freq="D")
    long = pd.DataFrame(
        {
            "datetime": list(idx) * 2,
            "instrument": ["A"] * 6 + ["B"] * 6,
            "$close": [10.0, 11.0, 0.0, 12.0, 13.0, 14.0] + [20.0] * 6,
        }
    ).set_index(["datetime", "instrument"])
    fwd = forward_returns(long, days=2)
    assert np.isinf(fwd.to_numpy()).sum() == 0
    # A 的 0 價日與其前 2 日（前瞻落入 0 價）皆為 NaN
    assert fwd["A"].isna().sum() >= 3
