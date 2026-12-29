"""快照組 15 分K：量差、日高低、舊快照、缺漏與收盤撮合。"""

from __future__ import annotations

from datetime import datetime

import pytest
from live_support import DAY, at, recorded, snap

from kstock.adapters.intraday.mis import parse
from kstock.live.bars import DayBook
from kstock.live.session import bar_start, bar_starts


def _book(*snapshots) -> DayBook:
    book = DayBook(DAY)
    for snapshot in snapshots:
        book.apply([snapshot])
    return book


def _rows(book: DayBook, symbol: str = "2330", **kwargs) -> list[tuple]:
    return [
        (b.time.strftime("%H:%M"), b.open, b.high, b.low, b.close, b.volume_shares, b.complete)
        for b in book.bars(symbol, **kwargs)
    ]


@pytest.mark.parametrize(
    ("clock", "start"),
    [("08:59:59", None), ("09:00:00", "09:00:00"), ("09:14:59", "09:00:00"), ("09:15:00", "09:15:00"),
     ("13:29:59", "13:15:00"), ("13:30:00", "13:15:00"), ("13:33:00", "13:15:00")],
)
def test_bar_start(clock, start):
    assert bar_start(at(clock)) == (None if start is None else at(start))


def test_a_day_has_18_bars_ending_at_1315():
    starts = bar_starts(DAY)
    assert (len(starts), starts[0], starts[-1]) == (18, at("09:00:00"), at("13:15:00"))


def test_first_trade_uses_the_official_open_high_low():
    book = _book(snap("08:59:30", None, 0, open=None, high=None, low=None), snap("09:00:20", 101.0, 5000, high=102.0, low=99.0))
    assert _rows(book) == [("09:00", 100.0, 102.0, 99.0, 101.0, 5000, True)]


def test_starting_inside_the_first_bar_counts_everything_since_open():
    assert _rows(_book(snap("09:10:00", 101.0, 5000, high=102.0))) == [("09:00", 100.0, 102.0, 100.0, 101.0, 5000, True)]


def test_a_quote_after_the_close_never_touches_the_bars():
    """收盤後補查只當報價：沒看過的不產生 K 棒，看過一段的 K 棒與涵蓋範圍都不變（ADR 0021）。"""
    book = _book(snap("10:00:00", 100.0, 5000), snap("10:01:00", 101.0, 6000, high=101.0))
    before = _rows(book), _rows(book, final=True), book.whole_day("2330")
    final = snap("13:30:00", 104.0, 90_000, high=105.0, low=98.0)
    other = snap("13:30:00", 50.0, 7000, symbol="2317")
    applied = book.close([final, other], at("13:30:00"))
    assert [s.symbol for s in applied.changed] == ["2330", "2317"]
    assert (_rows(book), _rows(book, final=True), book.whole_day("2330")) == before
    assert book.bars("2317") == [] and book.symbols == ["2330"], "入庫只看 symbols"
    assert (book.snapshot("2330"), book.price("2330"), book.covered("2330")) == (final, 104.0, at("13:30:00"))
    assert book.price("2317") == 50.0 and book.as_of == at("13:30:00")
    again = book.close([final, snap("13:20:00", 99.0, 80_000)], at("13:30:00"))
    assert (again.changed, again.seen) == ((), ("2330",)) and book.price("2330") == 104.0, "舊快照不蓋掉"


def test_volume_is_the_difference_and_new_extremes_join_the_current_bar():
    book = _book(
        snap("09:14:00", 100.0, 5000),
        snap("09:15:30", 101.0, 6000, high=101.0),
        snap("09:16:00", 100.5, 8000, high=103.0, traded="09:15:50"),  # 日高 103 發生在兩次快照之間
    )
    assert _rows(book) == [
        ("09:00", 100.0, 100.0, 100.0, 100.0, 5000, True),
        ("09:15", 101.0, 103.0, 100.5, 100.5, 3000, True),
    ]


def test_trade_belongs_to_the_bar_of_its_own_time():
    book = _book(snap("09:14:00", 100.0, 5000), snap("09:15:10", 102.0, 6000, traded="09:14:58", high=102.0))
    assert _rows(book) == [("09:00", 100.0, 102.0, 100.0, 102.0, 6000, True)]


def test_volume_waits_for_a_known_price_instead_of_inventing_one():
    stale = snap("09:16:00", 100.0, 7000, traded="09:14:00")  # 量增加、trade 仍停在上一根
    book = _book(snap("09:14:00", 100.0, 5000), stale)
    assert _rows(book) == [("09:00", 100.0, 100.0, 100.0, 100.0, 5000, True)]
    book.apply([snap("09:17:00", 101.0, 7500, high=101.0)])
    assert _rows(book)[1:] == [("09:15", 101.0, 101.0, 101.0, 101.0, 2500, True)]


