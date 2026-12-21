import numpy as np
import pandas as pd
import pytest




def test_trade_ledger_round_trip_matches_engine():
    """明細表的進出場時點、價格與淨報酬必須與回測引擎逐槽一致。"""
    from kstock.backtest.engine import run_backtest

    from qlab.backtest.ledger import build_trade_ledger

    idx = pd.date_range("2024-01-01", periods=6, freq="D")
    close = pd.DataFrame({"A": [100.0, 101, 102, 103, 104, 105], "B": [200.0] * 6}, index=idx)
    # bottom：第 0 日選 A（1<2）、第 3 日換 B（A 變 2、B 變 1）
    factor = pd.DataFrame({"A": [1.0, 1, 1, 2, 2, 2], "B": [2.0, 2, 2, 1, 1, 1]}, index=idx)
    led = build_trade_ledger(factor, close, direction="bottom", top_n=1, rebalance_days=3)
    assert len(led) == 2
    a = led[led["symbol"] == "A"].iloc[0]
    b = led[led["symbol"] == "B"].iloc[0]

    # A：第 0 日訊號買進（收盤 100）、第 3 日訊號賣出（收盤 103）
    assert a["status"] == "closed"
    assert a["entry_date"] == idx[0] and a["exit_date"] == idx[3]
    assert a["entry_price"] == pytest.approx(100.0) and a["exit_price"] == pytest.approx(103.0)
    assert a["holding_days"] == 3
    assert a["rank_at_entry"] == pytest.approx(1.0) and a["universe_size_at_entry"] == 2
    assert a["gross_return"] == pytest.approx(103 / 100 - 1)
    assert "跌出前 1 名" in a["exit_reason"]

    # 淨報酬與引擎逐槽權益一致（進場日 1+r−fee、出場日 1−fee）
    fee = 0.001425 + 0.003 / 2
    engine_a = run_backtest([1, 1, 1, 0, 0, 0], [100.0, 101, 102, 103, 104, 105], fee_rate=fee, tax_rate=0.0)
    assert a["net_return"] == pytest.approx(engine_a.equity[4] - 1.0)
    # 滑價計入單邊費率（與引擎 fee+slippage 一致）
    led_slip = build_trade_ledger(
        factor, close, direction="bottom", top_n=1, rebalance_days=3, slippage_rate=0.001
    )
    engine_slip = run_backtest(
        [1, 1, 1, 0, 0, 0], [100.0, 101, 102, 103, 104, 105], fee_rate=fee, slippage_rate=0.001, tax_rate=0.0
    )
    assert led_slip[led_slip["symbol"] == "A"].iloc[0]["net_return"] == pytest.approx(
        engine_slip.equity[4] - 1.0
    )

    # B：第 3 日訊號買進、樣本結束仍持倉（標記價 = 最後收盤、無出場成本）
    assert b["status"] == "open"
    assert pd.isna(b["exit_date"])
    assert b["entry_date"] == idx[3] and b["entry_price"] == pytest.approx(200.0)
    assert b["holding_days"] == 2
    engine_b = run_backtest([0, 0, 0, 1, 1, 1], [200.0] * 6, fee_rate=fee, tax_rate=0.0)
    assert b["net_return"] == pytest.approx(engine_b.equity[-1] - 1.0)

    # 筆數與引擎換倉次數對帳：已平倉 ×2 + 持倉中 ×1
    from qlab.backtest.portfolio import build_signals, portfolio_daily_returns

    sig, _ = build_signals(factor, top_n=1, rebalance_days=3, direction="bottom")
    _, total_trades = portfolio_daily_returns(sig, close, top_n=1, fee_rate=fee)
    assert total_trades == 2 * int((led["status"] == "closed").sum()) + int(
        (led["status"] == "open").sum()
    )


def test_trade_ledger_buffer_no_churn():
    """緩衝帶內續抱不應產生交易列（一筆長持有的 open 交易）。"""
    from qlab.backtest.ledger import build_trade_ledger

    idx = pd.date_range("2024-01-01", periods=6, freq="D")
    close = pd.DataFrame({"A": [10.0] * 6, "B": [20.0] * 6, "C": [30.0] * 6}, index=idx)
    # 第 3 日 A 掉到第 2 名（仍在緩衝帶 3 內）→ 續抱；B 雖是第 1 名也不補進（slot 未空出）
    factor = pd.DataFrame(
        {"A": [1.0, 1, 1, 2, 2, 2], "B": [3.0, 3, 3, 1, 1, 1], "C": [2.0, 2, 2, 3, 3, 3]},
        index=idx,
    )
    led = build_trade_ledger(
        factor, close, direction="bottom", top_n=1, rebalance_days=3, buffer_n=3
    )
    assert len(led) == 1
    assert led.iloc[0]["symbol"] == "A" and led.iloc[0]["status"] == "open"
    assert led.iloc[0]["holding_days"] == 5


