"""輪詢服務：以假時鐘逐步推進，檢查時段、節流、上限、重啟接續與狀態。"""

from __future__ import annotations

import shutil
from datetime import date, timedelta

import polars as pl
import pytest
from live_support import DAY, FakeClock, FakeSource, snap

from conftest import make_daily_bars

from kstock.live import journal
from kstock.live.service import LIMIT_RULE, LiveService
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import NetworkError
from kstock.obs.alerts import AlertStore
from kstock.serving.layout import dumps, symbols_path, write_atomic

CLIENT = "aaaaaaaa-0000-4000-8000-000000000001"


@pytest.fixture
def world(test_settings, store):
    """兩檔自選＋一檔補滿的服務層；回傳建立服務的函式。"""
    rows = [("2330", "TSE"), ("8299", "OTC"), ("2317", "TSE")]
    write_atomic(
        symbols_path(test_settings.serve_dir),
        dumps({"symbols": [{"symbol": s, "market": m, "status": "active"} for s, m in rows]}),
    )
    store.write_normalized("daily", pl.concat([make_daily_bars(s, ["2026-12-22"], [99.0]) for s, _ in rows]))

    def build(clock, reply, *, settings=test_settings, people=(("2330",),)):
        source, events = FakeSource(reply), []
        service = LiveService(
            settings, watched=lambda: people, publish=events.append, source=source, clock=clock,
            alerts=AlertStore(settings, clock=clock),
        )
        return service, source, events

    return build


def _fresh(symbols, now):
    """每次都有新成交。"""
    second = now.hour * 3600 + now.minute * 60 + now.second - 9 * 3600
    if second < 0:
        return []
    return [snap(now.strftime("%H:%M:%S"), 100.0 + second % 7, 1000 * (second + 1), symbol=s, high=106.0) for s in symbols]


def _down(symbols, now):
    raise NetworkError("mis getStockInfo 連線失敗：ReadTimeout")


def _run(service, clock, seconds: float) -> None:
    end = clock.now + timedelta(seconds=seconds)
    while clock.now < end:
        clock.advance(max(service.step(), 0.5))


def test_polls_only_during_the_session(world):
    clock = FakeClock("08:00:00")
    service, source, _ = world(clock, _fresh)
    _run(service, clock, 8 * 3600)
    times = [at for at, _ in source.calls]
    assert times[0].strftime("%H:%M") == "08:59" and times[-1].strftime("%H:%M") == "13:34"
    gaps = [b - a for a, b in zip([t for t, s in source.calls if "2330" in s], [t for t, s in source.calls if "2330" in s][1:])]
    assert min(gaps) >= timedelta(seconds=15)
    assert len(times) < 2000  # 基本間隔 15 秒全天約 1,650 次


@pytest.mark.parametrize("day", [date(2026, 12, 26), date(2026, 12, 25)], ids=["weekend", "calendar holiday"])
def test_no_requests_on_closed_days(world, store, day):
    closed = pl.DataFrame(
        [{"date": date(2026, 12, 25), "is_trading_day": False, "market": "TSE", "note": "行憲紀念日", "source": "twse"}],
        schema=TABLE_DTYPES["calendar"],
    )
    store.write_normalized("calendar", closed)
    clock = FakeClock("08:50:00", day)
    service, source, _ = world(clock, _fresh)
    _run(service, clock, 5 * 3600)
    assert source.calls == [] and service.document(["2330"])["status"]["state"] == "closed"


def test_focus_joins_the_priority_batch_and_expires(world):
    clock = FakeClock("10:00:00")
    service, source, _ = world(clock, _fresh)
    service.step()
    assert source.calls[0][1] == ["2330"]
    service.focus(CLIENT, "8299")
    _run(service, clock, 40)
    assert source.calls[-1][1][0] in ("8299", "2317") and any(s == ["8299", "2330"] for _, s in source.calls)
    _run(service, clock, 120)
    assert [s for _, s in source.calls if "2330" in s][-1] == ["2330"]
    assert any("8299" in s and "2330" not in s for _, s in source.calls)  # 離開後改在補滿組，分K 不中斷


def test_five_people_with_ten_tabs_cost_the_same_requests_as_one(world, test_settings):
    codes = [f"{1000 + i}" for i in range(150)]
    listing = {"symbols": [{"symbol": s, "market": "TSE", "status": "active"} for s in codes]}
    write_atomic(symbols_path(test_settings.serve_dir), dumps(listing))
    lists = [codes[:90], *(codes[start : start + 5] for start in (100, 110, 120, 130))]  # 第一個人的清單長到能占滿名額

    def session(people, tabs):
        clock = FakeClock("10:00:00")
        service, source, _ = world(clock, _fresh, people=people)
        for _ in range(20):
            for tab in range(tabs):
                service.focus(f"{tab:08d}-0000-4000-8000-000000000001", codes[140 + tab])
            _run(service, clock, 30)
        service.close()
        shutil.rmtree(test_settings.data_dir / "raw")  # 兩次都從零開始計數
        return source.calls

    alone, crowd = session(lists[:1], 1), session(lists, 10)
    assert len(crowd) == len(alone) > 40
    asked = {symbol for _, symbols in crowd for symbol in symbols}
    assert len(asked) <= 100 and all(set(own) & asked for own in lists)
    assert all(set(own) <= asked for own in lists[1:]), "短清單要全部排得進去"


