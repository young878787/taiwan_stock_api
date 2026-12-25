"""最佳化的執行：契約、可重現、取消，以及不自欺（V6）與找得到（V7）。"""

from __future__ import annotations

import json
import threading

import pytest
from optimize_support import engine, market, noise, request, run, schema_errors, weekdays

from kstock.backtest.worker.engine import Stopped

YEARS10 = weekdays(261 * 10)
FAST = {"path": "entry.fast", "values": [3, 5, 8, 12]}
SLOW = {"path": "entry.slow", "values": [10, 20, 40]}


@pytest.fixture(scope="module")
def random_market():
    return market(YEARS10, noise, symbols=3)


def _portfolio(**changes) -> dict:
    return {
        "universe": {"block": "all_common", "params": {}},
        "ranking": {"block": "momentum", "params": {"days": 10}},
        "portfolio": {"max_positions": 2},
        **changes,
    }


def test_result_meets_the_contract_and_is_identical_across_threads(tmp_path, random_market):
    """V5：同設定、同資料，1 條與 8 條執行緒的結果位元組相同。"""
    single = engine(tmp_path, random_market, workers=1)
    document = request(YEARS10, [FAST, SLOW, {"path": "portfolio.max_positions", "values": [1, 2]}], base=_portfolio(), constraints={"min_trades": 5})
    one = run(single, document)
    single._workers = 8
    single._evaluator = None
    eight = run(single, document)
    assert json.dumps(one.result) == json.dumps(eight.result) and one.summary == eight.summary

    result = one.result
    assert schema_errors("api/optimize_result", result) == []
    assert (result["planned"], result["completed"], result["invalid"], result["partial"]) == (24, 22, 2, False)
    assert [t["rank"] for t in result["trials"]] == list(range(1, 23))
    scores = [t["objective"] for t in result["trials"] if t["eligible"]]
    assert scores == sorted(scores, reverse=True)
    best = result["best"]
    assert best["params"] == result["trials"][0]["params"] and one.summary["trials"] == 22
    assert one.summary["total_return"] == best["holdout"]["total_return"], "清單摘要用保留期的數字，不用樣本內"


def test_the_best_holdout_equals_a_plain_backtest(tmp_path, random_market):
    """「用這組參數回測」跑同一段保留期，要得到一樣的數字。"""
    worker = engine(tmp_path, random_market)
    result = run(worker, request(YEARS10, [FAST, SLOW], constraints={"min_trades": 0})).result
    spec = {**result["best"]["spec"], "period": result["periods"]["holdout"]}
    again = worker.execute("backtest", spec, lambda *_: None, threading.Event()).result
    assert again["metrics"]["net"]["total_return"] == result["best"]["holdout"]["total_return"]
    assert again["orders"]["closed_trades"] == result["best"]["holdout"]["closed_trades"]
    assert again["metrics"]["benchmark"]["annual_return"] == pytest.approx(result["best"]["holdout_benchmark"])


def test_walk_forward_chains_the_test_windows(tmp_path, random_market):
    result = run(engine(tmp_path, random_market), request(YEARS10, [FAST, SLOW], constraints={"min_trades": 5})).result
    walk = result["walk_forward"]
    level = 1.0
    for window in walk["windows"]:
        level *= 1 + window["test_return"]
        assert window["train"]["end"] < window["test"]["start"] and window["test"]["end"] <= result["periods"]["search"]["end"]
    assert walk["curve"]["equity"][-1] == pytest.approx(level) == pytest.approx(1 + walk["metrics"]["total_return"])
    assert walk["metrics"]["closed_trades"] == sum(w["test_closed_trades"] for w in walk["windows"])
    assert (walk["curve"]["date"][0], walk["curve"]["date"][-1]) == (walk["windows"][0]["test"]["start"], walk["windows"][-1]["test"]["end"])


def test_future_prices_do_not_change_the_search(tmp_path):
    """把保留期的價格整段換掉，搜尋結果與選出的參數必須一模一樣。"""
    data = market(YEARS10, noise)
    rows = data["symbols"][0]["rows"]
    document = request(YEARS10, [FAST, SLOW], constraints={"min_trades": 5})
    before = run(engine(tmp_path / "a", data), document).result
    cut = before["periods"]["holdout"]["start"]
    data["symbols"][0]["rows"] = [r if r[0] < cut else [r[0], *(v * 1.05 if i % 2 else v for v in r[1:5]), r[5]] for i, r in enumerate(rows)]
    after = run(engine(tmp_path / "b", data), document).result
    for key in ("trials", "walk_forward", "deflated_sharpe", "stability"):
        assert before[key] == after[key]
    assert before["best"]["holdout"] != after["best"]["holdout"]


