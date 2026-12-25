"""資料面板：與正本、參考實作逐格相同；欄位的基準換算、可得時點與週月重採樣。"""

from __future__ import annotations

import json
from datetime import date

import numpy as np
import pytest
from portfolio_support import CONTRACTS, golden, make_settings, seed_market, seed_table

import backtest_ref

from kstock.backtest.panel import PanelError, StalePanel, View, load_panel
from kstock.backtest.panel.fields import EXECUTIONS, FIELDS, latest


def _limits() -> dict:
    return json.loads((CONTRACTS / "price_limits.json").read_text(encoding="utf-8"))


def _matrix(columns: list[list]) -> np.ndarray:
    return np.array([[np.nan if v is None else v for v in column] for column in columns], dtype=np.float64).T


@pytest.mark.parametrize("name", ["price_jumps", "delisting", "halt_delays_orders", "open_position_at_end"])
def test_panel_matches_reference_preparation(tmp_path, name):
    """B4、B5、B8、B9、B10 與下市判定：正式面板與參考實作逐格相同。"""
    market = golden()[name]["market"]
    settings = make_settings(tmp_path)
    seed_market(settings, market)
    panel = load_panel(settings)
    expected = backtest_ref.prepare({**market, "limits": _limits()})
    assert [day.isoformat() for day in panel.days] == expected["sessions"]
    assert panel.symbols == expected["symbols"] and panel.categories == expected["categories"]
    for field in ("open", "high", "low", "close"):
        np.testing.assert_array_equal(getattr(panel, field), _matrix(expected[field]))
    np.testing.assert_allclose(panel.factor, _matrix(expected["factor"]), rtol=1e-15)
    np.testing.assert_array_equal(panel.final, np.array(expected["final"]).T)
    assert panel.excluded == expected["excluded"]
    found = [(j["symbol"], j["date"].isoformat(), j["reason"]) for j in panel.jumps.to_dicts()]
    assert found == [(a["symbol"], a["date"], a["reason"]) for a in expected["anomalies"]]


def _sessions(count: int) -> list[str]:
    return [f"2024-03-{4 + i:02d}" for i in range(count)]  # 2024-03-04 是星期一


def _flat(symbol: str, days: list[str], price: float = 10.0, events: list | None = None, **changes) -> dict:
    rows = [[day, price, price, price, price, "twse"] for day in days]
    return {"symbol": symbol, "category": "stock", "common": True, "rows": rows, "events": events or [], **changes}


def test_volume_is_rebased_across_share_changes_but_not_cash_dividends(tmp_path):
    days = _sessions(4)
    split = {"ex_date": days[2], "prev_close": 40.0, "ref_price": 10.0, "kind": "split"}
    cash = {"ex_date": days[2], "prev_close": 10.0, "ref_price": 9.5, "kind": "cash_dividend"}
    settings = make_settings(tmp_path)
    seed_market(settings, {"sessions": days, "symbols": [_flat("1101", days, events=[split]), _flat("1102", days, events=[cash])]})
    volume = load_panel(settings).extra("volume")
    np.testing.assert_allclose(volume[:, 0], [1e6, 1e6, 2.5e5, 2.5e5])  # 1 拆 4：之後的股數除以 4
    np.testing.assert_allclose(volume[:, 1], 1e6)
    np.testing.assert_allclose(load_panel(settings).extra("turnover")[:, 0], 1e7)


def test_net_buying_and_missing_rows(tmp_path):
    days = _sessions(2)
    settings = make_settings(tmp_path)
    seed_market(settings, {"sessions": days, "symbols": [_flat("1101", days), _flat("1102", days)]})
    row = dict.fromkeys(("investment_trust_buy", "investment_trust_sell", "dealer_buy", "dealer_sell"), 0.0)
    first = {"symbol": "1101", "date": date.fromisoformat(days[0]), "foreign_buy": 900.0, "foreign_sell": 400.0, "source": "twse"}
    seed_table(settings, "institutional", [{**first, **row}])
    net = load_panel(settings).extra("foreign_net")
    assert net[0].tolist() == [500.0, 0.0]  # 當天有公布、沒有列＝沒有進出
    assert np.isnan(net[1]).all()  # 整天沒有資料是缺值，不是 0


