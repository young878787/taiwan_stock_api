"""搜尋空間、期間切分與統計檢定。"""

from __future__ import annotations

import math
import random
from datetime import date

import numpy as np
import pytest
from optimize_support import CONTRACTS, request, resolved, schema_errors, weekdays

from kstock.backtest.blocks.check import SpecError
from kstock.backtest.optimize import space, stats
from kstock.backtest.optimize.plan import split

DAYS = weekdays(260 * 12)
FAST, SLOW = {"path": "entry.fast", "values": [15, 5, 10, 5]}, {"path": "entry.slow", "values": [10, 20]}


def test_grid_lists_every_combination_and_drops_contradictions():
    document = resolved(request(DAYS, [FAST, SLOW]))
    assert schema_errors("optimize_spec", document) == []
    assert document["space"][0]["values"] == [5, 10, 15], "由小到大、去除重複"
    listed = [space.params_at(document, p) for p in space.points(document)]
    assert len(listed) == space.total(document) == 6
    valid = [p for p in space.points(document) if space.candidate(document, p, CONTRACTS)]
    assert [tuple(space.params_at(document, p).values()) for p in valid] == [(5, 10), (5, 20), (10, 20), (15, 20)]


def test_random_search_is_reproducible_without_repeats():
    wide = [{"path": "entry.fast", "values": list(range(2, 60))}, {"path": "entry.slow", "values": list(range(60, 160))}]
    document = resolved(request(DAYS, wide, method="random", max_trials=300, seed=7))
    first = list(space.points(document))
    assert first == list(space.points(document)) and len(set(first)) == 300
    assert first != list(space.points({**document, "seed": 8}))
    assert all(p[0] < 58 and p[1] < 100 for p in first)
    assert len(list(space.points({**document, "max_trials": 5000 + 800}))) == 5800, "組合數在上限內就全跑"


def test_axes_reach_every_part_of_the_strategy():
    base = {
        "universe": {"block": "mcap_top", "params": {"n": 100}},
        "filters": [{"block": "min_turnover", "params": {}}],
        "ranking": {"block": "momentum", "params": {}},
        "exits": [{"block": "signal_off", "params": {}}, {"block": "stop_loss", "params": {"pct": 0.1}}],
        "portfolio": {"max_positions": 10},
    }
    wanted = {"universe.n": [50, 100], "filters.0.days": [5, 20], "ranking.order": ["high", "low"], "exits.1.pct": [0.05, 0.1],
              "portfolio.max_positions": [5, 10]}
    document = resolved(request(DAYS, [{"path": p, "values": v} for p, v in wanted.items()], base=base))
    spec = space.candidate(document, (0, 1, 1, 0, 0), CONTRACTS)
    assert spec["universe"]["params"]["n"] == 50 and spec["filters"][0]["params"]["days"] == 20
    assert spec["ranking"]["params"]["order"] == "low" and spec["exits"][1]["params"]["pct"] == 0.05
    assert spec["portfolio"]["max_positions"] == 5
    titles = [axis.title for axis in space.axes(document, CONTRACTS)]
    assert titles[3].startswith("出場「") and titles[4] == "最多同時持有"


@pytest.mark.parametrize(
    ("axes", "changes", "loc", "text"),
    [
        ([{"path": "entry.nope", "values": [1, 2]}], {}, ("space", 0, "path"), "沒有這個參數"),
        ([{"path": "ranking.days", "values": [1, 2]}], {}, ("space", 0, "path"), "沒有設定排名"),
        ([{"path": "weight.days", "values": [1, 2]}], {}, ("space", 0, "path"), "沒有設定權重"),
        ([{"path": "filters.0.days", "values": [1, 2]}], {}, ("space", 0, "path"), "沒有設定過濾"),
        ([{"path": "universe.symbols", "values": ["2330", "2317"]}], {}, ("space", 0, "path"), "代碼"),
        ([{"path": "portfolio.lot", "values": [1, 2]}], {}, ("space", 0, "path"), "不能搜尋"),
        ([{"path": "portfolio.max_positions", "values": [1, 900]}], {}, ("space", 0, "values", 1), "不正確"),
        ([{"path": "entry.fast", "values": [5, 100_000]}], {}, ("space", 0, "values", 1), "介於"),
        ([{"path": "entry.fast", "values": [5]}], {}, ("space",), "至少要有 2 組"),
        ([FAST, SLOW], {"max_trials": 5}, ("space",), "超過上限"),
        ([{"path": "entry.fast", "values": [30, 40]}], {}, ("space",), "互相矛盾"),
        ([FAST], {"validation": {"holdout_years": 10}}, None, None),
        ([FAST], {"validation": {"holdout_years": 10}, "base": {"period": {"start": "2015-01-01", "end": "2024-01-01"}}},
         ("validation", "holdout_years"), "不到 1 年"),
        ([FAST], {"base": {"entry": {"block": "ema_cross", "params": {"fast": 0}}}}, ("base", "entry", "params", "fast"), "介於"),
    ],
)
def test_bad_requests_point_at_the_field(axes, changes, loc, text):
    if loc is None:
        assert resolved(request(DAYS, axes, **changes))
        return
    with pytest.raises(SpecError) as caught:
        resolved(request(DAYS, axes, **changes))
    assert caught.value.loc == loc and text in caught.value.reason


