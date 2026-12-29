"""輪詢服務：以假時鐘逐步推進，檢查按需查詢、時段、節流、上限、重啟接續與狀態。"""

from __future__ import annotations

import json
import threading
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest
from live_support import DAY, FakeClock, FakeSource, at, snap

from conftest import make_daily_bars

from kstock.adapters.intraday.mis import MisReply
from kstock.live import journal
from kstock.live.service import LIMIT_RULE, LiveService, coverage, finished
from kstock.live.session import CATCH_UP_UNTIL
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import NetworkError
from kstock.obs.alerts import AlertStore
from kstock.serving.layout import dumps, symbols_path, write_atomic

USER, CLIENT = "u1", "aaaaaaaa-0000-4000-8000-000000000001"
CODES = [f"{1000 + i}" for i in range(150)]


@pytest.fixture
def world(test_settings, store):
    """掛牌的 2330、8299、2317 與 150 檔編號標的；回傳建立服務的函式。`lists` 是（帳號, 清單）→ 成員。"""
    rows = [("2330", "TSE"), ("8299", "OTC"), ("2317", "TSE"), *((code, "TSE") for code in CODES)]
    write_atomic(
        symbols_path(test_settings.serve_dir),
        dumps({"symbols": [{"symbol": s, "market": m, "status": "active"} for s, m in rows]}),
    )
    store.write_normalized("daily", pl.concat([make_daily_bars(s, ["2026-12-22"], [99.0]) for s, _ in rows[:3]]))

    def build(clock, reply, *, settings=test_settings, lists=None, **options):
        source, events = FakeSource(reply), []
        lookups: list[set] = []

        def members(wanted):
            lookups.append(set(wanted))
            return {key: list((lists or {})[key]) for key in wanted if key in (lists or {})}

        service = LiveService(
            settings, members=members, publish=events.append, source=source, clock=clock,
            alerts=AlertStore(settings, clock=clock), **options,
        )
        service.lookups = lookups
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


def _run(service, clock, seconds: float, pages=((USER, CLIENT, "2330"),)) -> None:
    """推進時間；`pages` 的每一頁都開著，每 30 秒回報一次。"""
    end, beat = clock.now + timedelta(seconds=seconds), clock.now
    while clock.now < end:
        if clock.now >= beat:
            for page in pages:
                service.focus(*page)
            beat = clock.now + timedelta(seconds=30)
        clock.advance(max(min(service.step(), 30), 0.5))


def test_polls_only_during_the_session(world):
    clock = FakeClock("08:00:00")
    service, source, _ = world(clock, _fresh)
    _run(service, clock, 8 * 3600)
    times = [at for at, _ in source.calls]
    assert times[0].strftime("%H:%M") == "08:59" and times[-1].strftime("%H:%M") == "13:34"
    assert min(b - a for a, b in zip(times, times[1:])) >= timedelta(seconds=15)
    assert 1000 < len(times) < 1120  # 間隔 15 秒，4 小時 36 分


def test_nobody_watching_means_no_requests_and_no_lookups(world):
    clock = FakeClock("08:50:00")
    service, source, _ = world(clock, _fresh, lists={(USER, "w"): CODES})
    _run(service, clock, 5 * 3600, pages=())
    assert source.calls == [] and service.lookups == []


def test_stops_after_the_last_page_expires(world):
    clock = FakeClock("10:00:00")
    service, source, _ = world(clock, _fresh, lists={(USER, "w"): ["2317"]})
    _run(service, clock, 60, pages=((USER, CLIENT, "2330", "w"),))
    left = clock.now
    _run(service, clock, 600, pages=())
    assert source.calls[-1][0] <= left + timedelta(seconds=90)
    count, lookups = len(source.calls), len(service.lookups)
    _run(service, clock, 600, pages=())
    assert (len(source.calls), len(service.lookups)) == (count, lookups)
    assert service.document(["2330"])["quotes"][0]["symbol"] == "2330"  # 快取還在


