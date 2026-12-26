"""月營收入庫：每日工作（期限、首次看到日、更正、下市公司保留、閘門）與回補（續跑、限流、`first_seen` 不被洗掉）。"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import polars as pl
import pytest

from kstock.adapters.official import OfficialClient
from kstock.backfill_official import Options, accept_quarantine, plan_lines, run_official
from kstock.backfill_state import Checkpoint
from kstock.ingest.job import JobContext
from kstock.ingest.revenue import due_date, monthly_revenue, previous_month
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import TAIPEI, QualityGateFailed, RateLimited, UpstreamNotReady
from kstock.storage.market import MarketStore

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "http" / "mops" / "t21sc03"
OCT, NOV, DEC = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)
_FIELDS = (
    "出表日期,資料年月,公司代號,公司名稱,產業別,營業收入-當月營收,營業收入-上月營收,營業收入-去年當月營收,"
    "營業收入-上月比較增減(%),營業收入-去年同月增減(%),累計營業收入-當月累計營收,累計營業收入-去年累計營收,"
    "累計營業收入-前期比較增減(%),備註"
)


def csv_report(month: date, companies: dict[str, int]) -> bytes:
    period = f"{month.year - 1911}/{month.month}"
    lines = [
        f'"115/12/26","{period}","{code}","公司","半導體業","{amount}","100","80","0","0","0","0","0","-"'
        for code, amount in companies.items()
    ]
    return ("\ufeff" + "\n".join([_FIELDS, *lines]) + "\n").encode()


class Mops:
    """`reports[(市場, 月)]` 是公司 → 當月營收（千元）；沒有設定的月份回只有欄名的檔案。"""

    def __init__(self) -> None:
        self.reports: dict[tuple[str, date], dict[str, int] | bytes] = {}
        self.calls: list[tuple[str, date]] = []
        self.hook = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        market = "TSE" if "/sii/" in str(request.url.copy_with(query=None)) + request.url.params.get("filePath", "") else "OTC"
        name = request.url.params.get("fileName") or request.url.path
        year, month = map(int, re.search(r"t21sc03_(\d+)_(\d+)", name).groups())
        key = (market, date(year + 1911, month, 1))
        self.calls.append(key)
        if self.hook and (response := self.hook(key)) is not None:
            return response
        found = self.reports.get(key, {})
        return httpx.Response(200, content=found if isinstance(found, bytes) else csv_report(key[1], found))


class Env:
    def __init__(self, settings, now: datetime) -> None:
        self.settings, self.now, self.mops = settings, now, Mops()
        self.store = MarketStore(settings_=settings)
        self.http = httpx.Client(transport=httpx.MockTransport(self.mops.handler), timeout=5)
        self.output: list[str] = []
        self.runs = 0

    def job(self, day: date):
        """在 `day` 20:30 執行每日工作。"""
        self.now = datetime(day.year, day.month, day.day, 20, 30, tzinfo=TAIPEI)
        self.runs += 1
        return monthly_revenue(JobContext(
            trade_date=day, run_id=f"run-{self.runs}", settings=self.settings, store=self.store,
            official=OfficialClient(self.http, min_interval_s=0), clock=lambda: self.now,
        ))

    def sleep(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)

    def backfill(self, **options) -> int:
        options = {"start": OCT, "tables": ("monthly_revenue",)} | options
        return run_official(
            Options(**options), settings=self.settings, client=self.http, clock=lambda: self.now, sleep=self.sleep,
            monotonic=lambda: self.now.timestamp(), out=self.output.append, floors={},
        )

    def rows(self) -> dict[tuple[str, date], dict]:
        return {(r["symbol"], r["date"]): r for r in self.store.read_normalized("monthly_revenue").to_dicts()}

    def statuses(self) -> dict:
        return {key: row.status for key, row in Checkpoint(self.settings).all().items()}


@pytest.fixture
def env(test_settings) -> Env:
    env = Env(test_settings, datetime(2026, 12, 26, 9, 0, tzinfo=TAIPEI))
    for month in (OCT, NOV):
        env.mops.reports["TSE", month] = {"2330": 1000, "2317": 2000}
        env.mops.reports["OTC", month] = {"8069": 30, "5864": -5}
    return env


def calendar(env: Env, closed: list[date]) -> None:
    env.store.write_normalized("calendar", pl.DataFrame(
        [{"date": d, "is_trading_day": False, "market": "TSE", "note": "休市", "source": "twse"} for d in closed],
        schema=TABLE_DTYPES["calendar"],
    ))


# ---------------------------------------------------------------- 每日工作


def test_revenue_due_date_rolls_over_closed_days(env):
    assert due_date(env.store, NOV) == date(2026, 12, 10)
    assert due_date(env.store, date(2026, 9, 1)) == date(2026, 10, 12)  # 10-10 是週六
    calendar(env, [date(2026, 12, 10), date(2026, 12, 11)])
    assert due_date(env.store, NOV) == date(2026, 12, 14)
    assert due_date(env.store, DEC) == date(2027, 1, 11)  # 跨年；1-10 是週日
    assert previous_month(date(2027, 1, 4)) == DEC


def test_revenue_job_writes_both_markets_and_is_idempotent(env):
    result = env.job(date(2026, 12, 8))
    assert result.rows == 4 and result.changed_symbols == {"2330", "2317", "8069", "5864"}
    assert env.mops.calls == [("TSE", NOV), ("OTC", NOV)]
    rows = env.rows()
    assert rows["2330", NOV]["revenue_twd"] == 1_000_000 and rows["5864", NOV]["revenue_twd"] == -5_000
    assert rows["8069", NOV]["market"] == "OTC" and rows["2330", NOV]["first_seen"] == date(2026, 12, 8)
    assert env.job(date(2026, 12, 9)).changed_symbols == frozenset()
    assert env.rows() == rows  # 首次看到日也不變
    assert env.store.verify() == []


def test_revenue_job_before_due_accepts_few_companies(env):
    env.backfill(end=date(2026, 11, 15))
    env.mops.reports["TSE", NOV] = {"2330": 1000}
    env.mops.reports["OTC", NOV] = {}
    assert env.job(date(2026, 12, 2)).detail["rows"] == {"TSE": 1, "OTC": 0}
    assert env.job(date(2026, 12, 10)).rows == 1  # 期限日當天也不告警


def test_revenue_job_after_due_keeps_rows_then_reports_shortage(env):
    env.backfill(end=date(2026, 11, 15))
    assert ("2330", OCT) in env.rows()
    env.mops.reports["TSE", NOV] = {"2330": 1000}
    with pytest.raises(UpstreamNotReady, match="上市 1 家，前一個月 2 家"):
        env.job(date(2026, 12, 11))
    assert {("2330", NOV), ("8069", NOV)} <= set(env.rows())  # 已抓到的照樣入庫，上櫃也有做
    env.mops.reports["TSE", NOV] = {"2330": 1000, "2317": 2000}
    assert env.job(date(2026, 12, 11)).rows == 4


def test_revenue_late_filer_records_the_day_it_appeared(env):
    env.mops.reports["TSE", NOV] = {"2330": 1000}
    for day in (10, 11, 14):
        env.job(date(2026, 12, day))
    env.mops.reports["TSE", NOV] = {"2330": 1000, "2317": 2000}
    env.job(date(2026, 12, 15))
    assert env.rows()["2317", NOV]["first_seen"] == date(2026, 12, 15)
    assert env.rows()["2330", NOV]["first_seen"] == date(2026, 12, 10)


def test_revenue_after_downtime_first_seen_is_unknown(env):
    """12-10 之後停機到 12-16：不知道是哪天出現的，不能把補抓那天當成公告日。"""
    env.mops.reports["TSE", NOV] = {"2330": 1000}
    env.job(date(2026, 12, 10))
    env.mops.reports["TSE", NOV] = {"2330": 1000, "2317": 2000}
    env.job(date(2026, 12, 16))
    assert env.rows()["2317", NOV]["first_seen"] is None
    env.mops.reports["TSE", NOV] = {"2330": 1000, "2317": 2000, "1101": 7}
    env.job(date(2026, 12, 17))
    assert env.rows()["1101", NOV]["first_seen"] == date(2026, 12, 17)


def test_revenue_correction_overwrites_and_audits_the_old_value(env, caplog):
    env.job(date(2026, 12, 8))
    env.mops.reports["TSE", NOV] = {"2330": 1234, "2317": 2000}
    with caplog.at_level("INFO"):
        assert env.job(date(2026, 12, 9)).changed_symbols == {"2330"}
    assert env.rows()["2330", NOV]["revenue_twd"] == 1_234_000
    assert env.rows()["2330", NOV]["first_seen"] == date(2026, 12, 8)
    [record] = [r for r in caplog.records if "官方更正" in r.getMessage()]
    assert record.name.startswith("kstock.audit")
    assert "1000000" in str(record.__dict__) and "1234000" in str(record.__dict__)


def test_revenue_company_dropped_from_report_is_kept(env):
    env.job(date(2026, 12, 8))
    env.mops.reports["TSE", NOV] = {"2330": 1000}
    env.job(date(2026, 12, 9))
    assert ("2317", NOV) in env.rows()


def test_revenue_mostly_blank_report_is_quarantined(env):
    env.mops.reports["TSE", NOV] = csv_report(NOV, {"2330": 1000}).replace(b'"1000"', '"不適用"'.encode())
    with pytest.raises(QualityGateFailed):
        env.job(date(2026, 12, 8))
    assert env.rows() == {} and len(env.store.list_quarantine()) == 1


def test_revenue_blocked_page_raises_and_writes_nothing(env):
    env.mops.reports["TSE", NOV] = b"<html>blocked</html>"
    with pytest.raises(RateLimited):
        env.job(date(2026, 12, 8))
    assert env.rows() == {}


# ---------------------------------------------------------------- 回補


def test_revenue_backfill_one_unit_per_month_and_resumes(env):
    assert env.backfill(max_requests=1) == 3
    assert env.backfill() == 0
    assert sorted(env.mops.calls) == [("OTC", OCT), ("OTC", NOV), ("TSE", OCT), ("TSE", NOV)]  # 12 月還沒結束，不抓
    statuses = env.statuses()
    assert statuses["monthly_revenue", "TSE", "2026-10"] == "done"
    assert statuses["monthly_revenue", "OTC", "2026-11"] == "partial"  # 12 月走完以前還可能更正
    assert {r["first_seen"] for r in env.rows().values()} == {None}
    before = env.rows()
    assert env.backfill() == 0
    assert env.mops.calls[4:] == [("TSE", NOV), ("OTC", NOV)] and env.rows() == before


def test_revenue_backfill_spans_html_and_csv_and_keeps_six_seconds(env):
    times = []
    env.mops.hook = lambda key: times.append(env.now)
    jan = date(2013, 1, 1)
    env.mops.reports["TSE", date(2012, 12, 1)] = (FIXTURES / "sii_101_12.html").read_bytes()
    env.mops.reports["OTC", date(2012, 12, 1)] = (FIXTURES / "otc_101_12.html").read_bytes()
    env.mops.reports["TSE", jan] = (FIXTURES / "sii_102_1.csv").read_bytes()
    env.mops.reports["OTC", jan] = csv_report(jan, dict.fromkeys(map(str, range(4101, 4112)), 5))
    env.backfill(start=date(2012, 12, 1), end=date(2013, 1, 31))
    assert {("2330", date(2012, 12, 1)), ("8069", date(2012, 12, 1))} <= set(env.rows())
    assert len(times) == 4 and all((b - a).total_seconds() >= 6 for a, b in zip(times, times[1:]))  # 兩市場同一台主機


def test_revenue_backfill_does_not_erase_first_seen(env):
    env.job(date(2026, 12, 8))
    env.now = datetime(2026, 12, 26, 9, 0, tzinfo=TAIPEI)
    env.mops.reports["TSE", NOV] = {"2330": 1111, "2317": 2000, "1101": 7}
    assert env.backfill() == 0
    rows = env.rows()
    assert (rows["2330", NOV]["revenue_twd"], rows["2330", NOV]["first_seen"]) == (1_111_000, date(2026, 12, 8))
    assert rows["1101", NOV]["first_seen"] is None


def test_revenue_backfill_backs_off_on_blocked_page(env):
    hits = []

    def blocked_once(key):
        hits.append(env.now)
        return httpx.Response(200, content=b"<html>blocked</html>") if len(hits) == 1 else None

    env.mops.hook = blocked_once
    assert env.backfill(end=OCT.replace(day=31)) == 0
    assert (hits[1] - hits[0]).total_seconds() >= 60
    assert ("2330", OCT) in env.rows()


def test_revenue_backfill_missing_or_shrunken_month_is_not_done(env):
    env.mops.reports["TSE", OCT] = {}
    env.mops.reports["OTC", date(2026, 9, 1)] = {str(4100 + i): 1 for i in range(10)}
    env.mops.reports["TSE", date(2026, 9, 1)] = {"2330": 1}
    assert env.backfill(start=date(2026, 9, 1), end=date(2026, 12, 25)) == 3
    statuses = env.statuses()
    assert statuses["monthly_revenue", "TSE", "2026-10"] == "failed"
    assert statuses["monthly_revenue", "OTC", "2026-10"] == "quarantined"  # 10 家變 2 家
    assert accept_quarantine(["monthly_revenue:OTC:2026-10"], settings=env.settings, out=env.output.append,
                             clock=lambda: env.now) == 0
    assert ("8069", OCT) in env.rows()


def test_revenue_dry_run_counts_requests_without_connecting(env):
    text = "\n".join(plan_lines(Options(start=date(2008, 1, 1), tables=("monthly_revenue",)), env.settings, env.now))
    assert "合計請求：454" in text and "公開資訊觀測站請求：454" in text
    assert env.mops.calls == []