def test_market_cap_uses_a_snapshot_strictly_before_the_day(tmp_path):
    days = _sessions(5)
    settings = make_settings(tmp_path)
    second = _flat("1102", days, price=20.0)
    seed_market(settings, {"sessions": days, "symbols": [_flat("1101", days), second]})
    snapshot = date.fromisoformat(days[1])
    seed_table(
        settings, "issued_shares",
        [{"symbol": s, "market": m, "date": snapshot, "shares_issued": n, "source": "twse"}
         for s, m, n in (("1101", "TSE", 100), ("1102", "OTC", 100))],
    )
    panel = load_panel(settings)
    rank = panel.extra("market_cap_rank")
    assert np.isnan(rank[:2]).all()  # 快照當天還不能用
    np.testing.assert_array_equal(rank[2:], [[2, 1]] * 3)
    np.testing.assert_array_equal(panel.extra("market_cap")[2:], [[1000, 2000]] * 3)


def test_no_snapshot_gives_missing_not_an_error(tmp_path):
    days = _sessions(2)
    settings = make_settings(tmp_path)
    seed_market(settings, {"sessions": days, "symbols": [_flat("1101", days)]})
    assert np.isnan(load_panel(settings).extra("market_cap")).all()


@pytest.mark.parametrize("adjust", ["none", "forward"])
@pytest.mark.parametrize("interval", ["1w", "1mo"])
def test_resampling_matches_the_shared_samples(tmp_path, interval, adjust):
    """與前端同一份樣本；末端未走完的週期不產生訊號。"""
    sample = json.loads((CONTRACTS / "fixtures/resample/weekly_monthly.json").read_text(encoding="utf-8"))
    bars = sample["bars"]
    rows = [[*row, "twse"] for row in zip(*(bars[k] for k in ("date", "open", "high", "low", "close")), strict=True)]
    events = sample["events"] if adjust == "forward" else []
    settings = make_settings(tmp_path)
    seed_market(settings, {"sessions": bars["date"], "symbols": [{"symbol": "1101", "category": "stock", "rows": rows, "events": events}]})
    panel = load_panel(settings)
    view = View(panel, timeframe=interval)
    expected = sample["expected"][adjust][interval]
    scale = panel.factor[-1, 0]  # 向後復權 ÷ 最新因子＝前復權
    for field in ("open", "high", "low", "close"):
        want = [np.nan if v is None else v for v in expected[field]]
        np.testing.assert_allclose(view[field][:, 0] / scale, want, rtol=1e-9)
    assert [panel.days[r].isoformat() for r in view.signal_rows] == expected["date"]
    assert view.signal_days().sum() == len(expected["date"]) - 1


def test_weekly_flows_sum_and_balances_take_the_last_day(tmp_path):
    days = [*_sessions(5), "2024-03-11", "2024-03-12"]
    settings = make_settings(tmp_path)
    seed_market(settings, {"sessions": days, "symbols": [_flat("1101", days)]})
    seed_table(
        settings, "margin",
        [{"symbol": "1101", "date": date.fromisoformat(day), "margin_balance": 100.0 + i, "short_balance": 1.0, "source": "twse"}
         for i, day in enumerate(days[:4])],
    )
    view = View(load_panel(settings), np.array([0]), "1w")
    np.testing.assert_array_equal(view["volume"][:, 0], [5e6, 2e6])
    np.testing.assert_array_equal(view["margin_balance"][:, 0], [103.0, np.nan])  # 週五沒有資料，取週四
    expanded = view.expand(np.array([[1], [1]], dtype=np.uint8))
    assert expanded[:, 0].tolist() == [0, 0, 0, 0, 1, 0, 1]


def test_changed_data_is_not_mixed_into_an_old_panel(tmp_path):
    days = _sessions(3)
    settings = make_settings(tmp_path)
    seed_market(settings, {"sessions": days[:2], "symbols": [_flat("1101", days[:2])]})
    panel = load_panel(settings)
    seed_market(settings, {"sessions": days, "symbols": [_flat("1101", days)]})
    with pytest.raises(StalePanel):
        panel.extra("volume")


def test_empty_store_is_reported(tmp_path):
    with pytest.raises(PanelError):
        load_panel(make_settings(tmp_path))


def test_same_day_fill_accepts_only_prices_and_market_cap():
    allowed = set(EXECUTIONS["same_close"][1])
    late = {name for name, field in FIELDS.items() if field.available not in allowed}
    assert late == {"volume", "turnover", "foreign_net", "trust_net", "dealer_net", "margin_balance", "short_balance"}
    assert latest(["prior", "evening", "close"]) == "evening" and latest([]) == "prior"