def test_replaying_the_journal_does_not_restore_subscriptions(world):
    clock = FakeClock("10:00:00")
    service, source, _ = world(clock, _fresh)
    _run(service, clock, 60)
    again, resumed, _ = world(clock, _fresh)
    _run(again, clock, 600, pages=())
    assert source.calls and resumed.calls == []
    assert again.document(["2330"])["quotes"]
    assert again.document(["2330"])["status"]["reason"] == "starting"  # 沒有人看而沒查，不是來源中斷


def test_three_people_share_one_symbol_until_nobody_needs_it(world):
    """計畫 §1.1：甲、乙看 2330，丙的清單也有 2330；依序離開。"""
    clock = FakeClock("10:00:00")
    lists = {("c", "has"): ["2317", "2330"], ("c", "without"): ["2317"]}
    service, source, _ = world(clock, _fresh, lists=lists)
    a, b, c = ("a", CLIENT, "2330"), ("b", CLIENT, "2330"), ("c", CLIENT, "8299", "has")

    def asked(seconds, pages):
        start = len(source.calls)
        _run(service, clock, seconds, pages)
        return [symbols for _, symbols in source.calls[start:]]

    assert all(call == ["2330", "8299", "2317"] for call in asked(120, (a, b, c)))
    assert all(call[:2] == ["2330", "8299"] for call in asked(300, (b, c)))
    last = asked(300, (c,))[-1]
    assert last[0] == "8299" and sorted(last[1:]) == ["2317", "2330"], "降為 P1，排在焦點後面"
    later = asked(300, ((*c[:3], "without"),))
    assert all(call == ["8299", "2317"] for call in later), "切換清單立即取代"
    assert service.document(["2330"])["quotes"], "保留快取"


def test_first_round_after_a_switch_asks_for_the_new_focus(world):
    clock = FakeClock("10:00:00")
    service, source, _ = world(clock, _fresh)
    service.focus(USER, CLIENT, "2330")
    service.step()
    for _ in range(5):  # 還沒到期：切股與喚醒都不會讓下一次請求提早
        clock.advance(1)
        service.focus(USER, CLIENT, "8299")
        assert service.step() > 0
    _run(service, clock, 15, pages=())
    assert [symbols for _, symbols in source.calls] == [["2330"], ["8299"]]
    assert source.calls[1][0] - source.calls[0][0] == timedelta(seconds=15)


def test_switching_does_not_reset_the_backoff(world):
    clock = FakeClock("10:00:00")
    service, source, _ = world(clock, _down)
    start = clock.now
    for i in range(1200):
        service.focus(USER, CLIENT, CODES[i % 150])
        service.step()
        clock.advance(0.5)
    gaps = [(b - a).total_seconds() for (a, _), (b, _) in zip(source.calls, source.calls[1:])]
    assert gaps[0] >= 30 and min(gaps[1:]) >= 60 and clock.now - start == timedelta(minutes=10)


def test_an_unexpected_error_still_leaves_a_gap(world):
    """請求途中的程式錯誤也算一次：喚醒不得造成連續請求。"""
    clock = FakeClock("10:00:00")

    def broken(symbols, now):
        raise RuntimeError("boom")

    service, source, _ = world(clock, broken)
    service.focus(USER, CLIENT, "2330")
    with pytest.raises(RuntimeError):
        service.step()
    service.focus(USER, CLIENT, "8299")
    assert service.step() > 0 and len(source.calls) == 1


def test_only_a_changed_demand_wakes_the_scheduler(world):
    clock = FakeClock("10:00:00")
    service, _, _ = world(clock, _fresh)
    woken = []
    for page in ((USER, CLIENT, "2330"), (USER, CLIENT, "2330"), (USER, CLIENT, "2330", "w"), (USER, CLIENT, "2330", "w"), (USER, CLIENT, "2317", "w")):
        service._wake.clear()
        service.focus(*page)
        woken.append(service._wake.is_set())
    assert woken == [True, False, True, False, True]
    clock.advance(91)
    service._wake.clear()
    service.focus(USER, CLIENT, "2317", "w")
    assert service._wake.is_set(), "過期後回來等同新的訂閱"


