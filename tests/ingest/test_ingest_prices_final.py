"""`prices_final`：17:46、BFIAUU 已公布、相隔 60 秒兩次一致才採用。"""

from __future__ import annotations

from datetime import date

import pytest
from ingest_support import DAY, LOW_FLOORS, Env, at, no_data_payload

from kstock.ingest.daily_prices import prices, prices_final
from kstock.ingest.job import IngestState
from kstock.obs import HolidayError, UpstreamNotReady


@pytest.fixture
def env(test_settings) -> Env:
    return Env(test_settings, now=at(DAY, "18:00"))


def _run(env: Env, day: date = DAY):
    return prices_final(env.ctx(day), floors=LOW_FLOORS)


def _quote_table(payload):
    return next(t for t in payload["tables"] if (t.get("fields") or [None])[0] == "證券代號")


def _volume(text):
    def override(payload, _):
        next(r for r in _quote_table(payload)["data"] if r[0] == "2330")[2] = text
        return payload

    return override


def test_overwrites_provisional_and_marks_final(env):
    env.now = at(DAY, "14:30")
    env.replay.overrides["twse/mi_index"] = _volume("1,000")
    prices(env.ctx(), floors=LOW_FLOORS)
    assert IngestState.load(env.settings).provisional_volume_date == DAY

    env.replay.overrides.clear()
    env.replay.calls.clear()
    env.now = at(DAY, "18:00")
    env.slept.clear()
    result = _run(env)
    assert env.row("daily", "2330")["volume_shares"] == 28_841_692
    assert env.replay.count("twse/mi_index") == 2 and env.replay.count("twse/bfiauu") == 1
    assert [s for s in env.slept if s >= 60] == [60]
    assert "2330" in result.changed_symbols
    assert IngestState.load(env.settings) == IngestState(final_through=DAY)


def test_before_tpex_final_time_does_not_even_request(env):
    env.now = at(DAY, "17:45")
    with pytest.raises(UpstreamNotReady):
        _run(env)
    assert env.replay.calls == []


def test_unpublished_block_trades(env):
    env.replay.overrides["twse/bfiauu"] = lambda payload, _: {**payload, "data": []}
    ctx = env.ctx()
    with pytest.raises(UpstreamNotReady):
        prices_final(ctx, floors=LOW_FLOORS)
    assert ctx.official.last.endpoint == "BFIAUU"
    assert env.hashes() == {} and not [s for s in env.slept if s >= 60]


def test_two_fetches_must_match(env):
    env.replay.overrides["twse/mi_index"] = lambda payload, n: payload if n == 1 else _volume("9")(payload, n)
    with pytest.raises(UpstreamNotReady):
        _run(env)
    assert env.hashes() == {} and IngestState.load(env.settings) == IngestState()


def test_holiday(env):
    saturday = date(2026, 12, 19)
    env.now = at(saturday, "18:00")
    env.replay.overrides["twse/mi_index"] = no_data_payload
    with pytest.raises(HolidayError):
        _run(env, saturday)


def test_otc_failure_does_not_mark_final(env):
    env.replay.overrides["tpex/daily_quotes"] = lambda payload, _: {**payload, "tables": [
        {**t, "data": []} for t in payload["tables"]]}
    with pytest.raises(UpstreamNotReady):
        _run(env)
    assert set(env.rows("daily")["market"]) == {"TSE"}
    assert IngestState.load(env.settings).final_through is None


def test_past_final_day_is_not_refetched(env):
    IngestState(final_through=DAY).save(env.settings)
    env.now = at(date(2026, 12, 22), "09:00")
    result = _run(env)
    assert result.detail["skipped"] == "already_final" and env.replay.calls == []


def test_past_day_without_final_is_fetched(env):
    env.now = at(date(2026, 12, 22), "09:00")
    _run(env)
    assert env.row("daily", "2330")["close"] == 2195.0
    assert IngestState.load(env.settings).final_through == DAY
