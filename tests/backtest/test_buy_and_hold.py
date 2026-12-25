"""「同標的買進持有」對照：同一段期間、同一份復權價、同一套執行語意與成本，期末不賣出。"""

from __future__ import annotations

import json
import sys
from datetime import date

import pytest
from backtest_support import REPO, make_settings, seed_daily, seed_events, seed_instrument, spec_of, weekdays

sys.path.insert(0, str(REPO / "tests" / "server"))
from server_support import schema_errors  # noqa: E402

from kstock.backtest import run_strategy  # noqa: E402

UPDOWN = {"entry_n": 1, "exit_n": 1}
FEE = 0.001425


def seed(tmp_path, days: list[date], close: list[float | None], *, industry: str = "半導體業"):
    settings = make_settings(tmp_path)
    seed_daily(settings, "2330", days, close)
    seed_instrument(settings, "2330", industry)
    return settings


def test_hand_computed_series_pays_the_buy_cost_once_and_never_sells(tmp_path):
    days = weekdays(date(2024, 1, 2), 4)
    settings = seed(tmp_path, days, [10.0, 11.0, 12.1, 10.89])
    result = run_strategy(spec_of("breakout", UPDOWN, days, cost={"slippage_bps": 10}), settings)

    # 第 0 日收盤買進：第 1 日扣手續費＋滑價一次；之後只有價差，最後一根不扣賣出成本
    first = 1.0 + (11.0 / 10.0 - 1.0) - FEE - 0.001
    second = first * (12.1 / 11.0)
    third = second * (10.89 / 12.1)
    assert result["equity"]["buy_and_hold"] == pytest.approx([1.0, first, second, third], rel=1e-12)

    held = result["metrics"]["buy_and_hold"]
    assert held["total_return"] == pytest.approx(third - 1.0, rel=1e-12)
    assert held["annual_return"] == pytest.approx(third ** (252 / 4) - 1.0, rel=1e-12)
    assert held["max_drawdown"] == pytest.approx(0.1, rel=1e-12)
    assert (held["trade_count"], held["exposure"]) == (1, 1.0)
    assert held["win_rate"] == pytest.approx(2 / 3)
    assert set(held) == set(result["metrics"]["net"])
    # 策略在第 3 根才記出場成本，買進持有不受訊號影響
    assert result["equity"]["net"] != result["equity"]["buy_and_hold"]


def test_uses_adjusted_prices_and_the_requested_period_only(tmp_path):
    days = weekdays(date(2024, 1, 2), 6)
    # 起始日＝第 2 根；第 4 根除息 100→95，復權報酬為 0
    settings = seed(tmp_path, days, [80.0, 85.0, 91.0, 100.0, 95.0, 104.5])
    seed_events(settings, "2330", [(days[4], 100.0, 95.0)])
    result = run_strategy(spec_of("breakout", UPDOWN, days[2:]), settings)
    first = 1.0 + (100.0 / 91.0 - 1.0) - FEE
    assert result["equity"]["date"] == [day.isoformat() for day in days[2:]]
    assert result["equity"]["buy_and_hold"] == pytest.approx([1.0, first, first, first * 1.1], rel=1e-12)


def test_skips_days_without_a_trade_price(tmp_path):
    days = weekdays(date(2024, 1, 2), 4)
    result = run_strategy(spec_of("breakout", UPDOWN, days), seed(tmp_path, days, [10.0, None, 11.0, 12.0]))
    first = 1.0 + (11.0 / 10.0 - 1.0) - FEE
    assert result["equity"]["buy_and_hold"] == pytest.approx([1.0, first, first * (12.0 / 11.0)], rel=1e-12)


def test_identical_to_the_net_result_when_the_strategy_always_holds(tmp_path):
    days = weekdays(date(2024, 1, 2), 60)
    # 一路上漲：起始日以前就進場、期間內從不出場
    settings = seed(tmp_path, days, [100.0 + i * 0.7 for i in range(60)], industry="ETF")
    seed_events(settings, "2330", [(days[30], 120.0, 117.0)])
    spec = spec_of("breakout", UPDOWN, days[5:], cost={"slippage_bps": 7})
    result = run_strategy(spec, settings)

    assert result["metrics"]["net"]["exposure"] == 1.0
    assert result["equity"]["buy_and_hold"] == result["equity"]["net"]
    assert result["metrics"]["buy_and_hold"] == result["metrics"]["net"]


def test_same_spec_and_data_give_identical_bytes_and_match_the_contract(tmp_path):
    days = weekdays(date(2024, 1, 2), 40)
    settings = seed(tmp_path, days, [100.0 + (i % 7) for i in range(40)])
    spec = spec_of("ema_cross", {"fast": 3, "slow": 8}, days)
    first, second = run_strategy(spec, settings), run_strategy(spec, settings)
    assert schema_errors("api/backtest_result_v1", first) == []
    assert len(first["equity"]["buy_and_hold"]) == len(first["equity"]["date"])
    assert json.dumps(first["equity"]["buy_and_hold"]) == json.dumps(second["equity"]["buy_and_hold"])
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