def test_backs_off_pauses_and_recovers(world):
    clock = FakeClock("10:00:00")
    state = {"down": True}
    service, source, events = world(clock, lambda s, now: _down(s, now) if state["down"] else _fresh(s, now))
    while len(source.calls) < 10:
        clock.advance(max(service.step(), 0.5))
    paused_at = source.calls[-1][0]
    assert service.document([])["status"] == {"state": "down", "reason": "failures", "as_of": None, "delay_s": None}
    assert events[-1]["status"]["reason"] == "failures"
    state["down"] = False
    _run(service, clock, 330)
    assert source.calls[10][0] - paused_at >= timedelta(minutes=5)
    assert service.document(["2330"])["status"]["state"] in ("live", "delayed")
    before = len(source.calls)
    _run(service, clock, 1200)
    assert (len(source.calls) - before) >= 1200 / 60 + 10  # 已調快


def test_daily_limit_survives_a_restart(world, test_settings, monkeypatch):
    monkeypatch.setenv("KSTOCK_LIVE_DAILY_REQUESTS", "20")
    limited = type(test_settings)(project_root=test_settings.project_root, data_dir=test_settings.data_dir)
    clock = FakeClock("10:00:00")
    service, source, _ = world(clock, _fresh, settings=limited)
    while len(source.calls) < 12:
        clock.advance(max(service.step(), 0.5))
    again, resumed, events = world(clock, _fresh, settings=limited)
    _run(again, clock, 1800)
    assert len(source.calls) + len(resumed.calls) == 20
    assert again.document([])["status"]["reason"] == "daily_limit" and events[-1]["status"]["state"] == "down"
    alerts = AlertStore(limited, clock=clock)
    assert [a["rule"] for a in alerts.list(open_only=True)] == [LIMIT_RULE]
    clock.now += timedelta(days=1)
    again.step()
    assert alerts.list(open_only=True) == []


def test_restart_continues_the_same_bars(world, test_settings):
    clock = FakeClock("10:01:00")
    service, _, _ = world(clock, _fresh)
    _run(service, clock, 120)
    before = service.today("2330")
    again, _, _ = world(clock, _down)
    again.step()
    assert again.today("2330") == before and before
    assert journal.restore(test_settings, DAY).failures == 1


def test_document_matches_the_latest_snapshot(world):
    clock = FakeClock("10:00:00")
    service, _, events = world(clock, _fresh)
    service.step()
    quote = service.document(["2330", "9999"])["quotes"]
    assert [q["symbol"] for q in quote] == ["2330"]
    assert quote[0]["prev_close"] == 99.0 and quote[0]["base"] == 99.0 and quote[0]["date"] == "2026-12-23"
    assert quote[0]["close"] == quote[0]["bar"]["close"] and quote[0]["bar"]["time"] == "2026-12-23T10:00"
    assert events[-1]["quotes"] == quote


def test_status_follows_the_snapshot_time_not_the_request_time(world):
    clock = FakeClock("10:05:00")
    old = [snap("10:04:50", 100.0, 1000)]
    service, _, _ = world(clock, lambda s, now: old)
    assert service.document([])["status"]["state"] == "closed"  # 還沒開始
    service.step()
    assert service.document([])["status"] == {
        "state": "live", "reason": None, "as_of": "2026-12-23T10:04:50+08:00", "delay_s": 10,
    }
    clock.advance(60)
    assert service.document([])["status"]["state"] == "delayed"
    clock.advance(300)
    assert service.document([])["status"]["reason"] == "stale"


def test_closed_once_the_closing_snapshot_arrives(world):
    clock = FakeClock("13:30:20")
    service, _, events = world(clock, lambda s, now: [snap("13:30:00", 100.0, 9000)])
    service.step()
    assert events[-1]["status"]["state"] == "closed" and events[-1]["quotes"][0]["close"] == 100.0


def test_only_one_process_polls_the_same_data(world):
    clock = FakeClock("20:00:00")
    first, source, _ = world(clock, _fresh)
    second, _, _ = world(clock, _fresh)
    assert first.start() and not second.start()
    second.close()
    first.close()
    assert source.closed
    third, _, _ = world(clock, _fresh)
    assert third.start()
    third.close()
