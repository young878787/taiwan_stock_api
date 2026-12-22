"""成本表查表：依成交日（訊號日），逐根費率的第 i 根用第 i−1 根的日期。"""

from __future__ import annotations

from datetime import date

import pytest
from backtest_support import REPO

from kstock.backtest.costs import CostError, load_cost_table

TABLE = load_cost_table(REPO / "contracts")
DAYS = [date(2016, 12, 29), date(2016, 12, 30), date(2017, 1, 3), date(2017, 1, 4)]


def test_rates_are_looked_up_by_the_execution_date():
    fees, taxes = TABLE.bar_rates("bond_etf", DAYS)
    # 第 2 根（2017-01-03）記帳的成本，是 2016-12-30 收盤成交的 → 仍課 0.1%
    assert taxes == [0.001, 0.001, 0.001, 0.0]
    assert fees == [0.001425] * 4


@pytest.mark.parametrize(
    ("category", "day", "tax"),
    [
        ("stock", date(2026, 12, 18), 0.003),
        ("etf", date(2026, 12, 18), 0.001),
        ("etn", date(2026, 12, 18), 0.001),
        ("bond_etf", date(2016, 12, 31), 0.001),
        ("bond_etf", date(2017, 1, 1), 0.0),
    ],
)
def test_entry_by_category_and_date(category, day, tax):
    assert TABLE.entry(category, day)["sell_tax_rate"] == tax


def test_applied_segments_cover_the_execution_dates_only():
    # 最後一根的收盤不會成交（下一根才記帳），只看 DAYS[:-1]
    applied = TABLE.applied("bond_etf", DAYS, slippage_bps=5.0)
    assert [(a["effective_from"], a["effective_to"], a["sell_tax_rate"]) for a in applied] == [
        ("2008-01-01", "2016-12-31", 0.001),
        ("2017-01-01", "2026-12-31", 0.0),
    ]
    assert set(applied[0]) == {
        "effective_from",
        "effective_to",
        "commission_rate",
        "sell_tax_rate",
        "slippage_bps",
        "status",
    }
    assert applied[0]["slippage_bps"] == 5.0
    assert len(TABLE.applied("bond_etf", DAYS[2:], slippage_bps=0.0)) == 1


def test_dates_before_the_table_are_rejected():
    assert TABLE.first_date == date(2008, 1, 1)
    with pytest.raises(CostError, match="2008-01-01"):
        TABLE.entry("stock", date(2007, 12, 31))
