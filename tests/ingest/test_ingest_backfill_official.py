"""`kstock.backfill --official` 引擎：以 A0 樣本當範本的假交易所、假時鐘，全程不連網不等待。"""

from __future__ import annotations

import json
import shutil
import signal
import subprocess
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import polars as pl
import pytest
from ingest_support import FIXTURES, LOW_FLOORS, at, load, no_data_payload

from conftest import make_daily_bars
from kstock import backfill, backfill_official
from kstock.backfill_official import Options, accept_quarantine, run_official
from kstock.backfill_state import Checkpoint
from kstock.config.settings import Settings
from kstock.db.backup import pg_program
from kstock.ingest.job import IngestState
from kstock.ingest.lock import collector_lock, is_locked
from kstock.storage.market import MarketStore

FRI, MON, TUE = date(2026, 12, 18), date(2026, 12, 21), date(2026, 12, 22)
TRADING = {date(2026, 12, d) for d in (1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15, 16, 17, 18, 21)}

# URL 路徑結尾 → 範本樣本
_TEMPLATES = {
    "MI_INDEX": "twse/mi_index/20261221.json",
    "dailyQuotes": "tpex/daily_quotes/20261221.json",
    "T86": "twse/t86/20261221.json",
    "TWT38U": "twse/twt38u/20080102.json",
    "TWT44U": "twse/twt44u/20080102.json",
    "TWT43U": "twse/twt43u/20080102.json",
    "dailyTrade": "tpex/insti_daily/20261221.json",
    "MI_MARGN": "twse/mi_margn/20261221.json",
    "MI_QFIIS": "twse/mi_qfiis/20261221.json",
    "balance": "tpex/margin_balance/20261221.json",
}
_EVENTS = {
    "TWT49U": "twse/twt49u", "exDailyQ": "tpex/ex_daily_q", "TWTAUU": "twse/twtauu", "revivt": "tpex/revivt",
    "TWTB8U": "twse/twtb8u", "pvChgRslt": "tpex/pv_chg_rslt", "TWTCAU": "twse/twtcau",
    "etfSplitRslt": "tpex/etf_split_rslt", "etfRvsRslt": "tpex/etf_rvs_rslt",
}


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now
        self.slept = 0.0
        self.on_sleep: Callable[[], None] = lambda: None

    def __call__(self) -> datetime:
        return self.now

    def monotonic(self) -> float:
        return self.now.timestamp()

    def sleep(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        self.slept += seconds
        self.on_sleep()


def _events_payload(folder: str, params: httpx.QueryParams) -> dict:
    return load(f"{folder}/{params['startDate'].replace('/', '')[:4]}.json")


class Exchange:
    """`trading` 以外的日期回官方的「查無資料」。`override[端點]` 收 (payload, 請求日) 可換回應。"""

    def __init__(self, clock: Clock, trading: set[date] = TRADING) -> None:
        self.clock = clock
        self.trading = set(trading)
        self.calls: list[tuple[str, str, datetime, str]] = []  # (端點, 日期參數, 請求時間, 主機)
        self.override: dict[str, Callable] = {}

    def count(self, endpoint: str | None = None) -> int:
        return sum(1 for c in self.calls if endpoint is None or c[0] == endpoint)

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        endpoint = url.path.rsplit("/", 1)[1]
        raw = (url.params.get("date") or url.params.get("startDate", "")).replace("/", "")
        self.calls.append((endpoint, raw, self.clock(), url.host))
        day = date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
        payload = self._payload(endpoint, url.params, day)
        if endpoint in self.override:
            payload = self.override[endpoint](payload, day)
        if isinstance(payload, httpx.Response):
            return payload
        return httpx.Response(200, content=json.dumps(payload).encode())

    def _month(self, day: date) -> list[date]:
        return sorted(d for d in self.trading if (d.year, d.month) == (day.year, day.month))

    def _payload(self, endpoint: str, params: httpx.QueryParams, day: date):
        if endpoint in _EVENTS:
            return _events_payload(_EVENTS[endpoint], params)
        roc = [f"{d.year - 1911}/{d.month:02d}/{d.day:02d}" for d in self._month(day)]
        if endpoint == "MI_5MINS_HIST":
            fields = ["日期", "開盤指數", "最高指數", "最低指數", "收盤指數"]
            return {"stat": "OK", "fields": fields, "data": [[d, "100", "110", "90", "105"] for d in roc]}
        if endpoint == "MFI94U":
            fields = ["日　期", "發行量加權股價報酬指數"]
            return {"stat": "OK", "fields": fields, "data": [[d, "200"] for d in roc]}
        if endpoint == "inx":
            data = [[f"{d:%Y/%m/%d}", "100", "110", "90", "105", "0"] for d in self._month(day)]
            return {"stat": "ok", "tables": [{"fields": ["日期", "開市", "最高", "最低", "收市", "漲/跌"], "data": data}]}
        payload = load(_TEMPLATES[endpoint])
        if day not in self.trading:
            if url_is_tpex := endpoint in ("dailyQuotes", "dailyTrade", "balance"):
                payload["tables"] = [{**t, "data": []} for t in payload["tables"] if t.get("fields")]
                payload["date"] = f"{day:%Y%m%d}"
            return payload if url_is_tpex else no_data_payload()
        payload["date"] = f"{day:%Y%m%d}"
        return payload


class Rig:
    def __init__(self, settings: Settings, now: datetime, trading: set[date] = TRADING) -> None:
        self.settings = settings
        self.store = MarketStore(settings_=settings)
        self.clock = Clock(now)
        self.exchange = Exchange(self.clock, trading)
        self.output: list[str] = []
        self.floors: dict = dict(LOW_FLOORS)

    def run(self, **options) -> int:
        options.setdefault("start", FRI)
        options.setdefault("end", MON)
        options.setdefault("tables", ("daily", "institutional", "margin"))
        client = httpx.Client(transport=httpx.MockTransport(self.exchange.handler), timeout=5)
        return run_official(
            Options(**options), settings=self.settings, client=client, clock=self.clock, sleep=self.clock.sleep,
            monotonic=self.clock.monotonic, out=self.output.append, floors=self.floors,
        )

    def statuses(self) -> dict[tuple[str, str, str], str]:
        return {key: row.status for key, row in Checkpoint(self.settings).all().items()}

    def rows(self, table: str, day: date) -> pl.DataFrame:
        return self.store.read_normalized(table).filter(pl.col("date") == day)


@pytest.fixture
def rig(test_settings) -> Rig:
    return Rig(test_settings, at(TUE, "09:00"))


def _seed_finmind(rig: Rig, days: list[date]) -> None:
    bars = make_daily_bars("2330", [d.isoformat() for d in days], [500.0] * len(days))
    rig.store.write_normalized("daily", bars.with_columns(pl.lit("finmind").alias("source")))


# ---------------------------------------------------------------- 基本流程


def test_backfills_both_markets_and_records_each_unit(rig):
    _seed_finmind(rig, [FRI, MON])
    assert rig.run() == 0
    daily = rig.rows("daily", MON)
    assert set(daily["source"]) == {"twse", "tpex"} and set(daily["market"]) == {"TSE", "OTC"}
    assert daily.filter(pl.col("symbol") == "2330")["close"][0] != 500.0
    assert rig.rows("institutional", FRI).height and rig.rows("margin", MON).height
    statuses = rig.statuses()
    assert statuses[("daily", "TSE", "2026-12-21")] == "done"
    assert len(statuses) == 2 * 3 * 2 and set(statuses.values()) == {"done"}
    assert rig.exchange.count() == 12  # 週末不請求


def test_hosts_interleave_and_each_keeps_six_seconds(rig):
    assert rig.run() == 0
    hosts = [host for *_, host in rig.exchange.calls]
    assert hosts[:4] == ["www.twse.com.tw", "www.tpex.org.tw"] * 2
    for host in set(hosts):
        times = [t for _, _, t, h in rig.exchange.calls if h == host]
        assert all((b - a).total_seconds() >= 6 for a, b in zip(times, times[1:]))
    # 兩個主機並行：12 次請求約 5 個間隔，不是 11 個
    assert rig.clock.slept <= 36


def test_resume_only_fetches_unfinished_units(rig):
    assert rig.run(max_requests=5) == 3
    assert rig.exchange.count() == 5
    assert len(rig.statuses()) == 5 and set(rig.statuses().values()) == {"done"}
    assert rig.rows("daily", FRI).height  # 中斷前完成的單位已寫入正本
    first = [(e, d) for e, d, _, _ in rig.exchange.calls]
    assert rig.run() == 0
    second = [(e, d) for e, d, _, _ in rig.exchange.calls][5:]
    assert len(second) == 7 and not set(first) & set(second)
    assert rig.run() == 0 and rig.exchange.count() == 12


def test_refetch_forces_done_units_again(rig):
    assert rig.run(tables=("daily",)) == 0
    assert rig.run(tables=("daily",), refetch=True) == 0
    assert rig.exchange.count() == 8


def test_writes_are_batched_per_month(rig, monkeypatch):
    written: list[tuple[str, int]] = []
    original = backfill_official.write_audited

    def spy(store, table, frame):
        written.append((table, frame["date"].n_unique()))
        return original(store, table, frame)

    monkeypatch.setattr(backfill_official, "write_audited", spy)
    assert rig.run(start=date(2026, 12, 14), tables=("daily",)) == 0
    assert written == [("daily", 6), ("daily", 6)]  # 上市一批、上櫃一批


def test_units_not_marked_done_when_write_fails(rig, monkeypatch):
    def boom(*args):
        raise OSError("disk full")

    monkeypatch.setattr(backfill_official, "write_audited", boom)
    with pytest.raises(OSError):
        rig.run(tables=("daily",))
    assert "done" not in rig.statuses().values()
    assert not is_locked(rig.settings)


# ---------------------------------------------------------------- 範圍、暫值、休市


def test_never_writes_today_or_provisional_date(rig):
    IngestState().with_provisional(MON).save(rig.settings)
    before = IngestState.path(rig.settings).read_bytes()
    assert rig.run(end=date(2026, 12, 31), tables=("daily",)) == 0
    assert {d for _, d, _, _ in rig.exchange.calls} == {"20261218"}
    assert IngestState.path(rig.settings).read_bytes() == before


def test_end_is_clipped_to_yesterday(rig):
    rig.clock.now = at(MON, "09:00")
    assert rig.run(end=date(2026, 12, 31), tables=("daily",)) == 0
    assert rig.rows("daily", MON).height == 0 and rig.rows("daily", FRI).height > 0


def test_unknown_weekday_without_data_is_holiday_and_other_tables_skip(rig):
    rig.exchange.trading.discard(MON)
    assert rig.run() == 0
    statuses = rig.statuses()
    assert {statuses[(t, m, "2026-12-21")] for t in ("daily", "institutional", "margin") for m in ("TSE", "OTC")} == {
        "holiday"
    }
    assert rig.exchange.count() == 6 + 2  # 休市日只用兩次行情請求
    assert rig.run() == 0 and rig.exchange.count() == 8


def test_known_trading_day_without_data_fails_instead_of_holiday(rig):
    _seed_finmind(rig, [MON])
    rig.exchange.trading.discard(MON)
    assert rig.run(tables=("daily",)) == 3
    assert rig.statuses()[("daily", "TSE", "2026-12-21")] == "failed"


def test_holiday_is_revoked_when_other_market_has_data(rig):
    empty = {"stat": "很抱歉，沒有符合條件的資料!"}
    rig.exchange.override["MI_INDEX"] = lambda payload, day: empty if day == MON else payload
    assert rig.run(tables=("daily",)) == 3
    assert rig.statuses()[("daily", "TSE", "2026-12-21")] == "failed"


def test_weekend_trading_day_from_existing_data_is_fetched(rig):
    saturday = date(2026, 12, 19)
    _seed_finmind(rig, [saturday])
    rig.exchange.trading.add(saturday)
    assert rig.run(tables=("daily",)) == 0
    assert rig.statuses()[("daily", "TSE", "2026-12-19")] == "done"


def test_institutional_eras(rig):
    rig.exchange.trading = {date(2012, 4, 30), date(2014, 11, 28)}
    assert rig.run(start=date(2012, 4, 30), end=date(2012, 4, 30), tables=("institutional",)) == 0
    assert [c[0] for c in rig.exchange.calls] == ["TWT38U", "TWT44U", "TWT43U"]
    assert rig.run(start=date(2014, 11, 28), end=date(2014, 11, 28), tables=("institutional",)) == 0
    assert rig.exchange.count("dailyTrade") == 0  # 上櫃法人 2014-12-01 前官方沒有
    assert ("institutional", "OTC", "2014-11-28") not in rig.statuses()


# ---------------------------------------------------------------- 指數與除權息


def test_index_is_one_unit_per_month(rig):
    assert rig.run(start=date(2026, 12, 1), tables=("index",)) == 0
    assert rig.exchange.count() == 3  # MI_5MINS_HIST、MFI94U、inx
    index = rig.rows("index_daily", MON)
    assert set(index["index_id"]) == {"TAIEX", "TAIEX_TRI", "TPEX"}
    assert rig.statuses()[("index", "TSE", "2026-12")] == "partial"  # 月份未完，下次重抓
    assert rig.run(start=date(2026, 12, 1), tables=("index",)) == 0 and rig.exchange.count() == 6


def test_index_month_missing_one_series_is_not_marked_done(rig):
    """加權指數有資料、報酬指數查無：不能記 done，否則整月報酬指數靜默缺漏。"""
    rig.exchange.override["MFI94U"] = lambda payload, day: {"stat": "很抱歉，沒有符合條件的資料!"}
    assert rig.run(start=date(2026, 12, 1), tables=("index",)) == 3
    assert rig.statuses()[("index", "TSE", "2026-12")] == "quarantined"
    assert rig.statuses()[("index", "OTC", "2026-12")] == "partial"


def test_adj_event_is_one_unit_per_year(rig):
    rig.clock.now = datetime.fromisoformat("2027-01-15T09:00:00+08:00")
    assert rig.run(start=date(2026, 1, 1), end=date(2026, 12, 31), tables=("adj_event",)) == 0
    assert rig.exchange.count() == 9
    assert rig.store.read_normalized("adj_event").height > 0
    assert rig.statuses() == {("adj_event", "ALL", "2026"): "done"}


# ---------------------------------------------------------------- 禁止時段、鎖、停止條件


def test_no_requests_between_14_00_and_19_30_and_lock_released(rig):
    rig.clock.now = at(TUE, "13:59")
    rig.clock.now = rig.clock.now.replace(second=50)
    held: list[bool] = []
    rig.clock.on_sleep = lambda: held.append(is_locked(rig.settings))
    assert rig.run() == 0
    for _, _, when, _ in rig.exchange.calls:
        assert not (at(TUE, "14:00") <= when < at(TUE, "19:30")), when
    assert rig.exchange.calls[-1][2] >= at(TUE, "19:30")
    assert False in held  # 暫停期間有放掉鎖
    assert rig.rows("daily", MON).height > 0


def test_lock_busy_exits_immediately(rig):
    with collector_lock(rig.settings, wait=False):
        assert rig.run() == 4
    assert rig.exchange.count() == 0
    assert any("collector 鎖" in line for line in rig.output)


def test_lock_taken_during_pause_ends_run_with_data_saved(rig):
    rig.clock.now = at(TUE, "13:59").replace(second=50)
    holder = collector_lock(rig.settings, wait=False)
    taken: list[bool] = []

    def take() -> None:
        if not taken and not is_locked(rig.settings):
            holder.__enter__()
            taken.append(True)

    rig.clock.on_sleep = take
    assert rig.run() == 4
    holder.__exit__(None, None, None)
    assert rig.rows("daily", FRI).height > 0
    assert set(rig.statuses().values()) == {"done"}


def test_until_stops_before_that_time(rig):
    rig.clock.now = at(TUE, "09:00")
    assert rig.run(until="09:01", start=date(2026, 12, 1)) == 3
    assert rig.exchange.calls and all(c[2] < at(TUE, "09:01") for c in rig.exchange.calls)


def test_sigterm_finishes_current_unit_then_stops(rig):
    rig.exchange.trading = {date(2012, 4, 30), date(2012, 4, 27)}
    previous = signal.getsignal(signal.SIGTERM)

    def stop_on_first(payload, day):
        if rig.exchange.count("TWT38U") == 1:
            signal.raise_signal(signal.SIGTERM)
        return payload

    rig.exchange.override["TWT38U"] = stop_on_first
    code = rig.run(start=date(2012, 4, 27), end=date(2012, 4, 30), tables=("institutional",), markets=("TSE",))
    assert code == 3 and rig.exchange.count() == 3
    assert rig.statuses() == {("institutional", "TSE", "2012-04-27"): "done"}
    assert signal.getsignal(signal.SIGTERM) is previous


# ---------------------------------------------------------------- 限流與錯誤


def _blocked(*_) -> httpx.Response:
    return httpx.Response(200, content=b"<html>blocked</html>")


def test_rate_limit_backs_off_then_recovers(rig):
    hits: list[datetime] = []

    def twice(payload, day):
        hits.append(rig.clock())
        return _blocked() if len(hits) <= 2 else payload

    rig.exchange.override["MI_INDEX"] = twice
    assert rig.run(tables=("daily",)) == 0
    gaps = [(b - a).total_seconds() for a, b in zip(hits, hits[1:])]
    assert 60 <= gaps[0] < 70 and 180 <= gaps[1] < 190


def test_persistent_rate_limit_ends_cleanly_after_three_backoffs(rig):
    rig.exchange.override["MI_INDEX"] = _blocked
    assert rig.run(tables=("daily",), markets=("TSE",)) == 3
    assert rig.exchange.count() == 4
    assert rig.clock.slept >= 60 + 180 + 420
    assert any("python -m kstock.backfill --official" in line for line in rig.output)


def test_rate_limit_on_later_request_of_a_unit_still_ends(rig):
    def block_second(payload, day):
        assert rig.exchange.count() < 30, "限流計數被前一次成功請求歸零，永遠退避不完"
        return _blocked()

    rig.exchange.trading = {date(2012, 4, 30)}
    rig.exchange.override["TWT44U"] = block_second
    code = rig.run(start=date(2012, 4, 30), end=date(2012, 4, 30), tables=("institutional",), markets=("TSE",))
    assert code == 3 and rig.exchange.count("TWT44U") == 4


def test_schema_change_halts_that_stream_only(rig):
    def renamed(payload, day):
        for table in payload.get("tables") or []:
            if table.get("fields"):
                table["fields"] = ["改版"] + table["fields"][1:]
        return payload

    rig.exchange.override["MI_INDEX"] = renamed
    assert rig.run() == 1
    statuses = rig.statuses()
    assert statuses[("daily", "TSE", "2026-12-18")] == "failed"
    assert ("daily", "TSE", "2026-12-21") not in statuses  # 不再猜測解析
    assert statuses[("daily", "OTC", "2026-12-21")] == "done"
    assert list((rig.settings.log_dir / "payloads").rglob("*.gz"))


def test_network_error_is_retried(rig):
    calls: list[int] = []

    def flaky(payload, day):
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else payload

    rig.exchange.override["dailyQuotes"] = flaky
    assert rig.run(tables=("daily",)) == 0


# ---------------------------------------------------------------- 閘門與人工放行


def test_quarantine_then_manual_accept(rig):
    rig.floors[("daily", "OTC")] = 10_000
    assert rig.run(tables=("daily",), end=FRI) == 3
    assert rig.statuses()[("daily", "OTC", "2026-12-18")] == "quarantined"
    assert rig.rows("daily", FRI)["market"].unique().to_list() == ["TSE"]

    fetched = rig.exchange.count()
    assert accept_quarantine(["2026-12-18"], settings=rig.settings, out=rig.output.append, clock=rig.clock) == 0
    assert rig.exchange.count() == fetched  # 放行不連網
    assert set(rig.rows("daily", FRI)["market"]) == {"TSE", "OTC"}
    assert rig.statuses()[("daily", "OTC", "2026-12-18")] == "done"


def test_accept_needs_a_quarantined_unit(rig):
    assert rig.run(tables=("daily",), end=FRI) == 0
    assert accept_quarantine(["2026-12-18"], settings=rig.settings, out=rig.output.append, clock=rig.clock) == 1


def test_drop_against_previous_official_day_is_quarantined(rig):
    def halve(payload, day):
        if day == MON:
            for table in payload["tables"]:
                table["data"] = table["data"][: len(table["data"]) // 2]
        return payload

    rig.exchange.override["dailyQuotes"] = halve
    assert rig.run(tables=("daily",)) == 3
    assert rig.statuses()[("daily", "OTC", "2026-12-21")] == "quarantined"


def test_three_consecutive_quarantines_halt_the_stream(rig):
    rig.floors[("daily", "OTC")] = 10_000
    assert rig.run(start=date(2026, 12, 1), tables=("daily",), markets=("OTC",)) == 3
    assert rig.exchange.count() == 3


def test_era_floors_follow_sample_sizes():
    from kstock.backfill_units import era_floors

    assert era_floors(date(2008, 1, 2))[("daily", "TSE")] <= 715  # A0 樣本列數
    assert era_floors(date(2014, 12, 1))[("institutional", "OTC")] <= 430
    assert era_floors(date(2026, 12, 21))[("daily", "TSE")] == 900


# ---------------------------------------------------------------- 備份與 dry-run


def test_backup_is_made_once_and_verifiable(rig):
    _seed_finmind(rig, [FRI, MON])
    original = (rig.store.normalized_dir / "daily" / "year=2026" / "data.parquet").read_bytes()
    assert rig.run(tables=("daily",), max_requests=2) == 3
    assert rig.run(tables=("daily",)) == 0
    [backup] = (rig.settings.data_dir / "backups").iterdir()
    assert (backup / "normalized" / "daily" / "year=2026" / "data.parquet").read_bytes() == original
    assert "normalized/daily/year=2026/data.parquet" in (backup / "SHA256SUMS").read_text()


def test_database_backup_restores_the_state_before_the_backfill(rig):
    """docs/guides/backfill.md「還原」的步驟：還原資料庫的 market，再由它重建快取檔。"""
    _seed_finmind(rig, [FRI, MON])
    path = rig.store.normalized_dir / "daily" / "year=2026" / "data.parquet"
    original, before = rig.store.states(), pl.read_parquet(path)
    assert rig.run(tables=("daily",)) == 0
    assert rig.store.states() != original
    [backup] = (rig.settings.data_dir / "backups").iterdir()
    db = rig.settings
    subprocess.run(
        [pg_program("pg_restore"), "--clean", "--if-exists", "--no-owner", "--exit-on-error", f"--host={db.db_host}",
         f"--port={db.db_port}", f"--username={db.db_user}", f"--dbname={db.db_name}", str(backup / "market.dump")],
        check=True, capture_output=True, timeout=60,
    )
    shutil.rmtree(rig.store.normalized_dir)
    rig.store.rebuild()
    assert rig.store.states() == original and rig.store.verify() == []
    assert pl.read_parquet(path).equals(before)


def test_backup_refused_when_disk_is_short(rig, monkeypatch):
    from collections import namedtuple

    _seed_finmind(rig, [FRI])
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr("kstock.backfill_state.shutil.disk_usage", lambda path: usage(10, 10, 0))
    assert rig.run() == 1
    assert rig.exchange.count() == 0
    assert not (rig.settings.data_dir / "backups").exists()


def test_dry_run_counts_without_network_or_files(rig):
    _seed_finmind(rig, [date(2012, 4, 30), date(2012, 5, 2)])
    before = sorted(p for p in Path(rig.settings.data_dir).rglob("*"))
    assert rig.run(start=date(2012, 4, 30), end=date(2012, 5, 2), dry_run=True) == 0
    assert rig.exchange.count() == 0
    assert sorted(p for p in Path(rig.settings.data_dir).rglob("*")) == before
    text = "\n".join(rig.output)
    # 上市：04-30 行情 1＋法人 3＋融資券 1；05-02 行情 1＋法人 1＋融資券 1；05-01 只探行情 1
    assert "上市主機請求：9" in text and "上櫃主機請求：5" in text
    assert "31 小時" in text and "FinMind" in text


def test_fixture_templates_exist():
    assert all((FIXTURES / name).exists() for name in _TEMPLATES.values())


# ---------------------------------------------------------------- CLI


@pytest.fixture
def cli(test_settings, monkeypatch):
    """攔下引擎，記錄 CLI 組出的參數。"""
    seen: dict = {}
    monkeypatch.setattr(backfill, "settings", test_settings)
    monkeypatch.setattr(backfill_official, "run_official", lambda options, **kw: seen.update(run=options) or 3)
    monkeypatch.setattr(backfill_official, "accept_quarantine", lambda specs, **kw: seen.update(accept=specs) or 0)
    return seen


def test_cli_official_defaults_and_exit_code(cli):
    assert backfill.main(["--official"]) == 3
    assert cli["run"] == Options()


def test_cli_official_passes_every_option(cli):
    argv = "--official --start 2010-01-01 --end 2010-02-01 --tables daily,margin --markets OTC"
    argv += " --max-requests 7 --until 07:50 --refetch --dry-run"
    backfill.main(argv.split())
    assert cli["run"] == Options(
        start=date(2010, 1, 1), end=date(2010, 2, 1), tables=("daily", "margin"), markets=("OTC",),
        max_requests=7, until="07:50", refetch=True, dry_run=True,
    )


@pytest.mark.parametrize(
    "extra",
    [
        "--tables hourly", "--markets EMG", "--until 7pm", "--start 2010-13-01", "--symbols 2330", "--sleep 0",
        "--dry-run --accept-quarantine 2015-03-02", "--no-such",
    ],
)
def test_cli_official_rejects_bad_input(cli, extra):
    try:
        code = backfill.main(["--official", *extra.split()])
    except SystemExit as exc:
        code = exc.code
    assert code not in (0, 3) and "run" not in cli


@pytest.mark.parametrize("flag", ["--refetch", "--status", "--max-requests 3", "--markets TSE"])
def test_cli_official_only_flags_need_official(cli, flag):
    assert backfill.main(flag.split()) == 1 and not cli


def test_cli_accept_status_and_finmind_symbols(cli, test_settings, capsys):
    assert backfill.main(["--official", "--accept-quarantine", "2015-03-02", "--accept-quarantine", "margin:OTC:2016-01-04"]) == 0
    assert cli["accept"] == ["2015-03-02", "margin:OTC:2016-01-04"]
    MarketStore(settings_=test_settings).write_normalized(
        "daily", make_daily_bars("8069", ["2010-03-01"], [50.0], market="OTC")
    )
    MarketStore(settings_=test_settings).write_normalized("daily", make_daily_bars("2330", ["2010-03-01"], [60.0]))
    capsys.readouterr()
    assert backfill.main(["--official", "--finmind-symbols"]) == 0
    assert capsys.readouterr().out == "8069\n"
    assert backfill.main(["--official", "--status"]) == 0
    assert "checkpoint" in capsys.readouterr().out
    assert "run" not in cli
