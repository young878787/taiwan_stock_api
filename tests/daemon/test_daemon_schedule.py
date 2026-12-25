"""D10 狀態機與排程：觸發、重試窗、截止、休市、連鎖、跨午夜、週排程、次日工作。"""

from __future__ import annotations

import io

from daemon_support import FRI, MON, SAT, SUN, THU, TUE, WED, Harness, at, write_calendar, write_daily

from kstock.ingest.job import JobResult
from kstock.obs import (
    DataConflict,
    HolidayError,
    NetworkError,
    QualityGateFailed,
    RateLimited,
    UpstreamNotReady,
    UpstreamSchemaChanged,
)
from kstock.obs import setup_logging, shutdown_logging
from kstock.obs.alerts import AlertStore


def open_alerts(harness) -> set[tuple[str, str]]:
    store = AlertStore.from_settings(harness.settings)
    return {(a["rule"], a["key"]) for a in store.list(open_only=True)}


def started(tmp_path, day=MON, clock="09:00") -> Harness:
    harness = Harness(tmp_path, at(day, clock))
    harness.start()
    return harness


def test_full_trading_day_runs_in_order_and_chains_after_each_writer(tmp_path):
    harness = started(tmp_path)
    assert harness.jobs.calls == [("database_backup", MON)]  # 03:30 沒開機：當天補做
    harness.jobs.calls.clear()
    harness.run_until(at(MON, "23:59"))
    assert harness.jobs.names() == [
        "prices",
        "serving_rebuild",
        "intraday_bars",
        "institutional",
        "prices_final",
        "serving_rebuild",
        "margin",
        "corporate",
        "serving_rebuild",
    ]
    assert {day for _, day in harness.jobs.calls} == {MON}
    assert all(row["state"] == "success" for row in harness.rows())
    assert [r["trigger"] for r in harness.rows("serving_rebuild")] == ["chained"] * 3
    assert harness.rows("prices")[0]["rows"] == 10


def test_run_context_reaches_job_and_run_id_is_recorded(tmp_path):
    seen = {}

    def capture(ctx):
        from kstock.obs import current_context

        seen.update(current_context(), ctx_run_id=ctx.run_id)
        return JobResult()

    harness = Harness(tmp_path, at(MON, "14:00"))
    harness.jobs.script["prices"] = [capture]
    harness.start()
    harness.run_until(at(MON, "14:30"))
    run_id = harness.rows("prices")[0]["run_id"]
    assert seen["run_id"] == seen["ctx_run_id"] == run_id
    assert seen["job"] == "prices" and seen["trade_date"] == MON


