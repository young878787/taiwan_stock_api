"""status.build_snapshot、job_runs 契約、jobs.json 解析、交易日曆、maintenance 工作。"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta

import pytest
from conftest import race_behind_row_lock
from daemon_support import CONTRACTS, FRI, MON, SAT, SUN, THU, TUE, WED, Harness, at, make_settings, write_calendar, write_daily
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from kstock.daemon import runstore
from kstock.daemon.calendar_view import CalendarView
from kstock.daemon.jobspec import load_jobs
from kstock.daemon.registry import default_registry
from kstock.daemon.status import build_snapshot
from kstock.ingest.job import JobContext, JobResult
from kstock.obs import HolidayError, UpstreamNotReady, run_context
from kstock.obs.alerts import AlertStore
from kstock.obs.health import evaluate, load_freshness_rules
from kstock.storage.parquet import ParquetStore


def validator(relative: str) -> Draft202012Validator:
    documents = [json.loads(p.read_text(encoding="utf-8")) for p in CONTRACTS.rglob("*.schema.json")]
    registry = Registry().with_resources((d["$id"], Resource.from_contents(d)) for d in documents)
    schema = json.loads((CONTRACTS / relative).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER)


def test_snapshot_without_any_history_is_red_and_creates_nothing(tmp_path):
    settings = make_settings(tmp_path)
    snapshot = build_snapshot(settings, at(MON, "12:00"))
    assert snapshot.heartbeat_age_s is None and snapshot.data_version is None and snapshot.open_alerts == 0
    assert not settings.run_dir.exists()
    report = evaluate(snapshot, load_freshness_rules(CONTRACTS))
    assert report.overall == "red"
    validator("api/system_status.schema.json").validate(report.to_status())
    assert runstore.list_runs(settings) == []
    assert [j.last_state for j in runstore.job_statuses(settings)] == [None] * len(load_jobs(CONTRACTS))


def test_database_down_is_one_red_reason_next_to_what_files_still_tell(tmp_path, pg):
    settings = make_settings(tmp_path)
    write_daily(settings, date(2026, 12, 18))
    pg.cluster.stop()
    try:
        snapshot = build_snapshot(settings, at(MON, "12:00"))
    finally:
        pg.cluster.resume()
    report = evaluate(snapshot, load_freshness_rules(CONTRACTS))
    assert report.overall == "red" and "資料庫連不上" in report.reasons[0].detail
    rules = [r.rule for r in report.reasons]
    assert rules[0] == "database_unavailable" and not {"heartbeat_stale", "job_failed"} & set(rules)
    assert {t.table: t.last_date for t in snapshot.tables}["daily"] == date(2026, 12, 18)
    validator("api/system_status.schema.json").validate(report.to_status())


def test_snapshot_reflects_daemon_state(tmp_path):
    harness = Harness(tmp_path, at(MON, "09:00"))
    write_daily(harness.settings, date(2026, 12, 17), date(2026, 12, 18))
    harness.start()
    harness.run_until(at(MON, "15:00"))
    harness.clock.advance(seconds=12)
    snapshot = build_snapshot(harness.settings, harness.clock())
    assert snapshot.heartbeat_age_s == 12
    assert snapshot.is_trading_day and snapshot.expected_trading_day == MON
    daily = {t.table: t for t in snapshot.tables}["daily"]
    assert (daily.last_date, daily.lag_trading_days) == (date(2026, 12, 18), 1)
    assert snapshot.data_version.startswith("2026-12-18+")
    prices = {j.job: j for j in snapshot.jobs}["prices"]
    assert prices.last_state == "success" and prices.last_success_at == at(MON, "14:30")
    status = evaluate(snapshot, load_freshness_rules(CONTRACTS)).to_status()
    validator("api/system_status.schema.json").validate(status)


def test_observed_holiday_does_not_count_as_lag(tmp_path):
    harness = Harness(tmp_path, at(TUE, "14:00"))
    write_daily(harness.settings, MON)
    harness.jobs.script["prices"] = [JobResult(), HolidayError("停市")]  # 先吃掉週一的補跑
    harness.start()
    harness.run_until(at(TUE, "16:05"))
    snapshot = build_snapshot(harness.settings, harness.clock())
    assert snapshot.expected_trading_day == MON and not snapshot.is_trading_day
    assert {t.table: t.lag_trading_days for t in snapshot.tables}["daily"] == 0


def test_job_runs_output_matches_contract_and_filters(tmp_path):
    harness = Harness(tmp_path, at(MON, "09:00"))
    harness.jobs.script["institutional"] = [KeyError("x")]
    harness.start()
    harness.run_until(at(TUE, "15:00"))
    runs = runstore.list_runs(harness.settings)
    validator("api/job_runs.schema.json").validate({"runs": runs})
    assert runs[0]["job"] in ("serving_rebuild", "intraday_bars", "prices") and runs[0]["trade_date"] == TUE.isoformat()
    failed = runstore.list_runs(harness.settings, state="failed")
    assert [(r["job"], r["error_type"]) for r in failed] == [("institutional", "bug")]
    assert {r["job"] for r in runstore.list_runs(harness.settings, job="margin")} == {"margin"}
    assert {r["trade_date"] for r in runstore.list_runs(harness.settings, since=TUE)} <= {MON.isoformat(), TUE.isoformat()}
    assert all(r["started_at"] >= "2026-12-22" for r in runstore.list_runs(harness.settings, since=TUE))
    assert len(runstore.list_runs(harness.settings, limit=2)) == 2


def test_failed_day_stays_red_until_that_day_is_rerun(tmp_path):
    """週一法人失敗、週二成功：正本缺週一，燈號不得因週二成功而轉綠。"""
    harness = Harness(tmp_path, at(MON, "09:00"))
    harness.jobs.script["institutional"] = [KeyError("x")]
    harness.jobs.script["corporate"] = [KeyError("x")]
    harness.start()
    harness.run_until(at(TUE, "22:00"))

    def states() -> dict:
        return {j.job: j.last_state for j in build_snapshot(harness.settings, harness.clock()).jobs}

    [gap] = [j for j in build_snapshot(harness.settings, harness.clock()).jobs if j.job == "institutional"]
    assert gap.last_state == "failed"
    assert harness.service.runs.get(gap.last_run_id).trade_date == MON
    assert states()["corporate"] == "success"  # 每次重抓整年度：下一次成功就補齊
    harness.service.runs.add_rerun_request("institutional", MON)
    harness.run_until(at(TUE, "22:05"))
    assert states()["institutional"] == "success"


def test_jobs_contract_parsing():
    jobs = load_jobs(CONTRACTS)
    assert list(jobs)[0] == "prices" and jobs["prices"].timeout_min == 15
    assert jobs["serving_rebuild"].upstreams == ("prices", "prices_final", "corporate", "cross_check")
    assert jobs["weekly_refresh"].weekday == 6
    assert jobs["maintenance"].calendar == "every_day" and jobs["maintenance"].max_attempts == 1
    assert jobs["database_backup"].calendar == "every_day"


def test_jobs_contract_rejects_unknown_reference(tmp_path):
    doc = json.loads((CONTRACTS / "jobs.json").read_text(encoding="utf-8"))
    doc["jobs"][0]["on_success"] = ["nope"]
    (tmp_path / "jobs.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="nope"):
        load_jobs(tmp_path)


def test_calendar_view_falls_back_to_weekdays_and_warns_once(tmp_path, caplog):
    settings = make_settings(tmp_path)
    calendar = CalendarView(ParquetStore(settings_=settings))
    with caplog.at_level(logging.WARNING, logger="kstock"):
        assert calendar.is_trading_day(MON) and not calendar.is_trading_day(SAT)
        assert calendar.previous_trading_day(MON) == date(2026, 12, 18)
    assert [r.kstock_fields["event"] for r in caplog.records] == ["calendar_missing"]
    write_calendar(settings, {MON: False, SAT: True})  # 檔案更新後重新讀取
    assert not calendar.is_trading_day(MON) and calendar.is_trading_day(SAT)
    assert calendar.last_trading_day(SUN) == SAT
    assert calendar.count_trading_days(THU, FRI) == 1
    assert calendar.count_trading_days(FRI, THU) == 0
    assert calendar.is_trading_day(WED)


def test_maintenance_applies_retention_and_reports_disk(tmp_path):
    settings = make_settings(tmp_path)
    old = settings.log_dir / "api" / "api-2026-01-01.jsonl"
    old.parent.mkdir(parents=True)
    old.write_text("{}\n", encoding="utf-8")
    ctx = JobContext(
        trade_date=MON,
        run_id="r-test-1",
        settings=settings,
        store=ParquetStore(settings_=settings),
        official=None,
        clock=lambda: at(MON, "03:00"),
    )
    registry = default_registry(settings)
    assert set(registry) == set(load_jobs(CONTRACTS))
    with run_context(job="maintenance"):
        result = registry["maintenance"](ctx)
    assert not old.exists() and result.detail["deleted"] == 1 and result.detail["disk_free_gb"] > 0
    assert all(callable(job) for job in registry.values())


def test_missing_calendar_warns_once_per_process_even_across_snapshots(tmp_path, caplog):
    settings = make_settings(tmp_path)
    with caplog.at_level(logging.WARNING, logger="kstock"):
        for _ in range(3):  # daemon 的健康檢查每次都建新的 CalendarView
            build_snapshot(settings, at(MON, "12:00"))
    assert [r.kstock_fields["event"] for r in caplog.records] == ["calendar_missing"]


@pytest.mark.parametrize("confirmed_at", [(MON, "16:30"), (TUE, "15:00")], ids=["當天", "隔天已有新資料"])
def test_rerun_confirmed_holiday_clears_the_failed_day(tmp_path, confirmed_at):
    """臨時停市（颱風）：休市日清單沒有，工作等到截止失敗；改日曆後重跑得到休市，紅燈要能解除。"""
    harness = Harness(tmp_path, at(MON, "09:00"))
    write_daily(harness.settings, date(2026, 12, 18))

    def closed_on_monday(ctx):
        return UpstreamNotReady("尚未公布") if ctx.trade_date == MON else JobResult()

    harness.jobs.script["prices"] = [closed_on_monday] * 40
    harness.start()
    harness.run_until(at(*confirmed_at))
    assert (MON.isoformat(), "failed") in harness.states("prices")

    harness.jobs.script["prices"] = [HolidayError("停市")]
    runstore.RunStore(harness.settings, clock=harness.clock).add_rerun_request("prices", MON)
    harness.clock.advance(minutes=2)
    harness.run_until(harness.clock() + timedelta(minutes=5), minutes=1)

    assert harness.states("prices")[-1] == (MON.isoformat(), "skipped_holiday")
    status = {j.job: j for j in runstore.job_statuses(harness.settings)}["prices"]
    assert status.last_state != "failed"
    alerts = AlertStore(harness.settings).list(open_only=True)
    assert ("job_failed", "prices") not in [(a["rule"], a["key"]) for a in alerts]


def test_rerun_request_is_claimed_once(tmp_path):
    settings = make_settings(tmp_path)
    store = runstore.RunStore(settings)
    request_id = store.add_rerun_request("prices", MON)
    results = race_behind_row_lock(
        settings,
        "SELECT 1 FROM ops.rerun_request WHERE id = %s FOR UPDATE",
        (request_id,),
        *[lambda: store.claim_request(request_id)] * 4,
    )
    assert sorted(type(result).__name__ for result in results) == ["NoneType"] * 3 + ["str"]
    assert len(store.list_runs()) == 1
