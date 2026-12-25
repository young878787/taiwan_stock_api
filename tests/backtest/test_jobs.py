"""背景工作佇列：狀態轉移、上限、逾時、工作程序崩潰與停機（spawn 子程序，實際跑）。"""

from __future__ import annotations

import time
from datetime import date

import pytest
from backtest_support import make_settings, seed_daily, seed_instrument, spec_of, wave, weekdays
from queue_tasks import crash_task, pid_task, raise_task, sleep_task

from conftest import ensure_user

from kstock.backtest.jobs import BacktestQueue, QueueFull
from kstock.userstate import UserStates

DAYS = weekdays(date(2024, 1, 2), 60)
VERSION = "2024-03-25+0123abcd"


def spec(seconds: float = 0.001):
    return spec_of("breakout", {"entry_n": 1, "exit_n": 1}, DAYS, initial_capital_twd=seconds)


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest.fixture
def store(settings):
    return UserStates(settings).of(ensure_user(settings).id)


@pytest.fixture
def queues():
    opened: list[BacktestQueue] = []
    yield opened
    for queue in opened:
        queue.close()


def make_queue(queues, settings, **kwargs) -> BacktestQueue:
    queue = BacktestQueue(settings, **kwargs)
    queues.append(queue)
    return queue


def wait(store, job_id, states=("done", "failed"), timeout=30.0):
    deadline = time.monotonic() + timeout
    while True:
        run = store.get_backtest_run(job_id)
        if run.state in states:
            return run
        assert time.monotonic() < deadline, f"工作停在 {run.state}"
        time.sleep(0.02)


def submit(queue, store, item, request_id=None):
    return queue.submit(store, item, data_version=VERSION, request_id=request_id)


def test_real_task_runs_in_a_child_process_and_stores_the_result(queues, store, settings):
    seed_daily(settings, "2330", DAYS, wave(len(DAYS)))
    seed_instrument(settings, "2330", "半導體業")
    queue = make_queue(queues, settings)
    created = submit(queue, store, spec_of("breakout", {"entry_n": 1, "exit_n": 1}, DAYS), request_id="req-1")
    assert (created.state, created.request_id, created.data_version) == ("queued", "req-1", VERSION)
    run = wait(store, created.job_id)
    assert run.state == "done", run.error
    assert run.result.period.bars == 60
    assert run.result.spec_hash == run.spec_hash
    assert run.data_version == run.result.data_version != VERSION  # 以實際讀到的版本為準
    assert run.started_at and run.finished_at


def test_input_problem_becomes_a_readable_failure(queues, store, settings):
    seed_daily(settings, "2317", DAYS, wave(len(DAYS)))
    queue = make_queue(queues, settings)
    run = wait(store, submit(queue, store, spec_of("breakout", {"entry_n": 1, "exit_n": 1}, DAYS)).job_id)
    assert (run.state, run.error.error_type) == ("failed", "no_data")
    assert "2330" in run.error.message


@pytest.mark.parametrize("task", [raise_task, crash_task])
def test_unexpected_failures_hide_internals_and_the_queue_recovers(queues, store, settings, task):
    queue = make_queue(queues, settings, task=task)
    run = wait(store, submit(queue, store, spec()).job_id)
    assert (run.state, run.error.error_type) == ("failed", "bug")
    assert "secret" not in run.error.message and "Traceback" not in run.error.message
    again = wait(store, submit(queue, store, spec()).job_id)
    assert again.state == "failed"


def test_timeout_stops_the_job_and_the_next_one_still_runs(queues, store, settings):
    queue = make_queue(queues, settings, task=sleep_task, timeout=3.0)
    slow = submit(queue, store, spec(60.0))
    fast = submit(queue, store, spec(0.001))
    run = wait(store, slow.job_id)
    assert (run.state, run.error.error_type) == ("failed", "timeout")
    assert "3" in run.error.message
    assert wait(store, fast.job_id).error.message == "睡醒了"


def test_capacity_counts_queued_and_running_jobs(queues, store, settings):
    queue = make_queue(queues, settings, task=sleep_task, capacity=2)
    first = submit(queue, store, spec(0.3))
    submit(queue, store, spec(0.001))
    with pytest.raises(QueueFull):
        submit(queue, store, spec(0.001))
    assert len(store.list_backtest_runs()) == 2
    wait(store, first.job_id)
    wait(store, store.list_backtest_runs()[0].job_id)
    submit(queue, store, spec(0.001))


def test_one_worker_runs_jobs_in_order(queues, store, settings):
    queue = make_queue(queues, settings, task=sleep_task)
    first, second = submit(queue, store, spec(1.0)), submit(queue, store, spec(0.001))
    wait(store, first.job_id, states=("running",))
    assert store.get_backtest_run(second.job_id).state == "queued"
    assert wait(store, second.job_id).state == "failed"


def test_worker_count_is_clamped_to_two(queues, store, settings):
    queue = make_queue(queues, settings, workers=8, task=pid_task)
    assert queue.workers == 2
    runs = [wait(store, submit(queue, store, spec()).job_id) for _ in range(4)]
    assert len({run.error.message for run in runs}) <= 2
    assert make_queue(queues, settings, workers=0).workers == 1


def test_close_does_not_wait_for_a_running_job(queues, store, settings):
    queue = make_queue(queues, settings, task=sleep_task)
    running = submit(queue, store, spec(60.0))
    queued = submit(queue, store, spec(60.0))
    wait(store, running.job_id, states=("running",))
    time.sleep(1.0)  # 讓子程序真的進入工作
    processes = queue.processes()
    assert processes and all(p.is_alive() for p in processes)
    started = time.monotonic()
    queue.close()
    assert time.monotonic() - started < 10.0
    assert not any(p.is_alive() for p in processes)
    with pytest.raises(QueueFull):
        submit(queue, store, spec())
    # 停機不改寫狀態：下次啟動由 fail_interrupted_runs() 標為失敗
    assert store.get_backtest_run(running.job_id).state == "running"
    assert store.get_backtest_run(queued.job_id).state == "queued"
    assert UserStates(settings).fail_interrupted_runs() == 2
    queue.close()


def test_result_goes_only_to_the_submitter(queues, store, settings):
    other = UserStates(settings).of(ensure_user(settings, "family", "member").id)
    queue = make_queue(queues, settings, task=raise_task)
    mine, theirs = submit(queue, store, spec()), submit(queue, other, spec())
    assert wait(store, mine.job_id).state == wait(other, theirs.job_id).state == "failed"
    assert store.get_backtest_run(theirs.job_id) is None and other.get_backtest_run(mine.job_id) is None
    assert [run.job_id for run in other.list_backtest_runs()] == [theirs.job_id]