def test_not_ready_retries_quietly_then_fails_at_deadline_with_alert(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:00"))
    harness.jobs.script["prices"] = [UpstreamNotReady("尚未公告") for _ in range(20)]
    harness.start()
    harness.run_until(at(MON, "15:55"))
    (row,) = harness.rows("prices")
    assert row["state"] == "retry_wait" and row["attempt"] == 9  # 14:30 起每 10 分鐘（步進 5 分）
    assert row["error_type"] == "upstream_not_ready"
    assert ("job_failed", "prices") not in open_alerts(harness)

    harness.run_until(at(MON, "16:00"))
    (row,) = harness.rows("prices")
    assert row["state"] == "failed" and row["finished_at"] is not None
    assert ("job_failed", "prices") in open_alerts(harness)
    assert harness.jobs.of("serving_rebuild") == []
    assert len(harness.jobs.of("prices")) == 9


def test_retry_succeeds_within_window(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:00"))
    harness.jobs.script["prices"] = [NetworkError("逾時"), UpstreamNotReady("尚未公告")]
    harness.start()
    harness.run_until(at(MON, "15:00"))
    (row,) = harness.rows("prices")
    assert row["state"] == "success" and row["attempt"] == 3 and row["error_type"] is None
    assert harness.jobs.of("serving_rebuild") == [MON]


def test_rate_limited_takes_larger_of_interval_and_backoff_and_saves_payload(tmp_path):
    from kstock.adapters.official import RawResponse

    def limited(ctx):
        ctx.official.last = RawResponse("twse", "MI_INDEX", "https://example.invalid", {}, b"<html>")
        return RateLimited("封鎖頁", retry_after=1500)

    harness = Harness(tmp_path, at(MON, "14:00"))
    harness.jobs.script["prices"] = [limited, limited, limited]
    harness.start()
    harness.run_until(at(MON, "14:54"), minutes=1)
    # retry_after 25 分鐘大於 interval 10 分鐘與退避秒數
    assert len(harness.jobs.of("prices")) == 1
    harness.run_until(at(MON, "14:55"), minutes=1)
    assert len(harness.jobs.of("prices")) == 2
    (row,) = harness.rows("prices")
    assert "twse-MI_INDEX-2.json.gz" in row["message"]  # 訊息指向最後一次的現場
    folder = harness.settings.log_dir / "payloads" / row["run_id"]
    assert sorted(p.name for p in folder.iterdir()) == ["twse-MI_INDEX-2.json.gz", "twse-MI_INDEX.json.gz"]
    harness.run_until(at(MON, "15:25"), minutes=1)
    assert len(harness.jobs.of("prices")) == 3


def test_three_rate_limits_within_an_hour_raise_yellow(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:00"))
    harness.jobs.script["prices"] = [RateLimited("428") for _ in range(3)]
    harness.start()
    harness.run_until(at(MON, "14:52"), minutes=1)
    assert len(harness.jobs.of("prices")) == 3
    assert ("rate_limited", "prices") in open_alerts(harness)


def test_schema_change_fails_immediately_without_retry(tmp_path):
    from kstock.adapters.official import RawResponse

    def changed(ctx):
        ctx.official.last = RawResponse("twse", "T86", "https://example.invalid", {}, b'{"x":1}')
        return UpstreamSchemaChanged("欄位改了 token=secret-finmind-token")

    harness = Harness(tmp_path, at(MON, "16:00"))
    harness.jobs.script["institutional"] = [changed]
    setup_logging(harness.settings, clock=harness.clock, stream=io.StringIO())
    try:
        harness.start()
        harness.run_until(at(MON, "20:00"))
    finally:
        shutdown_logging()
    (row,) = harness.rows("institutional")
    assert row["state"] == "failed" and row["attempt"] == 1
    assert row["error_type"] == "upstream_schema_changed"
    assert "secret-finmind-token" not in row["message"] and "twse-T86.json.gz" in row["message"]
    assert ("job_failed", "institutional") in open_alerts(harness)
    logs = "".join(p.read_text(encoding="utf-8") for p in harness.settings.log_dir.glob("**/*.jsonl"))
    assert "job_failed" in logs and "secret-finmind-token" not in logs


def test_quality_gate_quarantines_and_alerts_until_next_success(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:00"))
    harness.jobs.script["prices"] = [QualityGateFailed("筆數不足")]
    harness.start()
    harness.run_until(at(MON, "18:05"))
    assert harness.states("prices") == [(MON.isoformat(), "quarantined")]
    assert ("job_quarantined", "prices") in open_alerts(harness)
    assert len(harness.jobs.of("prices")) == 1

    harness.run_until(at(TUE, "14:35"))
    assert harness.states("prices")[-1] == (TUE.isoformat(), "success")
    assert ("job_quarantined", "prices") not in open_alerts(harness)


def test_bug_fails_without_retry_and_alert_survives_until_that_day_succeeds(tmp_path):
    harness = Harness(tmp_path, at(FRI, "14:00"))
    harness.jobs.script["prices"] = [KeyError("boom")]
    harness.start()
    harness.run_until(at(FRI, "14:35"))
    assert harness.rows("prices")[0]["error_type"] == "bug"
    assert ("job_failed", "prices") in open_alerts(harness)

    harness.run_until(at(SAT, "14:35"), minutes=15)  # 週六記 skipped_holiday，不得讓告警解除
    assert harness.states("prices")[-1] == (SAT.isoformat(), "skipped_holiday")
    assert ("job_failed", "prices") in open_alerts(harness)

    harness.run_until(at(SUN.replace(day=28), "14:35"), minutes=15)
    assert harness.states("prices")[-1] == ("2026-12-28", "success")
    assert ("job_failed", "prices") in open_alerts(harness)  # 週一成功，但正本仍缺週五

    harness.service.runs.add_rerun_request("prices", FRI)
    harness.run_until(at(SUN.replace(day=28), "14:40"))
    assert ("job_failed", "prices") not in open_alerts(harness)
    alerts = AlertStore.from_settings(harness.settings).list()
    assert [a["state"] for a in alerts if a["rule"] == "job_failed"] == ["resolved"]


def test_weekend_records_skipped_holiday_without_running(tmp_path):
    harness = started(tmp_path, SAT)
    harness.run_until(at(SAT, "23:55"), minutes=15)
    assert harness.jobs.of("prices") == [] and harness.jobs.of("margin") == []
    assert harness.states("prices") == [(SAT.isoformat(), "skipped_holiday")]
    assert harness.states("margin") == [(SAT.isoformat(), "skipped_holiday")]


def test_calendar_table_overrides_weekday_fallback(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:00"))
    write_calendar(harness.settings, {MON: False, TUE: True})
    harness.start()
    harness.run_until(at(MON, "14:35"))
    assert harness.states("prices") == [(MON.isoformat(), "skipped_holiday")]
    assert harness.jobs.names() == ["database_backup"]  # 與交易日無關，每天都做


def test_holiday_error_marks_skipped_without_alert(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:00"))
    write_daily(harness.settings, MON.replace(day=18))
    harness.jobs.script["prices"] = [JobResult(), HolidayError("颱風停市")]  # 先吃掉上週五的補跑
    harness.start()
    harness.run_until(at(MON, "16:05"))
    assert harness.states("prices")[-1] == (MON.isoformat(), "skipped_holiday")
    assert harness.rows("prices")[-1]["error_type"] == "holiday"
    assert ("job_failed", "prices") not in open_alerts(harness)
    assert ("freshness_lag", "daily") not in open_alerts(harness)  # 停市日不算落後


def test_data_conflict_succeeds_with_yellow_mismatch(tmp_path):
    harness = Harness(tmp_path, at(TUE, "07:00"))
    write_daily(harness.settings, MON)
    harness.jobs.script["cross_check"] = [DataConflict("收盤價不一致")]
    harness.start()
    harness.run_until(at(TUE, "08:05"))
    row = harness.rows("cross_check")[-1]
    assert (row["state"], row["error_type"], row["trade_date"]) == ("success", "data_conflict", MON.isoformat())
    assert ("quality_mismatch", "quality") in open_alerts(harness)


def test_cross_check_mismatch_count_comes_from_result_detail(tmp_path):
    harness = Harness(tmp_path, at(TUE, "07:00"))
    write_daily(harness.settings, MON)
    harness.jobs.script["cross_check"] = [JobResult(detail={"mismatch": 3}), JobResult(detail={"mismatch": 0})]
    harness.start()
    harness.run_until(at(TUE, "08:05"))
    assert ("quality_mismatch", "quality") in open_alerts(harness)
    harness.run_until(at(WED, "08:05"), minutes=15)
    assert ("quality_mismatch", "quality") not in open_alerts(harness)


def test_crossing_midnight_plans_new_day_and_next_trading_day_job(tmp_path):
    harness = started(tmp_path, MON, "23:00")
    harness.run_until(at(TUE, "14:35"), minutes=5)
    assert harness.jobs.of("maintenance") == [TUE]
    assert harness.jobs.of("cross_check") == [MON]
    assert harness.jobs.of("prices")[-1] == TUE
    assert harness.states("cross_check") == [(MON.isoformat(), "success")]


def test_cross_check_skips_weekend_and_holiday_when_looking_back(tmp_path):
    harness = Harness(tmp_path, at(MON.replace(day=28), "07:55"))
    write_calendar(harness.settings, {THU: True, FRI: False, MON.replace(day=28): True})
    write_daily(harness.settings, THU)
    harness.start()
    harness.run_until(at(MON.replace(day=28), "08:05"))
    assert harness.jobs.of("cross_check") == [THU]


def test_issued_shares_runs_next_morning_for_the_previous_trading_day(tmp_path):
    harness = Harness(tmp_path, at(TUE, "07:00"))
    write_daily(harness.settings, MON)
    harness.jobs.script["issued_shares"] = [UpstreamNotReady("尚未公布")]
    harness.start()
    harness.run_until(at(TUE, "08:15"))
    assert harness.jobs.of("issued_shares") == []
    harness.run_until(at(TUE, "08:20"))
    assert harness.states("issued_shares") == [(MON.isoformat(), "retry_wait")]
    harness.run_until(at(TUE, "08:50"))
    assert harness.states("issued_shares") == [(MON.isoformat(), "success")]
    names = harness.jobs.names()
    assert "serving_rebuild" not in names[names.index("issued_shares") :]  # 發行股數不影響圖表


def test_weekly_refresh_on_sunday(tmp_path):
    harness = started(tmp_path, SUN, "09:00")
    harness.run_until(at(SUN, "10:05"))
    assert harness.jobs.of("weekly_refresh") == [SUN]


def test_serving_rebuild_has_single_attempt(tmp_path):
    harness = Harness(tmp_path, at(MON, "14:00"))
    harness.jobs.script["serving_rebuild"] = [NetworkError("x")]
    harness.start()
    harness.run_until(at(MON, "17:00"))
    assert harness.states("serving_rebuild") == [(MON.isoformat(), "failed")]
    assert len(harness.jobs.of("serving_rebuild")) == 1


def test_backoff_takes_the_larger_of_interval_and_ladder():
    from kstock.daemon.worker import retry_delay_s

    assert [retry_delay_s(1, throttled, None) for throttled in (0, 1, 2, 3, 4)] == [60, 60, 180, 420, 420]
    assert retry_delay_s(10, 3, None) == 600
    assert retry_delay_s(10, 1, 1500) == 1500


def test_unregistered_job_is_rejected_at_construction(tmp_path):
    import pytest
    from daemon_support import make_settings

    from kstock.daemon.service import Service

    with pytest.raises(ValueError, match="prices"):
        Service(make_settings(tmp_path), {})