def test_no_eligible_combination_is_reported(tmp_path, random_market):
    result = run(engine(tmp_path, random_market), request(YEARS10, [FAST, SLOW], constraints={"min_trades": 100_000})).result
    assert schema_errors("api/optimize_result", result) == []
    assert result["best"] is None and result["deflated_sharpe"] is None and len(result["trials"]) == 11
    assert all(window["params"] is None and window["test_return"] == 0 for window in result["walk_forward"]["windows"])
    assert any("沒有任何一組符合條件" in note for note in result["limitations"])


def test_without_holdout_the_result_says_so(tmp_path, random_market):
    done = run(engine(tmp_path, random_market), request(YEARS10, [FAST], validation={"holdout_years": 0, "walk_forward": False}, constraints={"min_trades": 0}))
    result = done.result
    assert schema_errors("api/optimize_result", result) == []
    assert (result["periods"]["holdout"], result["walk_forward"], result["holdout_views"]) == (None, None, 0)
    assert result["best"]["holdout"] is None and done.summary["total_return"] is None
    assert any("沒有做樣本外驗證" in note for note in result["limitations"])


def test_cancelling_keeps_finished_combinations(tmp_path, random_market):
    worker, stop = engine(tmp_path, random_market, workers=1), threading.Event()
    seen = []

    def progress(done, total, label):
        seen.append((done, total, label))
        if done >= 3:
            stop.set()

    done = run(worker, request(YEARS10, [FAST, SLOW], constraints={"min_trades": 0}), stop, progress)
    result = done.result
    assert done.partial and result["partial"] and 3 <= result["completed"] < 11 and result["planned"] == 12
    assert schema_errors("api/optimize_result", result) == []
    assert result["best"] is not None and any("中途取消" in note for note in result["limitations"])
    assert (0, 12, "逐組回測") in seen

    stop = threading.Event()
    stop.set()
    with pytest.raises(Stopped):
        run(worker, request(YEARS10, [FAST, SLOW]), stop)


def test_pure_noise_is_never_called_significant(tmp_path):
    """V6：純隨機價格跑 500 組，折減後 Sharpe 不得顯著；樣本外平均扣成本後不為正。"""
    fast = {"path": "entry.fast", "values": list(range(2, 22))}
    slow = {"path": "entry.slow", "values": list(range(25, 125, 4))}
    outside = []
    for seed in range(3):
        worker = engine(tmp_path / str(seed), market(YEARS10, noise, symbols=20, seed=seed))
        base = _portfolio(portfolio={"max_positions": 10})
        result = run(worker, request(YEARS10, [fast, slow], base=base)).result
        assert result["completed"] == 500
        assert result["deflated_sharpe"]["significant"] is False
        outside += [result["best"]["holdout"]["annual_return"], result["walk_forward"]["metrics"]["annual_return"]]
    assert sum(outside) / len(outside) <= 0, outside


def test_a_planted_pattern_is_found(tmp_path):
    """V7：突破 20 日高點後連漲 10 天的市場，要找回 20 日或相鄰的值，而且保留期仍然有效。"""
    state = {"left": 0}

    def planted(t, rng, closes):
        if t == 0:
            state["left"] = 0
        if state["left"]:
            state["left"] -= 1
            return 0.0045 + rng.gauss(0, 0.006)
        if t > 20 and closes[-1] >= max(closes[-21:-1]) and closes[-1] > closes[-2]:
            state["left"] = 9
            return 0.0045
        return rng.gauss(-0.0025, 0.012)

    days = {"path": "entry.entry_n", "values": [5, 10, 20, 40, 60, 90]}
    hold = {"path": "exits.0.days", "values": [3, 10, 30, 60]}
    base = _portfolio(entry={"block": "breakout", "params": {}}, exits=[{"block": "max_hold", "params": {"days": 10}}],
                      portfolio={"max_positions": 5, "reentry": "immediate"})
    worker = engine(tmp_path, market(YEARS10, planted, symbols=8))
    result = run(worker, request(YEARS10, [days, hold], base=base)).result
    best = result["best"]
    assert best["params"]["entry.entry_n"] in (10, 20, 40) and best["params"]["exits.0.days"] in (3, 10, 30)
    assert best["holdout"]["annual_return"] > 0 and result["walk_forward"]["metrics"]["annual_return"] > 0
    assert result["deflated_sharpe"]["significant"] is True
