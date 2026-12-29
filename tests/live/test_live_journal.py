"""留檔：重播還原、每日請求數續計、半行與壓縮。"""

from __future__ import annotations

import json

from live_support import DAY, TAIPEI, at, recorded, snap

from kstock.adapters.intraday.mis import parse
from kstock.live import journal
from kstock.live.bars import DayBook

NOW = at("09:00:00").replace(tzinfo=TAIPEI)
BATCH = journal.Batch(2, 1)


def _write(settings, batches) -> DayBook:
    book = DayBook(DAY)
    log = journal.Journal(journal.journal_path(settings, DAY))
    for snapshots in batches:
        applied = book.apply(snapshots)
        covered = max((s.time for s in snapshots), default=None)
        log.success(NOW, 60, covered, applied, BATCH)
    log.close()
    return book


def _state(book: DayBook) -> dict:
    return {s: (book.snapshot(s), book.price(s), book.bars(s), book.bars(s, final=True)) for s in book.symbols}


def test_replay_reproduces_the_recorded_session(test_settings):
    book = _write(test_settings, [parse(i["payload"]).snapshots for i in recorded("session-20261223.json")])
    restored = journal.restore(test_settings, DAY)
    assert restored.requests == 14 and restored.failures == restored.broken_lines == 0
    assert _state(restored.book) == _state(book) and restored.book.as_of == book.as_of


def test_replay_keeps_coverage_of_quiet_symbols(test_settings):
    quiet = snap("09:00:10", 50.0, 1000, symbol="1101", open=50.0, high=50.0, low=50.0)
    batches = [[snap(f"09:0{m}:00", 100.0, 1000 * m), quiet] for m in range(1, 7)]
    batches.append([snap("09:07:00", 51.0, 2000, symbol="1101", open=50.0, high=51.0, low=50.0)])
    book = _write(test_settings, batches)
    assert _state(journal.restore(test_settings, DAY).book) == _state(book)
    assert book.bars("1101")[0].complete


def test_failures_and_truncated_lines_still_count_as_requests(test_settings):
    path = journal.journal_path(test_settings, DAY)
    log = journal.Journal(path)
    log.failure(NOW, 20_000, "NetworkError", "network", BATCH)
    log.success(NOW, 60, at("09:01:00"), DayBook(DAY).apply([snap("09:01:00", 100.0, 1000)]), BATCH)
    log.close()
    with path.open("ab") as handle:
        handle.write(b'{"at":"2026-12-23T09:0')  # 寫到一半斷電
    log = journal.Journal(path)
    log.failure(NOW, 5, "RateLimited", "rate_limited", BATCH)
    log.close()
    restored = journal.restore(test_settings, DAY)
    assert (restored.requests, restored.failures, restored.broken_lines) == (4, 2, 1)
    assert restored.book.price("2330") == 100.0
    assert all(json.loads(line) for line in path.read_text().splitlines() if line.endswith("}"))


def test_compress_is_lossless_and_repeatable(test_settings):
    book = _write(test_settings, [[snap("09:01:00", 100.0, 1000)]])
    packed = journal.compress(test_settings, DAY)
    assert packed.suffix == ".gz" and not journal.journal_path(test_settings, DAY).exists()
    assert journal.exists(test_settings, DAY) and journal.compress(test_settings, DAY) is None
    assert _state(journal.restore(test_settings, DAY).book) == _state(book)

    log = journal.Journal(journal.journal_path(test_settings, DAY))  # 壓縮後又查了一次
    log.success(NOW, 60, at("09:02:00"), DayBook(DAY).apply([snap("09:02:00", 101.0, 3000, high=101.0)]), BATCH)
    log.close()
    restored = journal.restore(test_settings, DAY)
    assert restored.requests == 2 and restored.book.price("2330") == 101.0
    journal.compress(test_settings, DAY)
    assert journal.restore(test_settings, DAY).requests == 2


def test_missing_journal_is_an_empty_day(test_settings):
    assert not journal.exists(test_settings, DAY)
    restored = journal.restore(test_settings, DAY)
    assert restored.requests == 0 and restored.book.symbols == []


