"""backtest_runs：狀態機、時間帶 +08:00、啟動時中斷回收。"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from userstate_support import example, open_store, schema_errors

from kstock.userstate import BacktestResult, InvalidTransition, UserStates, UserStateStore

SPEC_HASH = "a" * 64


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 22, 2, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def state(test_settings) -> UserStateStore:
    return open_store(test_settings, clock=Clock())


def _spec() -> dict:
    return example("strategy_spec", "valid_ema_cross_minimal.json")


def _result() -> dict:
    return example("backtest_result", "valid_done.json")


def _create(state, **kwargs):
    return state.create_backtest_run(_spec(), spec_hash=SPEC_HASH, **kwargs)


def test_full_lifecycle(state):
    run = _create(state, request_id="req-1", data_version="2026-12-18+3f2a9c1d")
    assert run.state == "queued"
    assert run.spec.to_contract() == _spec()
    assert (run.spec_hash, run.data_version, run.request_id) == (SPEC_HASH, "2026-12-18+3f2a9c1d", "req-1")
    assert run.submitted_at == "2026-12-22T10:00:01+08:00"
    assert run.started_at is None and run.finished_at is None
    assert schema_errors("backtest_job", run.to_job().to_contract()) == []

    running = state.update_backtest_run(run.job_id, "running")
    assert running.started_at == "2026-12-22T10:00:02+08:00" and running.finished_at is None

    done = state.update_backtest_run(run.job_id, "done", result=_result(), data_version="2026-12-19+00000000")
    assert done.state == "done" and done.finished_at == "2026-12-22T10:00:03+08:00"
    assert done.data_version == "2026-12-19+00000000"
    assert done.result == BacktestResult.model_validate(_result())
    assert state.get_backtest_run(run.job_id) == done
    job = done.to_job().to_contract()
    assert job["result"] == _result() and job["error"] is None
    assert schema_errors("backtest_job", job) == []


def test_result_stored_before_buy_and_hold_still_loads(state):
    """資料庫裡已存的舊結果沒有 buy_and_hold：要能讀回，且不得補出欄位。"""
    legacy = example("backtest_result", "valid_legacy_without_buy_and_hold.json")
    assert "buy_and_hold" not in legacy["metrics"] and "buy_and_hold" not in legacy["equity"]
    run = _create(state)
    state.update_backtest_run(run.job_id, "running")
    state.update_backtest_run(run.job_id, "done", result=legacy)
    assert state.get_backtest_run(run.job_id).to_job().to_contract()["result"] == legacy


def test_failed_run_records_error(state):
    run = _create(state)
    failed = state.update_backtest_run(run.job_id, "failed", error={"error_type": "bug", "message": "炸了"})
    assert failed.started_at is None and failed.finished_at is not None
    assert failed.error.message == "炸了"
    assert schema_errors("backtest_job", failed.to_job().to_contract()) == []


def test_done_requires_result_and_failed_requires_error(state):
    run = _create(state)
    state.update_backtest_run(run.job_id, "running")
    for kwargs in ({"state": "done"}, {"state": "failed"}, {"state": "done", "result": {"schema_version": 1}}):
        with pytest.raises((ValueError, ValidationError)):
            state.update_backtest_run(run.job_id, **kwargs)
    with pytest.raises(ValueError):
        state.update_backtest_run(run.job_id, "failed", result=_result(), error={"error_type": "bug", "message": "x"})
    assert state.get_backtest_run(run.job_id).state == "running"


@pytest.mark.parametrize(
    ("path", "bad"),
    [((), "queued"), ((), "done"), (("running",), "running"), (("running", "done"), "failed"), (("failed",), "running")],
)
def test_illegal_transitions_rejected(state, path, bad):
    run = _create(state)
    extra = {"done": {"result": _result()}, "failed": {"error": {"error_type": "bug", "message": "x"}}}
    for step in path:
        state.update_backtest_run(run.job_id, step, **extra.get(step, {}))
    before = state.get_backtest_run(run.job_id)
    with pytest.raises(InvalidTransition):
        state.update_backtest_run(run.job_id, bad, **extra.get(bad, {}))
    assert state.get_backtest_run(run.job_id) == before


def test_unknown_job_returns_none(state):
    missing = "00000000-0000-4000-8000-000000000000"
    assert state.get_backtest_run(missing) is None
    assert state.update_backtest_run(missing, "running") is None


@pytest.mark.parametrize(
    "kwargs",
    [{"spec_hash": "abc"}, {"data_version": "2026-12-18"}, {"job_id": "not-a-uuid"}],
    ids=["spec_hash", "data_version", "job_id"],
)
def test_create_validates_fields(state, kwargs):
    with pytest.raises((ValueError, ValidationError)):
        state.create_backtest_run(_spec(), **{"spec_hash": SPEC_HASH} | kwargs)
    assert state.list_backtest_runs() == []


def test_create_validates_spec_and_rejects_duplicate_job_id(state):
    with pytest.raises(ValidationError):
        state.create_backtest_run(
            example("strategy_spec", "invalid_short_not_in_v1.json"), spec_hash=SPEC_HASH
        )
    run = _create(state, job_id="7e1d2c3b-4a5f-4e6d-8c7b-9a0f1e2d3c4b")
    with pytest.raises(ValueError, match="job_id"):
        _create(state, job_id=run.job_id)


def test_list_newest_first_with_filter_and_limit(state):
    ids = [_create(state).job_id for _ in range(3)]
    state.update_backtest_run(ids[1], "running")
    assert [r.job_id for r in state.list_backtest_runs()] == ids[::-1]
    assert [r.job_id for r in state.list_backtest_runs(state="queued")] == [ids[2], ids[0]]
    assert [r.job_id for r in state.list_backtest_runs(limit=1)] == [ids[2]]


def test_fail_interrupted_runs_only_touches_unfinished(state, test_settings):
    queued, running, done = [_create(state).job_id for _ in range(3)]
    state.update_backtest_run(running, "running")
    state.update_backtest_run(done, "running")
    finished = state.update_backtest_run(done, "done", result=_result())

    assert UserStates(test_settings).fail_interrupted_runs() == 2
    for job_id in (queued, running):
        run = state.get_backtest_run(job_id)
        assert run.state == "failed" and run.finished_at.endswith("+08:00")
        assert run.error.error_type == "bug" and "中斷" in run.error.message
        assert schema_errors("backtest_job", run.to_job().to_contract()) == []
    assert state.get_backtest_run(done) == finished
    assert UserStates(test_settings).fail_interrupted_runs() == 0


def test_default_clock_is_taipei(test_settings):
    run = open_store(test_settings).create_backtest_run(_spec(), spec_hash=SPEC_HASH)
    assert run.submitted_at.endswith("+08:00")
    assert abs(datetime.fromisoformat(run.submitted_at) - datetime.now(timezone.utc)) < timedelta(minutes=1)


def test_naive_clock_rejected(test_settings):
    state = open_store(test_settings, clock=lambda: datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="時區"):
        state.create_backtest_run(_spec(), spec_hash=SPEC_HASH)


def test_only_one_thread_can_claim_a_queued_run(state):
    job_id = _create(state).job_id
    barrier = threading.Barrier(8)
    outcomes: list[str] = []

    def claim():
        barrier.wait(timeout=10)
        try:
            state.update_backtest_run(job_id, "running")
            outcomes.append("ok")
        except InvalidTransition:
            outcomes.append("rejected")

    threads = [threading.Thread(target=claim) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["ok"] + ["rejected"] * 7


def test_runs_are_invisible_to_other_users(state, test_settings):
    other = open_store(test_settings, "family")
    job_id = _create(state).job_id
    assert other.get_backtest_run(job_id) is None and other.list_backtest_runs() == []
    assert other.update_backtest_run(job_id, "running") is None
    assert state.get_backtest_run(job_id).state == "queued"
