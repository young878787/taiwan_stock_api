"""D11 燈號判定：表格驅動，每一列規則都有案例；freshness 截止讀 contracts/jobs.json。"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, time

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from kstock.config.settings import PROJECT_ROOT
from kstock.obs import TAIPEI
from kstock.obs.health import (
    HEALTH_RULES,
    HealthSnapshot,
    JobStatus,
    TableFreshness,
    evaluate,
    load_freshness_rules,
)

CONTRACTS = PROJECT_ROOT / "contracts"
RULES = load_freshness_rules(CONTRACTS)
DAY = date(2026, 12, 22)


def at(clock: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(clock), tzinfo=TAIPEI)


def tables(daily=0, institutional=0, margin=0) -> tuple[TableFreshness, ...]:
    lags = {"daily": daily, "institutional": institutional, "margin": margin}
    return tuple(TableFreshness(name, None if lag is None else DAY, lag) for name, lag in lags.items())


BASE = HealthSnapshot(
    now=at("12:00"),
    is_trading_day=True,
    expected_trading_day=DAY,
    heartbeat_age_s=10.0,
    tables=tables(daily=1, institutional=1, margin=1),
    disk_free_gb=100.0,
)


def job(state: str | None, name: str = "prices") -> tuple[JobStatus, ...]:
    return (JobStatus(job=name, last_state=state, last_run_id="r-1", last_failure_at=at("16:00")),)


def test_freshness_rules_come_from_jobs_contract():
    assert RULES == {"daily": time(16, 0), "institutional": time(19, 0), "margin": time(23, 30)}


CASES = [
    # (案例, 覆寫欄位, 總燈號, 理由規則)
    ("baseline_before_deadlines", {}, "green", []),
    ("heartbeat_300", {"heartbeat_age_s": 300.0}, "green", []),
    ("heartbeat_301", {"heartbeat_age_s": 300.5}, "red", ["heartbeat_stale"]),
    ("heartbeat_never", {"heartbeat_age_s": None}, "red", ["heartbeat_stale"]),
    ("daily_1559", {"now": at("15:59"), "tables": tables(1, 1, 1)}, "green", []),
    ("daily_1600", {"now": at("16:00"), "tables": tables(1, 1, 1)}, "red", ["freshness_lag"]),
    ("daily_1601", {"now": at("16:01"), "tables": tables(1, 1, 1)}, "red", ["freshness_lag"]),
    ("daily_1601_fresh", {"now": at("16:01"), "tables": tables(0, 1, 1)}, "green", []),
    ("institutional_1859", {"now": at("18:59"), "tables": tables(0, 1, 1)}, "green", []),
    ("institutional_1901", {"now": at("19:01"), "tables": tables(0, 1, 1)}, "red", ["freshness_lag"]),
    ("margin_2329", {"now": at("23:29"), "tables": tables(0, 0, 1)}, "green", []),
    ("margin_2331", {"now": at("23:31"), "tables": tables(0, 0, 1)}, "red", ["freshness_lag"]),
    ("yesterday_missing_before_deadline", {"tables": tables(2, 1, 1)}, "red", ["freshness_lag"]),
    ("weekend_fresh", {"is_trading_day": False, "tables": tables(0, 0, 0)}, "green", []),
    ("weekend_stale", {"is_trading_day": False, "tables": tables(1, 0, 0)}, "red", ["freshness_lag"]),
    ("table_never_loaded", {"tables": tables(None, 0, 0)}, "red", ["freshness_lag"]),
    ("table_not_reported", {"tables": tables()[:2]}, "red", ["freshness_lag"]),
    ("quarantine_open", {"quarantine_open": 1}, "red", ["quarantine_open"]),
    ("job_failed", {"jobs": job("failed")}, "red", ["job_failed"]),
    ("job_retry_wait", {"jobs": job("retry_wait")}, "green", []),
    ("job_skipped_holiday", {"jobs": job("skipped_holiday")}, "green", []),
    ("job_never_run", {"jobs": job(None)}, "green", []),
    ("mismatch", {"quality_mismatch": 1}, "yellow", ["quality_mismatch"]),
    ("disk_10", {"disk_free_gb": 10.0}, "green", []),
    ("disk_9", {"disk_free_gb": 9.9}, "yellow", ["disk_low"]),
    ("disk_2", {"disk_free_gb": 2.0}, "yellow", ["disk_low"]),
    ("disk_1", {"disk_free_gb": 1.9}, "red", ["disk_low"]),
    ("disk_unknown", {"disk_free_gb": None}, "green", []),
    ("rate_limited_2", {"rate_limited_1h": {"prices": 2}}, "green", []),
    ("rate_limited_3", {"rate_limited_1h": {"prices": 3}}, "yellow", ["rate_limited"]),
    ("rate_limited_split_jobs", {"rate_limited_1h": {"prices": 2, "margin": 2}}, "green", []),
    ("yellow_plus_red", {"quality_mismatch": 2, "quarantine_open": 1}, "red", ["quarantine_open", "quality_mismatch"]),
]


@pytest.mark.parametrize(("case", "overrides", "overall", "rules"), CASES, ids=[c[0] for c in CASES])
def test_evaluate(case, overrides, overall, rules):
    report = evaluate(replace(BASE, **overrides), RULES)
    assert report.overall == overall
    assert [r.rule for r in report.reasons] == rules
    assert all(r.rule in HEALTH_RULES and r.detail and r.key for r in report.reasons)


def test_table_lights():
    report = evaluate(replace(BASE, now=at("19:01"), tables=tables(0, 1, 1)), RULES)
    assert {t.table: t.light for t in report.tables} == {"daily": "green", "institutional": "red", "margin": "green"}


def test_table_without_freshness_rule_stays_green():
    extra = tables() + (TableFreshness("adj_event", None, None),)
    assert evaluate(replace(BASE, tables=extra), RULES).overall == "green"


def test_naive_now_rejected():
    with pytest.raises(ValueError):
        evaluate(replace(BASE, now=datetime(2026, 12, 22, 12, 0)), RULES)


def test_status_payload_matches_contract():
    docs = {
        n: json.loads((CONTRACTS / "api" / n).read_text(encoding="utf-8"))
        for n in ("system_status.schema.json", "common.schema.json")
    }
    registry = Registry().with_resources([(d["$id"], Resource.from_contents(d)) for d in docs.values()])
    validator = Draft202012Validator(
        docs["system_status.schema.json"], registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    snapshot = replace(
        BASE,
        now=at("19:01"),
        jobs=job("failed"),
        data_version="2026-12-22+3f2a9c1d",
        open_alerts=2,
        tables=tables(0, None, 1),
    )
    payload = evaluate(snapshot, RULES).to_status()
    validator.validate(payload)
    assert payload["generated_at"] == "2026-12-22T19:01:00.000+08:00"
    assert payload["overall"] == "red"
    assert payload["jobs"][0]["last_failure_at"] == "2026-12-22T16:00:00.000+08:00"
    assert payload["jobs"][0]["last_success_at"] is None
    assert payload["open_alerts"] == 2
    assert payload["tables"][1] == {"table": "institutional", "last_date": None, "lag_trading_days": None, "light": "red"}