def test_a_page_wakes_a_waiting_thread(world):
    """真的執行緒：沒有人看時在等 30 秒，新訂閱要立刻查。"""
    clock = FakeClock("10:00:00")
    asked = threading.Event()
    service, source, _ = world(clock, lambda s, now: asked.set() or _fresh(s, now))
    assert service.start()
    try:
        assert not asked.wait(0.2)
        service.focus(USER, CLIENT, "2330")
        assert asked.wait(5)
    finally:
        service.close()
    assert [symbols for _, symbols in source.calls] == [["2330"]]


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


def test_five_people_with_ten_tabs_cost_the_same_requests_as_one(world):
    lists = {("p0", "w"): CODES[:90]} | {(f"p{i}", "w"): CODES[80 + 10 * i : 85 + 10 * i] for i in range(1, 5)}

    def session(people, tabs):
        clock = FakeClock("10:00:00")
        service, source, _ = world(clock, _fresh, lists=lists)
        _run(service, clock, 600, [(f"p{p}", f"{t}", CODES[140 + t], "w") for p in range(people) for t in range(tabs)])
        service.close()
        return source.calls

    alone, crowd = session(1, 1), session(5, 10)
    assert len(crowd) == len(alone) == 40
    assert all(len(symbols) == len(set(symbols)) <= 50 for _, symbols in crowd)
    early = {symbol for _, symbols in crowd[:2] for symbol in symbols}
    assert all(set(lists[f"p{i}", "w"]) <= early for i in range(1, 5)), "短清單不被長清單擠掉"
    assert {s for own in lists.values() for s in own} <= {s for _, symbols in crowd for s in symbols}


def test_list_changes_apply_at_the_next_round(world):
    clock = FakeClock("10:00:00")
    lists = {(USER, "w"): ["2317"]}
    service, source, _ = world(clock, _fresh, lists=lists)
    page = ((USER, CLIENT, "2330", "W"),)  # 識別碼不分大小寫
    _run(service, clock, 20, page)
    lists[USER, "w"] = ["8299"]
    _run(service, clock, 20, page)
    del lists[USER, "w"]  # 刪除或帳號停用：不沿用舊成員
    _run(service, clock, 20, page)
    seen = [symbols for _, symbols in source.calls]
    assert seen[0] == ["2330", "2317"] and ["2330", "8299"] in seen and seen[-1] == ["2330"]
    assert len(service.lookups) == len(source.calls) and all(look == {(USER, "w")} for look in service.lookups)


def test_backs_off_pauses_and_recovers(world):
    clock = FakeClock("10:00:00")
    state = {"down": True}
    service, source, events = world(clock, lambda s, now: _down(s, now) if state["down"] else _fresh(s, now))
    while len(source.calls) < 10:
        service.focus(USER, CLIENT, "2330")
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
        service.focus(USER, CLIENT, "2330")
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
    again.focus(USER, CLIENT, "2330")
    again.step()
    assert again.today("2330") == before and before
    assert journal.restore(test_settings, DAY).failures == 1


def test_document_matches_the_latest_snapshot(world):
    clock = FakeClock("10:00:00")
    service, _, events = world(clock, _fresh)
    service.focus(USER, CLIENT, "2330")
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
    service.focus(USER, CLIENT, "2330")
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
    service.focus(USER, CLIENT, "2330")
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


def test_each_symbol_reports_its_own_coverage(world):
    """不能用其他股票的新時間替代；沒有成交也不等於沒有更新。"""
    clock = FakeClock("10:05:00")
    traded = {"2330": "10:04:50", "2317": "10:04:50"}
    service, _, events = world(clock, lambda symbols, now: [snap(traded[s], 100.0, 1000, symbol=s) for s in symbols])
    _run(service, clock, 1, pages=((USER, CLIENT, "2330"),))
    assert events[-1]["covered"] == {"2330": "2026-12-23T10:04:50+08:00"}
    clock.advance(120)
    traded["2317"] = "10:06:55"  # 之後只有另一檔在更新
    _run(service, clock, 1, pages=((USER, CLIENT, "2317"),))
    document = service.document(["2330", "2317", "8299"])
    assert document["covered"] == {"2330": "2026-12-23T10:04:50+08:00", "2317": "2026-12-23T10:06:55+08:00"}
    assert document["status"]["as_of"] == "2026-12-23T10:06:55+08:00"


