"""常駐服務：計算結果、進度、取消、逾時、停止、錯誤分類、資料更新。"""

from __future__ import annotations

import threading
import time

import pytest
from conftest import ensure_user
from service_support import portfolio, resolved, schema_errors, seeded, strategy

from kstock.backtest.panel import StalePanel
from kstock.backtest.worker.engine import Engine, Finished, Stopped
from kstock.backtest.worker.service import Stuck, Worker, recover_after
from kstock.userstate import UserStates


class FakeEngine:
    """照指定的方式執行：`action(progress, stop)` 的回傳值就是結果。"""

    def __init__(self, action) -> None:
        self.action = action

    def execute(self, kind, spec, progress, stop):
        return self.action(progress, stop)


def _finished(**changes) -> Finished:
    summary = dict.fromkeys(("net_profit_twd", "total_return", "annual_return", "sharpe", "max_drawdown", "closed_trades", "trials"))
    return Finished(**{"data_version": "2026-12-24+3f2a9c1d", "result": {"x": 1}, "summary": summary, **changes})


@pytest.fixture
def user(test_settings):
    return UserStates(test_settings).of(ensure_user(test_settings).id)


def submit(user, number: int = 1, spec: dict | None = None) -> str:
    return user.backtests.submit(
        "backtest", spec or strategy(), name="", spec_hash=f"{number:064x}", data_version="2026-12-24+3f2a9c1d", request_id="req-1"
    )[0]


def fake(settings, action, **changes) -> Worker:
    return Worker(settings, engine=FakeEngine(action), **{"report_s": 0.02, **changes})


def test_a_portfolio_run_from_queue_to_valid_contracts(tmp_path):
    settings = seeded(tmp_path)
    user = UserStates(settings).of(ensure_user(settings).id)
    job_id = submit(user, spec=resolved(portfolio()))
    worker = Worker(settings)
    worker.warm_up()
    assert worker.run_once() and not worker.run_once()

    job = user.backtests.get(job_id)
    assert job["state"] == "done", job["error"]
    assert schema_errors("api/backtest_job", job) == [] and schema_errors("api/backtest_result", job["result"]) == []
    result = job["result"]
    assert result["data_version"] == job["data_version"] == worker.engine.evaluator().panel.data_version

    exists, columns = user.backtests.trades(job_id)
    items = [dict(zip(columns, values, strict=True)) for values in zip(*columns.values(), strict=True)]
    page = {"job_id": job_id, "total": len(items), "offset": 0, "limit": 5000, "items": items}
    assert exists and items and schema_errors("api/backtest_trades", page) == []

    # 記帳守恆（V4）：各筆、各檔、逐年、逐月、出場原因加總都對得回淨損益
    net = result["metrics"]["net"]["net_profit_twd"]
    assert result["curve"]["equity"][-1] - result["capital_twd"] == pytest.approx(net, abs=0.01)
    assert sum(item["net_profit_twd"] for item in items) == pytest.approx(net, abs=0.01)
    assert sum(row["net_profit_twd"] for row in result["symbols"]) == pytest.approx(net, abs=0.01)
    assert sum(row["net_profit_twd"] for row in result["yearly"]) == pytest.approx(net, abs=0.01)
    closed = [item for item in items if item["status"] == "closed"]
    assert sum(row["net_profit_twd"] for row in result["exit_reasons"]) == pytest.approx(sum(i["net_profit_twd"] for i in closed), abs=0.01)
    assert sum(row["count"] for row in result["exit_reasons"]) == len(closed) == result["orders"]["closed_trades"]
    assert sum(row["closed_trades"] for row in result["yearly"]) == len(closed)
    costs = result["metrics"]["net"]
    assert costs["total_cost_twd"] == pytest.approx(costs["commission_twd"] + costs["tax_twd"] + costs["slippage_twd"])
    assert costs["commission_twd"] + costs["tax_twd"] == pytest.approx(
        sum(item["entry_cost"] + (item["exit_cost"] or 0) for item in items), abs=0.01
    )

    (row,) = user.backtests.list(offset=0, limit=5)[1]
    assert row["summary"]["net_profit_twd"] == net and row["summary"]["closed_trades"] == len(closed)


