"""復權純函式：黃金樣本（contracts/fixtures/adjust/）、邊界與效能。"""

from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from kstock.serving.adjust import adjust_bars, anchor_to_forward, backward_factors, forward_factors

FIXTURES = sorted((Path(__file__).resolve().parents[2] / "contracts" / "fixtures" / "adjust").glob("*.json"))
PRICES = ("open", "high", "low", "close")


def events_frame(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame(
        rows, schema={"ex_date": pl.Date, "prev_close": pl.Float64, "ref_price": pl.Float64}, orient="row"
    )


def close_to(actual, expected) -> None:
    assert len(actual) == len(expected)
    for a, e in zip(actual, expected):
        assert (a is None and e is None) or abs(a - e) <= 1e-9 * max(1.0, abs(e)), (a, e)


def load(path: Path) -> tuple[pl.DataFrame, pl.DataFrame, dict]:
    case = json.loads(path.read_text(encoding="utf-8"))
    bars = pl.DataFrame(case["bars"]).with_columns(pl.col("date").str.to_date())
    events = events_frame(
        [(date.fromisoformat(e["ex_date"]), e["prev_close"], e["ref_price"]) for e in case["events"]]
    )
    return bars, events, case["expected"]


def test_golden_fixtures_exist():
    assert FIXTURES


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
@pytest.mark.parametrize("mode", ["forward", "backward"])
def test_golden_bars(path, mode):
    bars, events, expected = load(path)
    out = adjust_bars(bars, events, mode)
    for name in ("factor", *PRICES):
        close_to(out[name].to_list(), expected[mode][name])
    factors = {"forward": forward_factors, "backward": backward_factors}[mode]
    close_to(factors(bars["date"], events).to_list(), expected[mode]["factor"])
    assert out["date"].equals(bars["date"])


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_golden_anchors(path):
    _, events, expected = load(path)
    for anchor in expected["anchors_forward"]:
        close_to([anchor_to_forward(anchor["time"], anchor["price_raw"], events)], [anchor["display_price"]])
        by_date = anchor_to_forward(date.fromisoformat(anchor["time"]), anchor["price_raw"], events)
        close_to([by_date], [anchor["display_price"]])


D = [date(2026, 3, d) for d in (2, 3, 4)]


def test_event_order_does_not_matter():
    rows = [(D[1], 100.0, 90.0), (D[2], 50.0, 49.0)]
    a, b = (forward_factors(D, events_frame(r)).to_list() for r in (rows, rows[::-1]))
    assert a == b
    close_to(a, [0.9 * 0.98, 0.98, 1.0])
    close_to(backward_factors(D, events_frame(rows)).to_list(), [1.0, 100 / 90, 100 / 90 * 50 / 49])


def test_no_events_and_nulls_and_volume_untouched():
    bars = pl.DataFrame(
        {"date": D, "open": [None, 2.0, 3.0], "high": [None, 2.0, 3.0], "low": [None, 2.0, 3.0],
         "close": [None, 2.0, 3.0], "volume_shares": [10, 20, 30]}
    )
    out = adjust_bars(bars, events_frame([]), "forward")
    assert out["factor"].to_list() == [1.0, 1.0, 1.0]
    assert out.drop("factor").equals(bars)
    halved = adjust_bars(bars, events_frame([(D[2], 10.0, 5.0)]), "forward")
    assert halved["close"].to_list() == [None, 1.0, 3.0]
    assert halved["volume_shares"].to_list() == [10, 20, 30]


@pytest.mark.parametrize(
    "rows",
    [
        [(D[1], 100.0, 90.0), (D[1], 100.0, 95.0)],
        [(D[1], 0.0, 90.0)],
        [(D[1], 100.0, -1.0)],
        [(D[1], 100.0, 0.0)],
        [(D[1], None, 90.0)],
        [(D[1], 100.0, float("nan"))],
        [(D[1], float("inf"), 90.0)],
        [(None, 100.0, 90.0)],
    ],
    ids=["duplicate_date", "prev_zero", "ref_negative", "ref_zero", "prev_null", "ref_nan", "prev_inf", "date_null"],
)
def test_bad_events_raise(rows):
    for factors in (forward_factors, backward_factors):
        with pytest.raises(ValueError):
            factors(D, events_frame(rows))


def test_mixed_symbols_raise():
    events = events_frame([(D[1], 100.0, 90.0), (D[2], 100.0, 90.0)]).with_columns(pl.Series("symbol", ["1101", "2330"]))
    with pytest.raises(ValueError):
        forward_factors(D, events)
    bars = pl.DataFrame({"symbol": ["1101", "2330", "2330"], "date": D, **{c: [1.0, 1.0, 1.0] for c in PRICES}})
    with pytest.raises(ValueError):
        adjust_bars(bars, events_frame([]), "forward")
    with pytest.raises(ValueError):
        adjust_bars(bars.head(1), events.tail(1), "forward")  # 事件與 K 棒不是同一檔


def test_unknown_mode_and_null_bar_date_raise():
    bars = pl.DataFrame({"date": D, **{c: [1.0, 1.0, 1.0] for c in PRICES}})
    with pytest.raises(ValueError):
        adjust_bars(bars, events_frame([]), "none")
    with pytest.raises(ValueError):
        forward_factors([D[0], None], events_frame([]))


def test_five_thousand_bars_is_fast():
    days = [date(2000, 1, 1) + timedelta(days=i) for i in range(5000)]
    bars = pl.DataFrame({"date": days, **{c: [10.0] * 5000 for c in PRICES}})
    events = events_frame([(days[i], 100.0, 99.0) for i in range(1, 5000, 100)])
    best = min(_timed(lambda: adjust_bars(bars, events, "forward")) for _ in range(5))
    assert best < 0.05, f"{best * 1000:.1f} ms"


def _timed(fn) -> float:
    start = time.perf_counter()
    fn()
    return time.perf_counter() - start