def test_a_quiet_stock_keeps_its_coverage_moving(world):
    """整批只有一檔冷門股：最後一筆成交停在很久以前，來源仍在更新，不是中斷。"""
    clock = FakeClock("10:40:00")
    volumes = {"at": "10:00:10", "shares": 5000}
    service, source, events = world(clock, lambda s, now: [snap(volumes["at"], 100.0, volumes["shares"])])
    source.generated = lambda now: now.replace(tzinfo=None) - timedelta(seconds=5)
    _run(service, clock, 60)
    document = service.document(["2330"])
    assert document["status"]["state"] == "delayed" and document["status"]["delay_s"] < 180
    assert document["quotes"][0]["time"] == "2026-12-23T10:00:10+08:00" < document["covered"]["2330"]
    assert events[-1]["quotes"] == [] and "2330" in events[-1]["covered"], "沒有變動也推送涵蓋時間"
    volumes |= {"at": clock.now.strftime("%H:%M:%S"), "shares": 6000}
    _run(service, clock, 20)
    (bar,) = service.today("2330")
    assert (bar.time, bar.volume_shares) == (at("10:30:00"), 1000)


@pytest.mark.parametrize(
    ("times", "generated", "expected"),
    [
        (["10:00:00", "10:04:00"], None, "10:04:00"),
        (["10:00:00"], "10:05:00", "10:03:00"),
        (["10:04:00"], "10:05:00", "10:04:00"),
        (["13:20:00"], "13:34:00", "13:29:59"),  # 沒看到收盤快照就不算收盤
        (["13:30:00"], "13:34:00", "13:30:00"),
        ([], "10:05:00", None),
    ],
)
def test_coverage_is_conservative(times, generated, expected):
    reply = MisReply(tuple(snap(t, 100.0, 1000) for t in times), 5.0, generated and at(generated))
    assert coverage(reply, DAY) == (expected and at(expected))
    assert coverage(reply, DAY + timedelta(days=1)) is None


def test_journal_records_batches_and_how_long_a_new_focus_waited(world, test_settings):
    clock = FakeClock("08:30:00")
    service, source, _ = world(clock, _fresh, lists={(USER, "w"): ["2330", "2317", "8299"]})
    page, other = (USER, CLIENT, "2330", "w"), ("u2", CLIENT, "2330", None)
    _run(service, clock, 1800 + 60, pages=(page, other))  # 08:30 就開著，08:59 才開始查、09:00 才有行情
    _run(service, clock, 5, pages=(page, other))
    service.focus(USER, CLIENT, "2317", "w")
    asked = clock.now
    _run(service, clock, 60, pages=((USER, CLIENT, "2317", "w"), other))
    answered = next(at for at, symbols in source.calls if at >= asked and "2317" in symbols)
    service.close()
    restored = journal.restore(test_settings, DAY)
    assert set(restored.batches) == {3}
    first, second = restored.focus_waits  # 兩人看同一檔只算一次，續期不算
    assert 60 <= first < 80 and second == (answered - asked).total_seconds() < 16
    text = journal.journal_path(test_settings, DAY).read_text()
    assert USER not in text and CLIENT not in text and '"focus":2' in text


def test_a_failed_request_is_recorded_with_its_kind(world, test_settings):
    clock = FakeClock("10:00:00")
    service, _, _ = world(clock, _down)
    _run(service, clock, 20)
    service.close()
    restored = journal.restore(test_settings, DAY)
    assert restored.failure_kinds == {"network": restored.failures} and restored.focus_waits == ()


# ── 打開就補當天行情（ADR 0021） ──


