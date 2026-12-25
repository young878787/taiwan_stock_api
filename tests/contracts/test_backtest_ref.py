"""回測參考實作：黃金樣本涵蓋每條規則、手算值、記帳守恆。"""

from __future__ import annotations

import math

import pytest
from contracts_support import CONTRACTS, load_json  # 必須先 import：它把 contracts/tools 加進 sys.path

import backtest_cases  # noqa: E402
import backtest_ref  # noqa: E402

CASES = {path.stem: load_json(path) for path in sorted((CONTRACTS / "fixtures" / "backtest").glob("*.json"))}


def _trade(case: str, index: int = 0) -> dict:
    return CASES[case]["expected"]["trades"][index]


def test_every_rule_has_a_case():
    assert {rule for case in CASES.values() for rule in case["covers"]} >= {f"B{i}" for i in range(1, 21)}


@pytest.mark.parametrize("name", CASES)
def test_books_balance(name):
    """每日權益＝現金＋持股；各筆損益加總＝期末權益－期初資金。"""
    expected, capital = CASES[name]["expected"], CASES[name]["settings"]["capital_twd"]
    profit = math.fsum(t["net_profit_twd"] for t in expected["trades"])
    assert profit == pytest.approx(expected["equity"][-1] - capital, abs=0.01)
    assert all(c >= -1e-6 for c in expected["cash"])


def test_limit_up_is_still_bought_with_slippage():
    trade = _trade("open_fill_on_limit_up")
    assert (trade["signal_date"], trade["entry_date"]) == ("2020-03-03", "2020-03-04")
    assert trade["entry_price"] == pytest.approx(110 * 1.001)
    assert trade["exit_price"] == pytest.approx(103.5 * 0.999)


def test_orders_wait_for_trading_to_resume():
    trade = _trade("halt_delays_orders")
    assert (trade["entry_date"], trade["entry_price"]) == ("2020-03-06", 52.0)
    assert (trade["exit_date"], trade["exit_price"]) == ("2020-03-12", 51.0)


def test_minimum_commission_and_bond_etf_tax():
    """499 股 × 40.5 元＝20,209.5 元：手續費 2.8 折約 8 元，以 20 元計；2016 年底賣出仍有 0.1% 稅。"""
    before, after = _trade("commission_and_tax", 1), _trade("commission_and_tax", 3)
    assert before["exit_cost"] == pytest.approx(20 + 499 * 40.5 * 0.001)
    assert after["exit_date"] >= "2017-01-01" and after["exit_cost"] == 20.0


def test_stop_and_target_on_the_same_day_counts_as_a_stop():
    trades = CASES["stops_same_day"]["expected"]["trades"]
    assert [(t["exit_reason"], t["exit_price"]) for t in trades[:3]] == [
        ("stop_loss", pytest.approx(95.0)),  # 進場當日
        ("stop_loss", 46.0),  # 跳空越過 47.5，以開盤成交
        ("stop_loss", pytest.approx(93.1)),  # 同日高點也過了停利價
    ]


def test_unfilled_orders_are_counted_once_per_run():
    assert [u["reason"] for u in CASES["cash_rank_and_lots"]["expected"]["unfilled"]] == ["below_one_lot"]
    assert [u["reason"] for u in CASES["insufficient_cash"]["expected"]["unfilled"]] == ["insufficient_cash"]


def test_dividend_and_split_change_the_equivalent_shares():
    trade = _trade("open_position_at_end")
    grown = trade["entry_shares"] * (202 / 194) * (198 / 49.5)
    assert trade["status"] == "open" and trade["exit_cost"] is None
    assert trade["net_profit_twd"] == pytest.approx(grown * 51 - trade["entry_amount"] - trade["entry_cost"])


def test_unexplained_jumps_are_listed_and_neutral():
    expected = CASES["price_jumps"]["expected"]
    assert [(a["symbol"], a["date"]) for a in expected["anomalies"]] == [("1101", "2015-05-28"), ("1102", "2015-06-03")]
    assert expected["excluded"] == {"1103": 2}
    kept = next(t for t in expected["trades"] if t["symbol"] == "0050")
    assert kept["net_return"] == pytest.approx(0.3, abs=0.002)  # ETF 不判定（B5）


def test_no_trades_gives_nulls_not_zero():
    expected = CASES["no_trades"]["expected"]
    assert expected["metrics"]["sharpe"] is None and expected["orders"]["win_rate"] is None
    assert expected["orders"]["closed_trades"] == 0


def test_an_uncovered_rule_is_rejected(monkeypatch):
    monkeypatch.setattr(backtest_cases, "RULES", ["B1", "B99"])
    with pytest.raises(ValueError, match="B99"):
        backtest_cases.build()


def test_longest_drawdown_counts_calendar_days_to_recovery():
    days = ["2024-01-01", "2024-01-05", "2024-01-10", "2024-02-01", "2024-02-02"]
    metrics = backtest_ref.curve_metrics(days, [100.0, 90.0, 95.0, 100.0, 99.0], 100.0)
    assert metrics["longest_drawdown_days"] == 9  # 01-01 → 01-10；02-01 已回到前高
    assert metrics["max_drawdown"] == pytest.approx(0.1)
