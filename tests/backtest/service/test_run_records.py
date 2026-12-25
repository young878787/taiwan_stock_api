"""回測紀錄與佇列：去重、每人上限、保存筆數、認領、取消、回收、兩人隔離、第一版紀錄。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from conftest import ensure_user, race_behind_row_lock
from service_support import schema_errors, strategy

from kstock.db import open_database
from kstock.userstate import UserStates
from kstock.userstate.backtests.runs import KEEP, MAX_WAITING, RunActive, RunQueue, TooManyRuns

VERSION = "2026-12-24+3f2a9c1d"
UNKNOWN = "99999999-9999-4999-8999-999999999999"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 25, 2, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def states(test_settings):
    return UserStates(test_settings, clock=Clock())


@pytest.fixture
def mine(states, test_settings):
    return states.of(ensure_user(test_settings, "mine").id)


@pytest.fixture
def theirs(states, test_settings):
    return states.of(ensure_user(test_settings, "theirs", role="member").id)


@pytest.fixture
def queue(test_settings):
    return RunQueue(test_settings, Clock())


def submit(store, number: int = 1, **changes) -> tuple[str, bool]:
    given = {"name": "", "spec_hash": f"{number:064x}", "data_version": VERSION, "request_id": "req-1", **changes}
    return store.backtests.submit("backtest", strategy(), **given)


def finish(queue, job_id: str, **changes) -> bool:
    summary = {"net_profit_twd": 1.0, "total_return": 0.1, "annual_return": 0.1, "sharpe": 1.0, "max_drawdown": 0.1,
               "closed_trades": 3, "trials": None}
    given = {"result": {"x": 1}, "summary": summary, "trades": {"id": [1, 2], "symbol": ["1101", "1102"]}, **changes}
    return queue.finish(job_id, "done", **given)


def test_life_of_a_run(mine, queue):
    job_id, created = submit(mine, name="我的策略")
    assert created
    waiting = mine.backtests.get(job_id)
    assert (waiting["state"], waiting["queue_position"], waiting["name"]) == ("queued", 0, "我的策略")
    assert waiting["submitted_at"].endswith("+08:00") and waiting["started_at"] is None

    run = queue.claim()
    assert (run.job_id, run.user_id, run.kind, run.request_id) == (job_id, mine.user_id, "backtest", "req-1")
    assert queue.report(job_id, {"done": 1, "total": 4, "label": "計算訊號"}) is False
    running = mine.backtests.get(job_id)
    assert running["state"] == "running" and running["queue_position"] is None
    assert running["progress"] == {"done": 1, "total": 4, "label": "計算訊號"}
    assert schema_errors("api/backtest_job", running) == []

    assert finish(queue, job_id, data_version="2026-12-25+00000000")
    done = mine.backtests.get(job_id)
    assert (done["state"], done["result"], done["progress"]) == ("done", {"x": 1}, None)
    assert done["data_version"] == "2026-12-25+00000000", "實際使用的版本以計算當下為準"
    assert mine.backtests.trades(job_id) == (True, {"id": [1, 2], "symbol": ["1101", "1102"]})
    assert finish(queue, job_id) is False, "結案後晚到的結果直接丟棄"


def test_same_settings_and_data_reuse_the_run(mine, theirs, queue):
    first, _ = submit(mine)
    assert submit(mine) == (first, False), "排隊中的也算"
    queue.claim()
    finish(queue, first)
    assert submit(mine) == (first, False)
    assert submit(mine, data_version="2026-12-25+00000000")[1], "資料更新後要重算"
    assert submit(theirs)[1], "不會拿到別人的結果"


def test_failed_and_cancelled_runs_can_be_submitted_again(mine, queue):
    first, _ = submit(mine)
    queue.claim()
    queue.finish(first, "failed", error={"error_type": "bug", "message": "x"})
    second, created = submit(mine)
    assert created and mine.backtests.cancel(second)
    assert submit(mine)[1]


def test_waiting_limit_is_per_user(mine, theirs, queue):
    for number in range(MAX_WAITING):
        submit(mine, number)
    with pytest.raises(TooManyRuns, match=str(MAX_WAITING)):
        submit(mine, 99)
    assert submit(mine, 0) == (mine.backtests.list(offset=MAX_WAITING - 1, limit=1)[1][0]["job_id"], False), "重複的不占名額"
    assert submit(theirs)[1]
    queue.claim()
    with pytest.raises(TooManyRuns):
        submit(mine, 99)  # 執行中的也算


def test_simultaneous_submissions_cannot_exceed_the_limit(mine, test_settings):
    def one(number):
        def run():
            try:
                return submit(mine, number)[1]
            except TooManyRuns:
                return False
        return run

    for number in range(MAX_WAITING - 2):
        submit(mine, number)
    lock = "SELECT 1 FROM app.users WHERE id = %s FOR UPDATE"
    results = race_behind_row_lock(test_settings, lock, (mine.user_id,), *[one(100 + n) for n in range(4)])
    assert results.count(True) == 2
    assert mine.backtests.list(offset=0, limit=100)[0] == MAX_WAITING


def test_only_one_run_at_a_time_in_submission_order(mine, theirs, queue):
    first, _ = submit(mine, 1)
    second, _ = submit(theirs, 1)
    third, _ = submit(mine, 2)
    assert [mine.backtests.get(third)["queue_position"], theirs.backtests.get(second)["queue_position"]] == [2, 1]
    assert queue.claim().job_id == first
    assert queue.claim() is None, "全服務同時只有一件"
    finish(queue, first)
    assert queue.claim().job_id == second


def test_cancel(mine, queue):
    waiting, _ = submit(mine, 1)
    assert mine.backtests.cancel(waiting)
    assert mine.backtests.get(waiting)["state"] == "cancelled"
    assert queue.claim() is None

    running, _ = submit(mine, 2)
    queue.claim()
    assert mine.backtests.cancel(running)
    assert mine.backtests.get(running)["state"] == "running", "執行中的要等服務在檢查點停下"
    assert queue.report(running, None) is True
    queue.finish(running, "cancelled")
    with pytest.raises(RunActive, match="已經結束"):
        mine.backtests.cancel(running)


def test_delete_needs_a_finished_run(mine, queue, test_settings):
    job_id, _ = submit(mine)
    with pytest.raises(RunActive, match="先取消"):
        mine.backtests.delete(job_id)
    queue.claim()
    with pytest.raises(RunActive):
        mine.backtests.delete(job_id)
    finish(queue, job_id)
    assert mine.backtests.delete(job_id) and mine.backtests.get(job_id) is None
    assert not mine.backtests.delete(job_id)
    with open_database(test_settings).connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM app.backtest_trades").fetchone()["n"] == 0


def test_history_keeps_the_newest_and_every_pinned_run(mine, queue, test_settings):
    pinned, _ = submit(mine, 0)
    mine.backtests.update(pinned, pinned=True)
    queue.claim()
    finish(queue, pinned)
    with open_database(test_settings).connection() as conn:
        conn.execute(
            "INSERT INTO app.backtest_runs (user_id, job_id, state, spec, spec_hash, submitted_at, engine) "
            "SELECT %s, gen_random_uuid(), 'done', %s::jsonb, lpad(n::text, 64, '0'), now(), 2 FROM generate_series(1, %s) AS n",
            (mine.user_id, json.dumps(strategy()), KEEP + 5),
        )
    newest, _ = submit(mine, 999)
    total, rows = mine.backtests.list(offset=0, limit=100)
    assert total == KEEP + 2 and rows[0]["job_id"] == newest
    assert mine.backtests.get(pinned) is not None
    assert len(mine.backtests.list(offset=total - 1, limit=100)[1]) == 1


def test_rename_and_pin_are_independent(mine):
    job_id, _ = submit(mine, name="甲")
    assert mine.backtests.update(job_id, pinned=True) and mine.backtests.update(job_id, name="乙")
    job = mine.backtests.get(job_id)
    assert (job["name"], job["pinned"]) == ("乙", True)


def test_other_users_do_not_exist(mine, theirs, queue):
    job_id, _ = submit(mine)
    other = theirs.backtests
    assert other.get(job_id) is None and other.list(offset=0, limit=10) == (0, [])
    assert other.trades(job_id) == (False, None)
    assert not other.update(job_id, name="x") and not other.cancel(job_id) and not other.delete(job_id)
    queue.claim()
    finish(queue, job_id)
    assert not other.delete(job_id) and other.trades(job_id) == (False, None)
    assert mine.backtests.get(job_id)["name"] == ""


def test_recover_fails_the_interrupted_run_and_keeps_the_queue(mine, queue):
    running, _ = submit(mine, 1)
    waiting, _ = submit(mine, 2)
    queue.claim()
    assert queue.recover("interrupted", "回測服務停止") == 1
    failed = mine.backtests.get(running)
    assert (failed["state"], failed["error"]) == ("failed", {"error_type": "interrupted", "message": "回測服務停止"})
    assert schema_errors("api/backtest_job", failed) == []
    assert queue.claim().job_id == waiting


# ── 第一版的紀錄 ──


def _old_run(settings, user_id: str, state: str = "done") -> str:
    spec = {"schema_version": 1, "template": "ema_cross", "params": {"fast": 12, "slow": 26}, "symbol": "2330",
            "start": "2016-01-04", "end": "2026-12-18", "cost": {"slippage_bps": 5}}
    net = {"total_return": 1.5, "annual_return": 0.09, "sharpe": 0.8, "max_drawdown": -0.25, "trades": 40}
    error = {"error_type": "bug", "message": "舊的錯誤"} if state == "failed" else None
    with open_database(settings).connection() as conn:
        row = conn.execute(
            "INSERT INTO app.backtest_runs (user_id, job_id, state, spec, spec_hash, submitted_at, finished_at, result, error) "
            "VALUES (%s, gen_random_uuid(), %s, %s::jsonb, %s, now(), now(), %s::jsonb, %s::jsonb) RETURNING job_id",
            (user_id, state, json.dumps(spec), "0" * 64, json.dumps({"metrics": {"net": net}}) if state == "done" else None,
             json.dumps(error) if error else None),
        ).fetchone()
    return str(row["job_id"])


@pytest.mark.parametrize("state", ["done", "failed"])
def test_first_version_runs_stay_visible_and_can_be_rerun(mine, test_settings, state):
    job_id = _old_run(test_settings, mine.user_id, state)
    job = mine.backtests.get(job_id)
    assert job["legacy"] and job["result"] is None
    assert schema_errors("api/backtest_job", job) == []
    assert job["spec"]["entry"] == {"block": "ema_cross", "params": {"fast": 12, "slow": 26}}
    assert (job["spec"]["execution"]["price"], job["spec"]["execution"]["slippage_bps"]) == ("same_close", 5.0)
    (row,) = mine.backtests.list(offset=0, limit=10)[1]
    assert row["summary"] == (None if state == "failed" else {
        "net_profit_twd": None, "total_return": 1.5, "annual_return": 0.09, "sharpe": 0.8, "max_drawdown": 0.25,
        "closed_trades": None, "trials": None,
    })
    assert mine.backtests.trades(job_id) == (True, None)


def test_unfinished_first_version_runs_are_closed(mine, queue, test_settings):
    job_id = _old_run(test_settings, mine.user_id, "queued")
    assert queue.claim() is None, "新引擎不能執行第一版的設定"
    queue.recover("interrupted", "回測服務停止")
    assert mine.backtests.get(job_id)["state"] == "failed"