HOLD = {"filters": [{"block": "min_turnover", "params": {}}],
        "exits": [{"block": "signal_off", "params": {}}, {"block": "max_hold", "params": {"days": 20}}, {"block": "stop_loss", "params": {}}]}
DAYS_AXIS = {"path": "filters.0.days", "values": [5, 10, 30], "also": ["exits.1.days"]}


def test_shared_positions_change_together():
    document = resolved(request(DAYS, [DAYS_AXIS, SLOW], base=HOLD, ordered=[["exits.1.days", "entry.slow"]]))
    assert schema_errors("optimize_spec", document) == [] and space.total(document) == 6
    found = [space.candidate(document, point, CONTRACTS) for point in space.points(document)]
    kept = [(s["filters"][0]["params"]["days"], s["exits"][1]["params"]["days"], s["entry"]["params"]["slow"]) for s in found if s]
    assert kept == [(5, 5, 10), (5, 5, 20), (10, 10, 20)], "兩處一起改；順序相反的不執行"
    assert space.params_at(document, (1, 1)) == {"filters.0.days": 10, "entry.slow": 20}, "結果仍以 path 為鍵"


def test_requests_without_sharing_keep_their_hash():
    plain, spelled = resolved(request(DAYS, [FAST])), resolved(request(DAYS, [{**FAST, "also": []}], ordered=[]))
    assert plain == spelled and "also" not in plain["space"][0] and "ordered" not in plain


@pytest.mark.parametrize(
    ("axis", "ordered", "loc", "text"),
    [
        ({"also": ["exits.7.days"]}, [], ("space", 0, "also", 0), "沒有設定出場"),
        ({"also": ["exits.1.days", "entry.nope"]}, [], ("space", 0, "also", 1), "沒有這個參數"),
        ({"also": ["exits.2.pct"]}, [], ("space", 0, "also", 0), "型別"),
        ({"also": ["portfolio.reentry"]}, [], ("space", 0, "also", 0), "型別"),
        ({"values": [5, 400]}, [], ("space", 0, "values", 1), "介於"),
        ({}, [["entry.fast", "ranking.n"]], ("ordered", 0, 1), "沒有設定排名"),
        ({}, [["portfolio.reentry", "entry.fast"]], ("ordered", 0, 0), "只能比較數字"),
        ({}, [["entry.slow", "filters.0.days"], ["filters.0.days", "entry.slow"]], ("space",), "互相矛盾"),
    ],
)
def test_bad_sharing_points_at_the_position(axis, ordered, loc, text):
    with pytest.raises(SpecError) as caught:
        resolved(request(DAYS, [{**DAYS_AXIS, **axis}], base=HOLD, ordered=ordered))
    assert caught.value.loc == loc and text in caught.value.reason


def test_all_twelve_exits_can_be_searched():
    """契約、模型與搜尋範圍的位置上限要一致：exits.0～exits.11。"""
    names = ("signal_off", "stop_loss", "take_profit", "trailing_stop", "max_hold", "rank_out",
             "breakeven", "stale_exit", "profit_lock", "atr_stop", "atr_trail", "time_exit")
    base = {"exits": [{"block": name, "params": {}} for name in names], "ranking": {"block": "momentum", "params": {}}}
    document = resolved(request(DAYS, [{"path": "exits.11.days", "values": [20, 40]}, {"path": "exits.8.trail", "values": [0.05, 0.1]}], base=base))
    assert schema_errors("optimize_spec", document) == [] and space.total(document) == 4
    beyond = {**document, "space": [{"path": "exits.12.days", "values": [20, 40]}]}
    assert schema_errors("optimize_spec", beyond)
    with pytest.raises(ValueError, match="exits"):
        resolved(request(DAYS, [{"path": "exits.12.days", "values": [20, 40]}], base=base))


