"""收盤入庫：與官方日K 核對、不符隔離、補跑多日、可重跑。"""

from __future__ import annotations

import json
from datetime import date, timedelta

import polars as pl
import pytest
from live_support import DAY, TAIPEI, at

from conftest import make_daily_bars

from kstock.adapters.intraday.mis import Snapshot
from kstock.ingest.job import JobContext
from kstock.live import journal
from kstock.live.bars import DayBook
from kstock.live.settle import intraday_bars

NOW = at("14:35:00").replace(tzinfo=TAIPEI)


def _full_day(symbol: str = "2330", day: date = DAY, *, start: int = 0, stop: int = 271) -> list:
    """每分鐘一個快照，13:30 收在 105；開 100、高 107、低 98。"""
    snaps, high, low = [], 100.0, 100.0
    opened = at("09:00:00", day)
    for minute in range(stop):
        price = 100.0 if minute == 0 else 105.0 if minute >= 265 else 98.0 + (minute * 7) % 10
        price = min(price, 107.0)
        high, low = max(high, price), min(low, price)
        moment = opened + timedelta(minutes=minute)
        if minute >= start:
            snaps.append(Snapshot(symbol, moment, price, moment, 100.0, high, low, 99.0, 1000 * (minute + 1)))
    return snaps


def _record(settings, *series, day: date = DAY) -> None:
    book = DayBook(day)
    log = journal.Journal(journal.journal_path(settings, day))
    for snapshot in sorted((s for one in series for s in one), key=lambda s: s.time):
        log.success(NOW, 60, snapshot.time, book.apply([snapshot]), journal.Batch(1, 1))
    log.close()


def _official(store, day: date = DAY, **rows: tuple[float, float, float, float]) -> None:
    for symbol, (o, h, lo, c) in rows.items():
        frame = make_daily_bars(symbol.removeprefix("s"), [day.isoformat()], [c]).with_columns(
            pl.lit(o).alias("open"), pl.lit(h).alias("high"), pl.lit(lo).alias("low")
        )
        store.write_normalized("daily", frame)


@pytest.fixture
def ctx(test_settings, store):
    return JobContext(DAY, "r-test-intraday", test_settings, store, official=None, clock=lambda: NOW)


def _report(settings, day: date = DAY) -> dict:
    return json.loads((settings.data_dir / "quality" / f"intraday-{day}.json").read_text(encoding="utf-8"))


GOOD = (100.0, 107.0, 98.0, 105.0)


def test_matching_day_is_stored_with_eighteen_bars(ctx, store, test_settings):
    _record(test_settings, _full_day())
    _official(store, s2330=GOOD)
    result = intraday_bars(ctx)
    bars = store.read_normalized("bars_15m")
    assert result.rows == bars.height == 18 and bars["complete"].all() and set(bars["source"]) == {"mis"}
    assert (bars["open"][0], bars["high"].max(), bars["low"].min(), bars["close"][-1]) == GOOD
    assert bars["volume_shares"].sum() == 271_000 and bars["market"].unique().to_list() == ["TSE"]
    report = _report(test_settings)
    assert (report["whole_days"], report["whole_matched"], report["rejected"]) == (1, 1, [])
    assert report["requests"] == 271 and report["delay_s"].keys() == {"median", "p95"}
    assert report["batch_symbols"] == {"median": 1.0, "p95": 1.0} and report["focus_wait_s"] == {"median": None, "p95": None}
    assert report["failure_kinds"] == {}
    assert not journal.journal_path(test_settings, DAY).exists()  # 已壓縮


def test_quotes_after_the_close_never_become_bars(ctx, store, test_settings):
    """只有收盤後補查的檔、與盤中看過一段又補查的檔：都不多出 K 棒，也不影響核對（ADR 0021）。"""
    _record(test_settings, _full_day(start=100, stop=200))  # 2330 只看了 10:40～12:19
    book = journal.restore(test_settings, DAY).book
    closing = [Snapshot(s, at("13:30:00"), 105.0, at("13:30:00"), 100.0, 107.0, 98.0, 99.0, 271_000) for s in ("2330", "2317")]
    log = journal.Journal(journal.journal_path(test_settings, DAY))
    applied = book.close(closing, at("13:30:00"))
    log.success(NOW, 60, at("13:30:00"), applied, journal.Batch(2, 1, after_close=True), closed=["2330", "2317"])
    log.close()
    _official(store, s2330=GOOD, s2317=GOOD)
    intraday_bars(ctx)
    bars = store.read_normalized("bars_15m").sort("date")
    assert set(bars["symbol"]) == {"2330"} and bars.height == 8 and bars["volume_shares"].min() > 0
    assert bars["date"].max() == at("12:15:00")
    report = _report(test_settings)
    assert (report["stored"], report["whole_days"], report["rejected"], report["requests"]) == (1, 0, [], 101)
    assert not journal.journal_path(test_settings, DAY).exists()