def test_single_symbol_runs_compare_with_holding_it(tmp_path):
    engine = Engine(seeded(tmp_path))
    spec = resolved(strategy())
    done = engine.execute("backtest", spec, lambda *_: None, threading.Event())
    held = done.result["metrics"]["buy_and_hold"]
    # 買進持有＝「任何時候都成立」的進場、不出場，應與直接這樣設定的策略相同
    # 對照不能套用策略的任何出場，新增出場時也一樣
    judged = strategy(exits=[{"block": name, "params": {}} for name in ("breakeven", "stale_exit", "profit_lock", "atr_stop", "atr_trail", "time_exit")])
    assert engine.execute("backtest", resolved(judged), lambda *_: None, threading.Event()).result["metrics"]["buy_and_hold"] == held
    always = resolved(strategy(entry={"block": "always", "params": {}}, exits=[]))
    direct = engine.execute("backtest", always, lambda *_: None, threading.Event())
    assert held["total_return"] == pytest.approx(direct.result["metrics"]["net"]["total_return"], rel=1e-12)
    assert done.result["curve"]["buy_and_hold"][-1] == pytest.approx(direct.result["curve"]["equity"][-1], rel=1e-12)
    assert engine.execute("backtest", resolved(portfolio()), lambda *_: None, threading.Event()).result["metrics"]["buy_and_hold"] is None


def test_revenue_strategies_show_how_many_stocks_have_no_revenue(tmp_path):
    engine = Engine(seeded(tmp_path))
    spec = resolved(portfolio(filters=[{"block": "revenue_growth", "params": {"min_growth": 0.0}}]))
    done = engine.execute("backtest", spec, lambda *_: None, threading.Event())
    notes = "\n".join(done.result["limitations"])
    assert done.trades["symbol"] and "1112" not in done.trades["symbol"]  # 1112 沒有營收
    assert "法定申報期限" in notes and "合併口徑" in notes and "2020 年 1／12 檔（8.3%）" in notes and "倖存者偏差" in notes
    plain = engine.execute("backtest", resolved(portfolio()), lambda *_: None, threading.Event()).result["limitations"]
    assert not any("營收" in note for note in plain)


def test_limitations_state_what_is_not_modelled(tmp_path):
    engine = Engine(seeded(tmp_path))
    spec = resolved(portfolio(filters=[{"block": "inst_net_buy", "params": {}}]))
    notes = "\n".join(engine.execute("backtest", spec, lambda *_: None, threading.Event()).result["limitations"])
    for text in ("未考慮漲跌停與單量", "處置股", "未做樣本外驗證"):
        assert text in notes
    picked = engine.execute("backtest", resolved(strategy()), lambda *_: None, threading.Event()).result["limitations"]
    assert any("選股偏差" in note for note in picked)
    assert not any("當沖" in note for note in picked)
    tight = strategy(entry={"block": "always", "params": {}}, exits=[{"block": "stop_loss", "params": {"pct": 0.005}}],
                     portfolio={"max_positions": 1, "reentry": "immediate"})
    done = engine.execute("backtest", resolved(tight), lambda *_: None, threading.Event())
    same_day = sum(a == b for a, b in zip(done.trades["entry_date"], done.trades["exit_date"], strict=True))
    assert same_day > 0 and any(f"有 {same_day} 筆在進場當天就出場" in note for note in done.result["limitations"])


def test_progress_is_visible_while_running(test_settings, user):
    job_id = submit(user)
    seen = threading.Event()

    def action(progress, stop):
        progress(2, 4, "逐日模擬")
        assert seen.wait(5)
        return _finished()

    runner = threading.Thread(target=fake(test_settings, action).run_once, daemon=True)
    runner.start()
    deadline = time.monotonic() + 5
    while user.backtests.get(job_id)["progress"] is None:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert user.backtests.get(job_id)["progress"] == {"done": 2, "total": 4, "label": "逐日模擬"}
    seen.set()
    runner.join(5)
    assert user.backtests.get(job_id)["state"] == "done"


def _until_stopped(progress, stop):
    if not stop.wait(5):
        raise AssertionError("沒有收到停下的要求")
    raise Stopped


def test_cancelling_a_running_job(test_settings, user):
    job_id = submit(user)

    def action(progress, stop):
        user.backtests.cancel(job_id)
        return _until_stopped(progress, stop)

    fake(test_settings, action).run_once()
    job = user.backtests.get(job_id)
    assert (job["state"], job["error"], job["result"]) == ("cancelled", None, None)


def test_cancelling_keeps_partial_results(test_settings, user):
    job_id = submit(user)

    def action(progress, stop):
        user.backtests.cancel(job_id)
        assert stop.wait(5)
        return _finished(partial=True)

    fake(test_settings, action).run_once()
    job = user.backtests.get(job_id)
    assert (job["state"], job["result"]) == ("cancelled", {"x": 1})