def test_opening_mid_session_brings_the_whole_day_at_once(world):
    """10:40 才有人看：第一次查到就是全天的開高低與累計量，不是從 10:40 起算。"""
    clock = FakeClock("09:00:00")
    whole = {"open": 101.0, "high": 109.0, "low": 95.0}
    service, source, events = world(clock, lambda s, now: [snap(now.strftime("%H:%M:%S"), 104.0, 8_000_000, symbol=x, **whole) for x in s])
    _run(service, clock, 100 * 60, pages=())
    assert source.calls == []
    _run(service, clock, 1)
    assert [at.strftime("%H:%M") for at, _ in source.calls] == ["10:40"]
    (quote,) = events[-1]["quotes"]
    assert {k: quote[k] for k in whole} == whole and (quote["close"], quote["volume_shares"]) == (104.0, 8_000_000)
    assert quote["prev_close"] == 99.0 and quote["date"] == "2026-12-23"


def test_one_idle_page_does_not_stop_another_watching_the_same_symbol(world):
    clock = FakeClock("10:00:00")
    service, source, _ = world(clock, _fresh)
    idle, watching = (USER, CLIENT, "2330"), ("u2", CLIENT, "2330")
    _run(service, clock, 60, pages=(idle, watching))
    before = len(source.calls)
    _run(service, clock, 600, pages=(watching,))  # 停止續期的那一頁不再回報
    assert len(source.calls) - before == 40 and {tuple(s) for _, s in source.calls} == {("2330",)}
    before = len(source.calls)
    _run(service, clock, 600, pages=())
    assert len(source.calls) - before <= 6, "都停了：90 秒內停查"


def _close(symbols, now):
    """收盤後的最終快照。"""
    return [snap("13:30:00", 104.0, 20_000_000, symbol=s, open=101.0, high=109.0, low=95.0) for s in symbols]


def _generated(now):
    return now.replace(tzinfo=None) - timedelta(seconds=5)


def test_after_the_close_each_symbol_is_asked_once(world, test_settings):
    clock = FakeClock("13:46:00")
    service, source, events = world(clock, _close, lists={(USER, "w"): ["2317", "2330"]})
    source.generated = _generated
    page = ((USER, CLIENT, "2330", "w"),)
    _run(service, clock, 1200, pages=page)
    assert [symbols for _, symbols in source.calls] == [["2330", "2317"]]
    assert events[-1]["status"]["state"] == "closed" and events[-1]["covered"].keys() == {"2330", "2317"}
    quote = service.document(["2330"])["quotes"][0]
    assert (quote["open"], quote["high"], quote["low"], quote["close"], quote["volume_shares"]) == (101.0, 109.0, 95.0, 104.0, 20_000_000)
    assert quote["bar"] is None and service.today("2330") == []
    _run(service, clock, 60, pages=((USER, CLIENT, "8299", "w"),))
    assert [symbols for _, symbols in source.calls[1:]] == [["8299"]], "切股只補查新的那一檔"

    again, resumed, _ = world(clock, _close, lists={(USER, "w"): ["2317", "2330"]})
    _run(again, clock, 600, pages=page)
    assert resumed.calls == [] and again.today("2330") == []
    assert again.document(["2330"])["quotes"] == service.document(["2330"])["quotes"]
    assert journal.restore(test_settings, DAY).requests == 2


def test_after_the_close_the_journal_is_free_to_be_compressed(world, test_settings):
    clock = FakeClock("13:46:00")
    service, _, _ = world(clock, _close)
    _run(service, clock, 5)
    assert service._journal is None and journal.compress(test_settings, DAY) is not None
    _run(service, clock, 60, pages=((USER, CLIENT, "8299"),))  # 壓縮後又補查一檔
    assert service._journal is None and journal.restore(test_settings, DAY).closed == {"2330", "8299"}


def test_watched_through_the_close_needs_no_extra_request(world):
    clock = FakeClock("13:28:00")
    service, source, _ = world(clock, lambda s, now: _fresh(s, now) if now.strftime("%H:%M") < "13:30" else _close(s, now))
    _run(service, clock, 3600)
    assert source.calls[-1][0].strftime("%H:%M") == "13:34"
    assert [bar.time for bar in service.today("2330")] == [at("13:15:00")]


def test_leaving_before_the_close_catches_up_without_changing_the_bars(world):
    clock = FakeClock("10:00:00")
    service, source, _ = world(clock, lambda s, now: _fresh(s, now) if now.hour < 13 else _close(s, now))
    _run(service, clock, 600)
    bars = service.today("2330")
    clock.advance(4 * 3600)
    before = len(source.calls)
    _run(service, clock, 300)
    assert len(source.calls) == before + 1 and service.today("2330") == bars
    assert service.document(["2330"])["quotes"][0]["close"] == 104.0