@pytest.mark.parametrize(
    "older",
    [snap("09:15:00", 90.0, 9000, low=90.0), snap("09:16:30", 90.0, 5500, low=90.0)],
    ids=["time went back", "volume went back"],
)
def test_older_snapshot_is_dropped(older):
    book = _book(snap("09:14:00", 100.0, 5000), snap("09:16:00", 101.0, 6000, high=101.0))
    before = _rows(book)
    applied = book.apply([older])
    assert applied.changed == () and applied.seen == () and _rows(book) == before


def test_gap_across_bars_is_marked_and_its_volume_is_not_assigned():
    book = _book(
        snap("09:14:00", 100.0, 5000),
        snap("09:40:00", 105.0, 50_000, high=106.0),
        snap("09:46:00", 105.5, 51_000, high=106.0),
        snap("09:47:00", 105.0, 52_000, high=106.0),
    )
    assert _rows(book) == [
        ("09:00", 100.0, 100.0, 100.0, 100.0, 5000, False),
        ("09:30", 105.0, 105.0, 105.0, 105.0, 0, False),
        ("09:45", 105.5, 105.5, 105.0, 105.0, 1000, False),  # 09:40→09:46 也超過 3 分鐘
    ]


def test_gap_without_trades_loses_nothing():
    book = _book(snap("09:14:00", 100.0, 5000), snap("09:40:00", 100.0, 5000, traded="09:14:00"))
    assert _rows(book) == [("09:00", 100.0, 100.0, 100.0, 100.0, 5000, True)]


def test_starting_midway_does_not_draw_unseen_bars():
    book = _book(snap("10:20:00", 100.0, 5000, traded="10:05:00"))
    assert _rows(book) == []
    book.apply([snap("10:21:00", 100.5, 6000, high=100.5)])
    assert _rows(book) == [("10:15", 100.5, 100.5, 100.5, 100.5, 1000, False)]


def test_closing_auction_joins_the_last_bar():
    book = _book(
        snap("13:24:50", 100.0, 5000),
        snap("13:26:00", None, 5000),  # 試撮
        snap("13:28:30", None, 5000),
        snap("13:30:00", 98.0, 9000, low=98.0),
    )
    assert _rows(book, final=True)[-1] == ("13:15", 100.0, 100.0, 98.0, 98.0, 4000, False)  # 13:24 才開始看


def test_final_marks_bars_after_the_last_sighting():
    snapshots = [snap("09:01:00", 100.0, 1000), snap("09:03:00", 100.0, 2000)]
    book = _book(*snapshots)
    assert _rows(book) == [("09:00", 100.0, 100.0, 100.0, 100.0, 2000, True)]
    assert _rows(book, final=True)[0][-1] is False and not book.whole_day("2330")


def test_quiet_stock_is_covered_by_the_rest_of_the_batch():
    book = DayBook(DAY)
    quiet = snap("09:00:10", 50.0, 1000, symbol="1101", open=50.0, high=50.0, low=50.0)
    for minute in range(1, 6):
        book.apply([snap(f"09:0{minute}:00", 100.0, 1000 * minute), quiet])
    late = snap("09:06:00", 51.0, 2000, symbol="1101", open=50.0, high=51.0, low=50.0)
    book.apply([late])
    assert _rows(book, "1101") == [("09:00", 50.0, 51.0, 50.0, 51.0, 2000, True)]


def test_previous_day_snapshots_are_ignored():
    book = DayBook(datetime(2026, 12, 24).date())
    assert book.apply([snap("13:30:00", 100.0, 5000)]).changed == () and book.as_of is None


def test_a_newer_row_inside_an_older_response_is_kept():
    book = DayBook(DAY)
    other = snap("09:05:00", 50.0, 1000, symbol="2317")
    book.apply([snap("09:04:00", 100.0, 5000), other])
    applied = book.apply([snap("09:04:20", 101.0, 6000, high=101.0)])  # 整份回應只到 09:04:20
    assert [s.symbol for s in applied.changed] == ["2330"] and book.as_of == at("09:05:00")
    assert _rows(book) == [("09:00", 100.0, 101.0, 100.0, 101.0, 6000, True)]


def test_recorded_session_replays_without_going_backwards():
    book = DayBook(DAY)
    volumes = []
    for item in recorded("session-20261223.json"):
        book.apply(parse(item["payload"]).snapshots)
        volumes.append(book.snapshot("2330").volume_shares)
    assert volumes == sorted(volumes) and volumes[-1] == 14_244_000
    (first, bar) = book.bars("2330")[0], book.bars("2330")[-1]
    assert first is not None and bar.time == at("11:45:00") and not bar.complete  # 11:51 才開始看
    assert (bar.high, bar.low, bar.close) == (2070.0, 2060.0, 2065.0)
    assert bar.volume_shares == 14_244_000 - 14_042_000