def test_delay_is_measured_at_arrival_and_stops_at_the_close(test_settings):
    log = journal.Journal(journal.journal_path(test_settings, DAY))
    for received, ms, covered in (("10:00:30", 2000, "10:00:00"), ("10:01:00", 0, "10:00:50"), ("13:34:00", 0, "13:30:00")):
        log.success(at(received).replace(tzinfo=TAIPEI), ms, at(covered), DayBook(DAY).apply([]), BATCH)
    log.failure(NOW, 20_000, "NetworkError", "network", BATCH)
    log.close()
    assert journal.restore(test_settings, DAY).delays == (32.0, 10.0)


def test_batch_sizes_waits_and_failure_kinds_are_numbers_only(test_settings):
    path = journal.journal_path(test_settings, DAY)
    log = journal.Journal(path)
    applied = DayBook(DAY).apply([snap("09:01:00", 100.0, 1000)])
    log.success(NOW, 60, at("09:01:00"), applied, journal.Batch(24, 3), [4.04, 31.0])
    log.success(NOW, 60, at("09:01:00"), applied, journal.Batch(8, 3))
    log.failure(NOW, 20_000, "NetworkError", "network", journal.Batch(8, 3))
    log.close()
    first, second, third = map(json.loads, path.read_text().splitlines())
    assert (first["n"], first["focus"], first["waits"]) == (24, 3, [4.0, 31.0]) and "waits" not in second
    assert third.keys() == {"at", "ms", "n", "focus", "error", "kind"}
    restored = journal.restore(test_settings, DAY)
    assert restored.batches == (24, 8, 8) and restored.focus_waits == (4.0, 31.0)
    assert restored.failure_kinds == {"network": 1}


def test_lines_after_the_close_count_as_requests_but_only_restore_quotes(test_settings):
    book = _write(test_settings, [[snap("10:00:00", 100.0, 5000)], [snap("10:01:00", 101.0, 6000, high=101.0)]])
    bars = book.bars("2330", final=True)
    after = journal.Batch(3, 1, after_close=True)
    log = journal.Journal(journal.journal_path(test_settings, DAY))
    log.failure(NOW, 20_000, "NetworkError", "network", after)
    final = [snap("13:30:00", 104.0, 90_000, high=104.0), snap("13:30:00", 50.0, 7000, symbol="2317")]
    for _ in range(2):  # 第二次沒有變動，只記代碼
        applied = book.close(final, at("13:30:00"))
        log.success(NOW, 60, at("13:30:00"), applied, after, closed=["2330", "2317", "1101"])
    log.close()
    restored = journal.restore(test_settings, DAY)
    assert (restored.requests, restored.failures, restored.broken_lines) == (5, 1, 0)
    assert restored.closed == {"2330", "2317", "1101"} and len(restored.delays) == 2
    assert _state(restored.book) == _state(book) and restored.book.bars("2330", final=True) == bars
    assert restored.book.price("2317") == 50.0 and restored.book.bars("2317") == []


def test_lines_written_before_the_new_fields_still_replay(test_settings):
    """2026-12-28 以前的留檔：同樣的行情、次數與延遲，沒記的欄位留空。"""
    path = journal.journal_path(test_settings, DAY)
    book = _write(test_settings, [[snap("09:01:00", 100.0, 1000)], [snap("09:02:00", 101.0, 3000, high=101.0)]])
    log = journal.Journal(path)
    log.failure(NOW, 5, "NetworkError", "network", BATCH)
    log.close()
    current = journal.restore(test_settings, DAY)
    old = [{k: v for k, v in json.loads(raw).items() if k not in ("n", "focus", "waits", "kind")} for raw in path.read_text().splitlines()]
    path.write_text("".join(json.dumps(line) + "\n" for line in old))
    restored = journal.restore(test_settings, DAY)
    assert _state(restored.book) == _state(book) == _state(current.book)
    assert (restored.requests, restored.failures, restored.broken_lines, restored.delays) == (3, 1, 0, current.delays)
    assert (restored.batches, restored.focus_waits, restored.failure_kinds) == ((), (), {})