def test_trade_ledger_skips_signal_on_last_row():
    """訊號落在樣本末列時引擎不會建立部位，明細不得出現該筆交易。"""
    from qlab.backtest.ledger import build_trade_ledger

    idx = pd.date_range("2024-01-01", periods=4, freq="D")
    close = pd.DataFrame({"A": [10.0] * 4, "B": [20.0] * 4}, index=idx)
    factor = pd.DataFrame({"A": [1.0, 1, 1, 2.0], "B": [2.0, 2, 2, 1.0]}, index=idx)
    led = build_trade_ledger(factor, close, direction="bottom", top_n=1, rebalance_days=3)
    assert set(led["symbol"]) == {"A"}
    a = led.iloc[0]
    assert a["status"] == "closed" and a["exit_date"] == idx[3]


def test_trade_ledger_exit_reason_missing_factor():
    """再平衡日因子值缺失（停牌/壞資料）→ 被剔出選股，出場原因需標註。"""
    from qlab.backtest.ledger import build_trade_ledger

    idx = pd.date_range("2024-01-01", periods=6, freq="D")
    close = pd.DataFrame({"A": [10.0] * 6, "B": [20.0] * 6}, index=idx)
    factor = pd.DataFrame(
        {"A": [1.0, 1, 1, np.nan, np.nan, np.nan], "B": [2.0, 2, 2, 1.0, 1, 1]}, index=idx
    )
    led = build_trade_ledger(factor, close, direction="bottom", top_n=1, rebalance_days=3)
    a = led[led["symbol"] == "A"].iloc[0]
    assert a["status"] == "closed"
    assert "因子值缺失" in a["exit_reason"]


def test_ledger_summary_section_lists_paths(tmp_path):
    from qlab.backtest.ledger import _ledger_summary_section

    df = pd.DataFrame(
        [
            {"symbol": "A", "status": "closed", "net_return": 0.05, "holding_days": 3},
            {"symbol": "B", "status": "open", "net_return": -0.01, "holding_days": 2},
        ]
    )
    lines = _ledger_summary_section({"f1": df}, {"f1": tmp_path / "trades_f1.csv"})
    text = "\n".join(lines)
    assert "## 交易明細" in text
    assert "trades_f1.csv" in text
    assert "已平倉 1、持倉中 1" in text


def test_trade_ledger_dividend_credited_in_returns():
    """持有期間除息：成交價為原始價，但毛/淨報酬以復權價計（股息計入）。"""
    from kstock.backtest.engine import run_backtest

    from qlab.backtest.ledger import build_trade_ledger

    idx = pd.date_range("2024-01-01", periods=6, freq="D")
    # A：第 2 列除息 3 元（原始價 100→97），factor 向後調整前兩列 0.97
    raw = pd.DataFrame({"A": [100.0, 100, 97, 98, 99, 100], "B": [200.0] * 6}, index=idx)
    fac = pd.DataFrame({"A": [0.97, 0.97, 1.0, 1.0, 1.0, 1.0], "B": [1.0] * 6}, index=idx)
    adj = raw * fac  # [97, 97, 97, 98, 99, 100]
    # bottom：第 0 日選 A（1<2）、第 3 日換 B
    factor = pd.DataFrame({"A": [1.0, 1, 1, 2, 2, 2], "B": [2.0, 2, 2, 1, 1, 1]}, index=idx)
    led = build_trade_ledger(
        factor, raw, direction="bottom", top_n=1, rebalance_days=3, adj_close_wide=adj
    )
    a = led[led["symbol"] == "A"].iloc[0]
    assert a["status"] == "closed"
    # 成交價為原始價
    assert a["entry_price"] == pytest.approx(100.0) and a["exit_price"] == pytest.approx(98.0)
    # 毛報酬以復權價計（97→98 含息 +1/97），非原始價差的 −2%
    assert a["gross_return"] == pytest.approx(98 / 97 - 1)
    assert a["gross_return"] > 0

    # 淨報酬與引擎（以復權價回測）逐槽一致
    fee = 0.001425 + 0.003 / 2
    engine_a = run_backtest([1, 1, 1, 0, 0, 0], [97.0, 97, 97, 98, 99, 100], fee_rate=fee, tax_rate=0.0)
    assert a["net_return"] == pytest.approx(engine_a.equity[4] - 1.0)