def test_a_deleted_or_recovered_run_stops(test_settings, user):
    job_id = submit(user)
    worker = fake(test_settings, _until_stopped)

    def action(progress, stop):
        worker.queue.recover("interrupted", "別處結案")
        return _until_stopped(progress, stop)

    worker.engine.action = action
    worker.run_once()
    assert user.backtests.get(job_id)["error"]["message"] == "別處結案", "已結案的紀錄不會被改寫"


def test_timeout_fails_the_job_and_the_queue_moves_on(test_settings, user):
    slow, quick = submit(user, 1), submit(user, 2)
    actions = iter([_until_stopped, lambda progress, stop: _finished()])
    worker = fake(test_settings, lambda *a: next(actions)(*a), timeout_s={"backtest": 0.05})
    assert worker.run_once() and worker.run_once()
    assert user.backtests.get(slow)["error"]["error_type"] == "timeout"
    assert user.backtests.get(quick)["state"] == "done"


def test_a_job_that_ignores_the_stop_request_ends_the_process(test_settings, user):
    """結束程序由 systemd 重啟；紀錄要先寫好，不能留在執行中。"""
    job_id = submit(user)
    release = threading.Event()
    worker = fake(test_settings, lambda *_: release.wait(5), timeout_s={"backtest": 0.05}, grace_s=0.05)
    with pytest.raises(Stuck):
        worker.run_once()
    release.set()
    assert user.backtests.get(job_id)["error"]["error_type"] == "timeout"


def test_stopping_the_service_fails_the_running_job_and_keeps_the_queue(test_settings, user):
    running, waiting = submit(user, 1), submit(user, 2)
    worker = fake(test_settings, _until_stopped)

    def action(progress, stop):
        worker.request_stop()
        return _until_stopped(progress, stop)

    worker.engine.action = action
    worker.warm_up = lambda: None
    worker.run_forever()
    assert user.backtests.get(running)["error"]["error_type"] == "interrupted"
    assert user.backtests.get(waiting)["state"] == "queued"


@pytest.mark.parametrize(
    ("exc", "kind", "text"),
    [
        (MemoryError(), "out_of_memory", "記憶體"),
        (KeyError("內部細節"), "bug", "KeyError"),
    ],
)
def test_failures_are_explained_without_internal_details(test_settings, user, exc, kind, text):
    job_id = submit(user)

    def action(progress, stop):
        raise exc

    fake(test_settings, action).run_once()
    error = user.backtests.get(job_id)["error"]
    assert error["error_type"] == kind and text in error["message"] and "內部細節" not in error["message"]


def test_impossible_requests_say_why(tmp_path):
    settings = seeded(tmp_path)
    user = UserStates(settings).of(ensure_user(settings).id)
    cases = {
        "交易日不足": strategy(period={"start": "2010-01-01", "end": "2010-12-31"}),
        "沒有這些代碼": strategy(universe={"block": "symbols", "params": {"symbols": ["9999"]}}),
    }
    ids = [submit(user, i, resolved(spec)) for i, spec in enumerate(cases.values())]
    worker = Worker(settings)
    for job_id, text in zip(ids, cases, strict=True):
        worker.run_once()
        error = user.backtests.get(job_id)["error"]
        assert error["error_type"] == "invalid_data" and text in error["message"]


@pytest.mark.parametrize(("result", "kind"), [("oom-kill", "out_of_memory"), ("signal", "interrupted"), ("", "interrupted")])
def test_a_killed_process_is_reported_right_away(test_settings, user, result, kind):
    job_id = submit(user)
    fake(test_settings, None).queue.claim()
    assert recover_after(result, test_settings) == 1
    assert user.backtests.get(job_id)["error"]["error_type"] == kind


def test_the_panel_is_reused_until_the_data_changes(tmp_path, monkeypatch):
    settings = seeded(tmp_path)
    engine = Engine(settings)
    first = engine.evaluator()
    assert engine.evaluator() is first
    monkeypatch.setattr(engine._store, "data_version", lambda: "2030-01-01+00000000")
    assert engine.evaluator() is not first


def test_data_updated_midway_is_recomputed(tmp_path, monkeypatch):
    engine = Engine(seeded(tmp_path))
    original, calls = engine._backtest, []

    def flaky(*args):
        calls.append(1)
        if len(calls) == 1:
            raise StalePanel("資料版本已更新")
        return original(*args)

    monkeypatch.setattr(engine, "_backtest", flaky)
    assert engine.execute("backtest", resolved(strategy()), lambda *_: None, threading.Event()).result
    assert len(calls) == 2