def test_a_day_with_only_quotes_after_the_close_settles_to_nothing(ctx, store, test_settings):
    final = Snapshot("2330", at("13:30:00"), 105.0, at("13:30:00"), 100.0, 107.0, 98.0, 99.0, 271_000)
    log = journal.Journal(journal.journal_path(test_settings, DAY))
    applied = DayBook(DAY).close([final], at("13:30:00"))
    log.success(NOW, 60, at("13:30:00"), applied, journal.Batch(1, 1, after_close=True), closed=["2330"])
    log.close()
    _official(store, s2330=GOOD)
    assert intraday_bars(ctx).rows == 0 and store.read_normalized("bars_15m").is_empty()
    assert not journal.journal_path(test_settings, DAY).exists(), "照常壓縮"


def test_mismatch_is_kept_out_of_the_store_and_reported(ctx, store, test_settings, caplog):
    _record(test_settings, _full_day(), _full_day("2317"))
    _official(store, s2330=GOOD, s2317=(100.0, 107.0, 98.0, 104.5))
    with caplog.at_level("WARNING", logger="kstock"):
        intraday_bars(ctx)
    assert store.read_normalized("bars_15m")["symbol"].unique().to_list() == ["2330"]
    [rejected] = _report(test_settings)["rejected"]
    assert rejected == {
        "symbol": "2317", "whole_day": True, "fields": {"close": {"intraday": 105.0, "official": 104.5}},
    }
    assert any("低於 95%" in r.getMessage() for r in caplog.records)


def test_partial_day_is_stored_and_marked(ctx, store, test_settings):
    _record(test_settings, _full_day(start=100, stop=200))  # 10:40～12:19
    _official(store, s2330=GOOD)
    intraday_bars(ctx)
    bars = store.read_normalized("bars_15m").sort("date")
    assert bars["date"].dt.strftime("%H:%M").to_list() == ["10:30", "10:45", "11:00", "11:15", "11:30", "11:45", "12:00", "12:15"]
    assert bars["complete"].to_list() == [False, *[True] * 6, False]
    assert _report(test_settings)["whole_days"] == 0


def test_partial_day_outside_the_official_range_is_rejected(ctx, store, test_settings):
    _record(test_settings, _full_day(start=100, stop=200))
    _official(store, s2330=(100.0, 103.0, 99.0, 101.0))
    assert intraday_bars(ctx).rows == 0
    assert set(_report(test_settings)["rejected"][0]["fields"]) == {"high", "low"}


def test_waits_for_official_prices_then_catches_up_older_days(ctx, store, test_settings):
    older = DAY - timedelta(days=1)
    _record(test_settings, _full_day(day=older), day=older)
    _record(test_settings, _full_day())
    _official(store, s2330=GOOD)
    assert intraday_bars(ctx).detail["days"] == [DAY.isoformat()]
    assert journal.journal_path(test_settings, older).exists()
    _official(store, older, s2330=GOOD)
    assert older.isoformat() in intraday_bars(ctx).detail["days"]
    assert store.read_normalized("bars_15m").height == 36


def test_rerun_is_idempotent_and_no_journal_is_success(ctx, store, test_settings):
    assert intraday_bars(ctx).rows == 0
    _record(test_settings, _full_day())
    _official(store, s2330=GOOD)
    intraday_bars(ctx)
    first = store.read_normalized("bars_15m")
    intraday_bars(ctx)
    assert store.read_normalized("bars_15m").equals(first)


def test_future_journal_is_left_alone(ctx, store, test_settings):
    later = DAY + timedelta(days=1)
    _record(test_settings, _full_day(day=later), day=later)
    _official(store, later, s2330=GOOD)
    assert intraday_bars(ctx).rows == 0 and journal.journal_path(test_settings, later).exists()


def test_symbols_without_official_trades_are_listed(ctx, store, test_settings):
    _record(test_settings, _full_day(), _full_day("2317"))
    _official(store, s2330=GOOD)
    intraday_bars(ctx)
    assert _report(test_settings)["not_in_daily"] == ["2317"]
