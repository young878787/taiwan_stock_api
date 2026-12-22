"""啟動補跑：缺漏交易日依序、首次啟動起點、截止、殘留 running、prices_final 捷徑、重建一次。"""

from __future__ import annotations

from datetime import date

from daemon_support import FRI, MON, SAT, SUN, THU, TUE, WED, Harness, ManualRunner, at, write_calendar, write_daily

from kstock.obs import NetworkError, UpstreamNotReady

DAILY = ("prices", "institutional", "prices_final", "margin", "corporate")


def day_rows(harness, job):
    return {row["trade_date"] for row in harness.rows(job) if row["state"] == "success"}


def ran_through_monday(tmp_path) -> Harness:
    """週一完整跑完（含 job_run 與補跑起點）。"""
    harness = Harness(tmp_path, at(MON, "09:00"))
    write_daily(harness.settings, MON)
    harness.start()
    harness.run_until(at(MON, "23:55"))
    harness.jobs.calls.clear()
    return harness


def test_catches_up_three_missing_trading_days_in_order(tmp_path):
    harness = ran_through_monday(tmp_path)
    harness.clock.now = at(FRI, "09:00")
    harness.restart()
    core = [(job, day) for job, day in harness.jobs.calls if job in DAILY]
    # 週二～週四依日期、同日依觸發時間；週五尚未到時間
    expected = [(job, day) for day in (TUE, WED, THU) for job in DAILY if job != "prices_final"]
    assert core == expected
    # 過去交易日的 prices 已取最終值 → prices_final 記 success 不重抓
    for day in (TUE, WED, THU):
        row = [r for r in harness.rows("prices_final") if r["trade_date"] == day.isoformat()]
        assert [r["state"] for r in row] == ["success"] and "不重抓" in row[0]["message"]
    # 補跑全部完成後只重建一次；之後 cross_check（週五 08:00 那次）再觸發一次
    names = harness.jobs.names()
    assert harness.jobs.of("serving_rebuild") == [THU, THU]
    assert names.index("serving_rebuild") > max(i for i, name in enumerate(names) if name == "corporate")
    assert {r["trigger"] for r in harness.rows("prices") if r["trade_date"] > MON.isoformat()} == {"catch_up"}
    # maintenance 不補跑；cross_check 只補最近一次
    assert harness.jobs.of("maintenance") == []
    assert harness.jobs.of("cross_check") == [THU]  # 最近一次（週五 08:00）檢查的是週四


def test_provisional_prices_still_need_prices_final(tmp_path):
    """當天 14:30 抓到的是暫值量；18:00 沒跑就停機，重啟後 prices_final 要真的執行。"""
    harness = Harness(tmp_path, at(MON, "14:00"))
    write_daily(harness.settings, MON)
    harness.start()
    harness.run_until(at(MON, "15:00"))
    harness.jobs.calls.clear()
    harness.clock.now = at(TUE, "09:00")
    harness.restart()
    assert harness.jobs.of("prices_final") == [MON]


def test_first_start_uses_last_daily_date_not_thirty_days(tmp_path):
    harness = Harness(tmp_path, at(FRI, "09:00"))
    write_daily(harness.settings, date(2026, 12, 17), WED)
    harness.start()
    assert sorted(set(harness.jobs.of("prices"))) == [WED, THU]
    # 重啟後起點不回退（job_run 已非空，但不得往前補 30 天）
    harness.jobs.calls.clear()
    harness.restart()
    assert harness.jobs.of("prices") == []


def test_first_start_on_empty_data_only_starts_today(tmp_path):
    harness = Harness(tmp_path, at(FRI, "15:00"))
    harness.start()
    assert set(harness.jobs.of("prices")) == {FRI}
    assert harness.jobs.of("cross_check") == [] and harness.jobs.of("weekly_refresh") == []


def test_window_is_limited_to_configured_days(tmp_path):
    harness = Harness(tmp_path, at(MON, "09:00"), catchup_days=3)
    write_daily(harness.settings, MON)
    harness.start()
    harness.run_until(at(MON, "23:55"))
    harness.jobs.calls.clear()
    harness.clock.now = at(FRI.replace(day=31), "09:00")  # 12/31（四）
    harness.restart()
    assert sorted(set(harness.jobs.of("prices"))) == [date(2026, 12, d) for d in (28, 29, 30)]


def test_weekly_refresh_only_latest_missed(tmp_path):
    harness = ran_through_monday(tmp_path)
    harness.clock.now = at(date(2027, 1, 8), "09:00")  # 中間兩個週日
    harness.restart()
    assert harness.jobs.of("weekly_refresh") == [date(2027, 1, 3)]


def test_past_deadline_catch_up_gets_sixty_minutes(tmp_path):
    harness = ran_through_monday(tmp_path)
    harness.jobs.script["prices"] = [UpstreamNotReady("x") for _ in range(20)]
    harness.clock.now = at(WED, "09:00")
    harness.restart()
    (row,) = [r for r in harness.rows("prices") if r["trade_date"] == TUE.isoformat()]
    assert row["state"] == "retry_wait"
    harness.run_until(at(WED, "09:55"))
    (row,) = [r for r in harness.rows("prices") if r["trade_date"] == TUE.isoformat()]
    assert row["state"] == "retry_wait"
    harness.run_until(at(WED, "10:00"))
    (row,) = [r for r in harness.rows("prices") if r["trade_date"] == TUE.isoformat()]
    assert row["state"] == "failed" and row["error_type"] == "upstream_not_ready"