def test_catching_up_backs_off_like_the_session(world):
    clock = FakeClock("13:46:00")
    state = {"down": True}
    service, source, _ = world(clock, lambda s, now: _down(s, now) if state["down"] else _close(s, now))
    _run(service, clock, 300)
    gaps = [(b - a).total_seconds() for (a, _), (b, _) in zip(source.calls, source.calls[1:])]
    assert gaps[0] >= 30 and min(gaps[1:]) >= 60
    state["down"] = False
    before = len(source.calls)
    _run(service, clock, 600)
    assert len(source.calls) == before + 1


def test_catching_up_ignores_a_stale_cached_reply(world):
    """來源快取送回收盤前的內容：不算查完，下一輪再查。"""
    clock = FakeClock("13:46:00")
    old = [snap("13:24:55", 100.0, 5000)]
    service, source, _ = world(clock, lambda s, now: old if len(source.calls) < 3 else _close(s, now))
    source.generated = lambda now: at("13:25:10") if len(source.calls) < 3 else _generated(now)
    _run(service, clock, 600)
    assert len(source.calls) == 3 and service.document(["2330"])["quotes"][0]["close"] == 104.0


@pytest.mark.parametrize(
    ("generated", "expected"),
    [("13:46:00", ["2330", "2317", "1101"]), (None, ["2330", "2317", "1101"]), ("13:31:00", ["2330"])],
)
def test_symbols_without_a_closing_trade_are_not_asked_forever(generated, expected):
    """2317 最後成交在 11 點、1101 停牌不在回應裡：來源內容夠新就算查完。"""
    snapshots = (snap("13:30:00", 100.0, 9000), snap("11:00:00", 50.0, 1000, symbol="2317"))
    reply = MisReply(snapshots, 5.0, generated and at(generated))
    assert finished(reply, [("2330", "TSE"), ("2317", "TSE"), ("1101", "TSE")], DAY) == expected


@pytest.mark.parametrize("case", ["nobody", "holiday", "official", "late"])
def test_no_catching_up_when_it_is_not_needed(world, store, case):
    clock = FakeClock("16:00:00" if case == "late" else "13:46:00", date(2026, 12, 26) if case == "holiday" else DAY)
    if case == "official":
        store.write_normalized("daily", make_daily_bars("1101", [DAY.isoformat()], [30.0]))  # 上市已入庫
    service, source, _ = world(clock, _close)
    _run(service, clock, 3600, pages=() if case == "nobody" else ((USER, CLIENT, "2330"),))
    assert source.calls == []


def test_catching_up_counts_toward_the_daily_limit(world, test_settings, monkeypatch):
    monkeypatch.setenv("KSTOCK_LIVE_DAILY_REQUESTS", "3")
    limited = type(test_settings)(project_root=test_settings.project_root, data_dir=test_settings.data_dir)
    clock = FakeClock("13:46:00")
    service, source, _ = world(clock, _down, settings=limited)
    _run(service, clock, 3600)
    assert len(source.calls) == 3 and journal.restore(limited, DAY).requests == 3


def test_catching_up_stops_as_each_market_is_stored(world, store):
    """上市先入庫、上櫃還沒：只補查上櫃的。"""
    clock = FakeClock("14:40:00")
    store.write_normalized("daily", make_daily_bars("2330", [DAY.isoformat()], [104.0]))
    service, source, _ = world(clock, _close, lists={(USER, "w"): ["2317", "8299"]})
    _run(service, clock, 300, pages=((USER, CLIENT, "2330", "w"),))
    assert [symbols for _, symbols in source.calls] == [["8299"]]


def test_catching_up_ends_at_the_deadline_of_prices():
    jobs = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "jobs.json").read_text(encoding="utf-8"))["jobs"]
    (prices,) = [job for job in jobs if job["name"] == "prices"]
    assert prices["deadline"]["at"] == CATCH_UP_UNTIL.strftime("%H:%M")