def test_a_position_can_only_be_used_once():
    with pytest.raises(ValueError, match="不可重複"):
        resolved(request(DAYS, [DAYS_AXIS, {"path": "exits.1.days", "values": [1, 2]}], base=HOLD))


def test_the_name_does_not_change_the_hash():
    one, other = (resolved(request(DAYS, [FAST], base={"name": name})) for name in ("甲", "乙"))
    assert space.optimization_hash(one) == space.optimization_hash(other)
    assert space.optimization_hash(one) != space.optimization_hash({**one, "seed": 9})


VALIDATION = {"holdout_years": 2, "walk_forward": True, "train_years": 5, "test_years": 1}


def test_windows_roll_forward_and_never_touch_the_holdout():
    plan = split(DAYS, 0, len(DAYS) - 1, VALIDATION)
    (first, last), (kept, end) = plan.search, plan.holdout
    assert first == 0 and kept == last + 1 and end == len(DAYS) - 1
    assert DAYS[last] <= space.add_years(DAYS[-1], -2) < DAYS[kept]
    assert len(plan.windows) >= 4
    for window in plan.windows:
        assert window.test[0] == window.train[1] + 1 and window.test[1] <= last
        assert 4.9 < (DAYS[window.train[1]] - DAYS[window.train[0]]).days / 365.25 < 5.01
    for before, after in zip(plan.windows, plan.windows[1:], strict=False):
        assert after.test[0] == before.test[1] + 1, "各段測試期首尾相接"


def test_plan_edges():
    end = len(DAYS) - 1
    whole = split(DAYS, 0, end, {**VALIDATION, "holdout_years": 0, "walk_forward": False})
    assert (whole.search, whole.holdout, whole.windows) == ((0, end), None, [])
    assert split(DAYS, end - 600, end, VALIDATION) is None, "搜尋期太短"
    assert split(DAYS, end - 1000, end, VALIDATION).windows == []
    assert space.add_years(date(2024, 2, 29), 1) == date(2025, 2, 28)


def test_deflated_sharpe_matches_the_published_example():
    """論文的數值例：年化 Sharpe 2.5、日資料 1,250 天、100 次試驗、各組年化變異數 0.5、偏態 -3、峰態 10（一年以 250 日計）。"""
    threshold = stats.expected_best(100, math.sqrt(0.5 / 250))
    assert threshold == pytest.approx(0.1132, abs=1e-4)
    assert stats.exceed_probability(2.5 / math.sqrt(250), threshold, 1250, -3, 10) == pytest.approx(0.9004, abs=1e-4)


def test_deflated_sharpe_reads_the_daily_returns():
    rng = np.random.default_rng(0)
    returns, sharpes = rng.normal(0.001, 0.01, 1250), list(rng.normal(0, 0.5, 100))
    found = stats.deflated_sharpe(returns, sharpes)
    assert found["observed"] == pytest.approx(returns.mean() / returns.std(ddof=1) * math.sqrt(252))
    assert found["expected_max"] == pytest.approx(stats.expected_best(100, np.std(sharpes, ddof=1)))
    calm, crashy = (stats.exceed_probability(0.06, 0.02, 1250, skew, kurtosis) for skew, kurtosis in ((0, 3), (-3, 10)))
    assert crashy < calm, "偶爾大跌的策略要折減更多"


def test_more_trials_raise_the_bar():
    rng = random.Random(1)
    returns = np.array([rng.gauss(0.0007, 0.01) for _ in range(2500)])
    few, many = ([rng.gauss(0, 0.4) for _ in range(n)] for n in (5, 2000))
    assert stats.deflated_sharpe(returns, few)["probability"] > stats.deflated_sharpe(returns, many)["probability"]
    assert stats.deflated_sharpe(returns, [1.0]) is None and stats.deflated_sharpe(np.zeros(100), few) is None


def test_neighbours_and_stability():
    assert stats.neighbours((1, 1), (2, 0), [True, True]) and not stats.neighbours((1, 1), (1, 1), [True, True])
    assert not stats.neighbours((1, 1), (1, 2), [True, False]) and not stats.neighbours((1, 1), (3, 1), [True, True])
    assert stats.stability(1.0, [0.9, 0.8, 0.7]) == {"best": 1.0, "neighbor_median": 0.8, "neighbors": 3, "warning": False}
    assert stats.stability(1.0, [0.1, 0.4, 0.2])["warning"] is True
    assert stats.stability(1.0, []) == {"best": 1.0, "neighbor_median": None, "neighbors": 0, "warning": False}