def test_transient_failures_are_replanned_on_restart_but_bugs_are_not(tmp_path):
    harness = ran_through_monday(tmp_path)
    harness.jobs.script["prices"] = [NetworkError("x") for _ in range(20)]
    harness.jobs.script["institutional"] = [KeyError("bug")]
    harness.clock.now = at(TUE, "09:00")
    harness.run_until(at(TUE, "20:00"))
    harness.jobs.script.clear()
    harness.jobs.calls.clear()
    harness.clock.now = at(WED, "09:00")
    harness.restart()
    assert harness.jobs.of("prices") == [TUE]
    assert harness.jobs.of("institutional") == []


def test_orphan_running_row_becomes_failed_and_is_rerun(tmp_path):
    runner = ManualRunner("institutional")
    harness = Harness(tmp_path, at(MON, "16:00"), runner=runner)
    write_daily(harness.settings, MON)
    harness.start()
    harness.run_until(at(MON, "16:30"))
    assert harness.states("institutional") == [(MON.isoformat(), "running")]
    runner.hold.clear()
    harness.jobs.calls.clear()
    harness.restart()  # 前一個行程被 kill：執行緒消失、資料列停在 running
    rows = harness.rows("institutional")
    assert [r["state"] for r in rows] == ["failed", "success"]
    assert "重啟" in rows[0]["message"] and rows[1]["trigger"] == "catch_up"
    assert harness.jobs.of("institutional") == [MON]


def test_repeatedly_interrupted_job_stops_being_replanned(tmp_path):
    runner = ManualRunner("institutional")
    harness = Harness(tmp_path, at(MON, "16:00"), runner=runner)
    write_daily(harness.settings, MON)
    harness.start()
    harness.run_until(at(MON, "16:30"))
    for _ in range(5):
        harness.restart()
    states = [state for _, state in harness.states("institutional")]
    assert states == ["failed", "failed", "failed"]


def test_interrupted_rebuild_is_requeued(tmp_path):
    runner = ManualRunner("serving_rebuild")
    harness = Harness(tmp_path, at(MON, "14:00"), runner=runner)
    write_daily(harness.settings, MON)
    harness.start()
    harness.run_until(at(MON, "14:30"))
    assert harness.states("serving_rebuild") == [(MON.isoformat(), "running")]
    runner.hold.clear()
    harness.restart()
    assert [s for _, s in harness.states("serving_rebuild")] == ["failed", "success"]


def test_pending_retry_is_resumed_with_same_run_id(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:00"))
    write_daily(harness.settings, MON)
    harness.jobs.script["prices"] = [UpstreamNotReady("x")]
    harness.start()
    harness.run_until(at(MON, "14:30"))
    (before,) = harness.rows("prices")
    harness.clock.now = at(MON, "14:35")
    harness.restart()
    harness.run_until(at(MON, "14:45"))
    (after,) = harness.rows("prices")
    assert after["run_id"] == before["run_id"] and after["state"] == "success" and after["attempt"] == 2


def test_long_gap_without_restart_is_filled(tmp_path):
    """行程沒重啟但時鐘跳了（主機休眠）：之後的 step 仍補上缺的交易日。"""
    harness = ran_through_monday(tmp_path)
    harness.clock.now = at(THU, "09:00")
    harness.service.step()
    assert sorted(set(harness.jobs.of("prices"))) == [TUE, WED]


def test_holidays_are_not_backfilled(tmp_path):
    harness = ran_through_monday(tmp_path)
    write_calendar(harness.settings, {TUE: False, WED: True, THU: True})
    harness.clock.now = at(SAT, "09:00")
    harness.restart()
    assert sorted(set(harness.jobs.of("prices"))) == [WED, THU, FRI]
    assert TUE.isoformat() not in {r["trade_date"] for r in harness.rows("prices")}
    assert SUN not in harness.jobs.of("prices")


def test_new_upstream_success_resets_rebuild_interrupt_guard(tmp_path):
    runner = ManualRunner("serving_rebuild")
    harness = Harness(tmp_path, at(MON, "14:00"), runner=runner)
    write_daily(harness.settings, MON)
    harness.start()
    harness.run_until(at(MON, "14:30"))
    for _ in range(4):
        harness.restart()
    assert [s for _, s in harness.states("serving_rebuild")] == ["failed"] * 3  # 放棄
    runner.hold.clear()
    harness.run_until(at(MON, "18:00"))  # prices_final 成功 → 有新資料，重新嘗試
    assert harness.states("serving_rebuild")[-1] == (MON.isoformat(), "success")


def test_retry_that_expired_while_down_gets_a_catch_up_window(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:00"))
    write_daily(harness.settings, MON)
    harness.jobs.script["prices"] = [UpstreamNotReady("x")]
    harness.start()
    harness.run_until(at(MON, "14:30"))
    harness.clock.now = at(WED, "09:00")
    harness.restart()
    first = harness.rows("prices")[0]
    assert (first["state"], first["attempt"], first["trigger"]) == ("success", 2, "catch_up")


def test_queued_rows_of_a_removed_job_are_closed(tmp_path):
    harness = Harness(tmp_path, at(MON, "09:00"))
    harness.service.runs.add("retired_job", MON, "schedule")
    harness.start()
    (row,) = harness.rows("retired_job")
    assert row["state"] == "failed" and "移除" in row["message"]
