"""漲跌停（B23）：漲跌停價的推算、省略設定時為關閉、報告的統計與限制文字。逐日撮合由黃金樣本與隨機市場涵蓋。"""

from __future__ import annotations

import json
import sys
import threading
from datetime import date

import numpy as np
import pytest
from portfolio_support import CONTRACTS, REPO, golden, make_settings, seed_market

sys.path.insert(0, str(REPO / "tests/backtest/service"))
from service_support import resolved, schema_errors  # noqa: E402

import backtest_ref  # noqa: E402

from kstock.backtest.sim.limits import limit_prices  # noqa: E402
from kstock.backtest.worker.engine import Engine  # noqa: E402
from kstock.quality.price_jumps import load_price_limits  # noqa: E402

TABLE = load_price_limits(CONTRACTS)


def prices(day: str, previous: float, *, factor: tuple[float, float] = (1.0, 1.0), start: str = "2010-01-04", **changes) -> tuple[float, float]:
    """兩天的行情：前一天收 `previous`，回傳第二天的（漲停價, 跌停價）。"""
    given = {"close": np.array([[previous], [previous]]), "factor": np.array([[factor[0]], [factor[1]]]), "listed": np.ones((2, 1), dtype=bool),
             "common": np.array([True]), "jumps": [], **changes}
    up, down = limit_prices([date.fromisoformat(start), date.fromisoformat(day)], table=TABLE, **given)
    assert np.isnan(up[0, 0])  # 資料的第一天沒有前收
    return up[1, 0], down[1, 0]


@pytest.mark.parametrize(
    ("day", "previous", "up", "down"),
    [
        ("2020-03-03", 100.0, 110.0, 90.0),
        ("2020-03-03", 27.35, 30.05, 24.65),  # 30.085 向下、24.615 向上
        ("2020-03-03", 46.0, 50.6, 41.4),  # 漲停跨進 0.1 元的檔位
        ("2020-03-03", 9.5, 10.45, 8.55),
        ("2020-03-03", 505.0, 555.0, 454.5),
        ("2020-03-03", 950.0, 1045.0, 855.0),
        ("2015-05-29", 100.0, 107.0, 93.0),  # 7%
        ("2015-06-01", 100.0, 110.0, 90.0),  # 10%
        ("2027-07-02", 1005.0, 1105.0, 905.0),  # 千元股 5 元一檔
        ("2027-07-05", 1005.0, 1105.0, 905.0),
        ("2027-07-05", 1003.0, 1103.0, 903.0),  # 改成 1 元一檔
    ],
)
def test_limit_prices_round_inward_to_the_tick(day, previous, up, down):
    assert prices(day, previous) == (up, down)


def test_limit_base_on_ex_dividend_day_is_the_reference_price():
    """前收 22.45、參考價 20.58 → 取檔位 20.6，漲停 22.65（22.66 向下）。"""
    assert prices("2020-03-03", 22.45, factor=(1.0, 22.45 / 20.58)) == (22.65, 18.55)


@pytest.mark.parametrize(
    "changes",
    [
        {"common": np.array([False])},  # ETF 等
        {"close": np.array([[np.nan], [100.0]])},  # 前一交易日沒有成交
        {"jumps": [(1, 0)]},  # B10 歸零的跳動日
    ],
)
def test_limit_is_not_judged(changes):
    assert np.isnan(prices("2020-03-03", 100.0, **changes)).all()


def test_no_limit_for_the_first_five_days_after_listing():
    days = [date(2020, 3, day) for day in range(2, 12)]
    close = np.full((10, 2), 100.0)
    listed = np.ones((10, 2), dtype=bool)
    close[:2, 1], listed[:2, 1] = np.nan, False  # 第二檔從第 3 天起掛牌；第一檔一開始就在場
    up, _ = limit_prices(days, close, np.ones((10, 2)), listed, np.array([True, True]), [], TABLE)
    assert np.flatnonzero(~np.isnan(up[:, 0])).tolist() == list(range(1, 10))
    assert np.flatnonzero(~np.isnan(up[:, 1])).tolist() == [7, 8, 9]


def run(tmp_path, case: dict, **execution) -> dict:
    settings = make_settings(tmp_path)
    seed_market(settings, case["market"])
    sessions = case["market"]["sessions"]
    document = {
        "schema_version": 2, "universe": {"block": "symbols", "params": {"symbols": [s["symbol"] for s in case["market"]["symbols"]]}},
        "period": {"start": sessions[1], "end": sessions[-1]}, "entry": {"block": "always", "params": {}},
        "portfolio": {"max_positions": 4, "reentry": "immediate"}, "execution": execution,
    }
    return Engine(settings).execute("backtest", resolved(document), lambda *_: None, threading.Event()).result


def test_limit_simulation_is_off_unless_asked(tmp_path):
    case = golden()["limit_up_blocks_buying"]
    default, off, on = (run(tmp_path / name, case, **given) for name, given in (("a", {}), ("b", {"price_limits": False}), ("c", {"price_limits": True})))
    assert default == off and default["conventions"]["price_limits"] is False
    assert default["orders"]["unfilled_limit_up"] == 0 and "未考慮漲跌停" in default["limitations"][0]
    assert schema_errors("api/backtest_result", on) == []
    assert on["conventions"]["price_limits"] is True and on["orders"]["unfilled_limit_up"] == 2  # 1101、1103
    notes = "\n".join(on["limitations"])
    assert "未考慮漲跌停" not in notes and "已模擬漲跌停" in notes and "未考慮單量" in notes
    assert "有 1 筆買賣沒有判定漲跌停" in notes  # 0050
    assert on["spec_hash"] != default["spec_hash"]


def test_limit_in_the_engine_matches_the_reference(tmp_path):
    """面板 → 漲跌停價，與參考實作從原始列算出的相同（除權息、7%／10%、停牌、新上市、歸零的跳動）。"""
    case = golden()["limit_rate_and_reference_price"]
    settings = make_settings(tmp_path)
    seed_market(settings, case["market"])
    evaluator = Engine(settings).evaluator()
    codes = [s["symbol"] for s in case["market"]["symbols"]]
    universe = evaluator.universe({"block": "symbols", "params": {"symbols": codes}}, 0, len(evaluator.panel.days) - 1)
    table = json.loads((CONTRACTS / "price_limits.json").read_text(encoding="utf-8"))
    want = backtest_ref.prepare({**case["market"], "limits": table})
    for got, name in zip(evaluator._limits(universe), ("limit_up", "limit_down"), strict=True):
        np.testing.assert_array_equal(got.T, [[np.nan if v is None else v for v in row] for row in want[name]])
