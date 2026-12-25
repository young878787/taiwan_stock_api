"""價格品質規則（B8、B10）：興櫃列排除、未解釋跳動的判定與歸零。"""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from kstock.config.settings import settings
from kstock.quality import price_jumps as q

LIMITS = q.load_price_limits(settings.contracts_dir)


def days_from(start: date, count: int) -> list[date]:
    return [start + timedelta(days=i) for i in range(count)]


def frame(days: list[date], close: list[float | None], symbol: str = "1101", factor: float = 1.0) -> pl.DataFrame:
    schema = {"symbol": pl.Utf8, "date": pl.Date, "close": pl.Float64, "factor": pl.Float64}
    return pl.DataFrame([(symbol, d, c, factor) for d, c in zip(days, close, strict=True)], schema=schema, orient="row")


def jumps_of(rows: pl.DataFrame, days: list[date]) -> list[tuple[date, str]]:
    return q.find_jumps(rows, q.sessions_of(pl.Series(days)), LIMITS).select("date", "reason").rows()


@pytest.mark.parametrize(
    ("start", "move", "flagged"),
    [
        (date(2015, 5, 25), 0.08, False),  # 7% 時代，8% 仍在容許誤差內
        (date(2015, 5, 25), 0.10, True),
        (date(2015, 6, 1), 0.10, False),  # 2015-06-01 起 10%
        (date(2015, 6, 1), -0.12, True),
    ],
)
def test_limit_follows_the_effective_period(start, move, flagged):
    days = days_from(start, 3)
    assert bool(jumps_of(frame(days, [100.0, 100.0, 100.0 * (1 + move)]), days)) is flagged


def test_listed_days_without_a_trade_compound_the_limit():
    """連續三天沒成交後 -25%：是逐日跌停的真實虧損，不是壞資料。"""
    days = days_from(date(2020, 1, 1), 5)
    assert jumps_of(frame(days, [100.0, None, None, 75.0, 75.0]), days) == []
    # 沒有掛牌（停牌）的日子基準不會動，同樣的跌幅就是未解釋
    halted = frame(days, [100.0, None, None, 75.0, 75.0]).filter(pl.col("close").is_not_null())
    assert jumps_of(halted, days) == [(days[3], "limit")]


def test_newly_listed_stock_has_no_limit_for_five_days():
    days = days_from(date(2020, 1, 1), 12)
    prices = [100.0, 130.0, 170.0, 221.0, 290.0, 377.0]
    assert jumps_of(frame(days[3:9], prices), days) == [(days[8], "limit")]
    # 資料起點就在場的標的不是新上市
    assert jumps_of(frame(days[:2], prices[:2]), days) == [(days[1], "limit")]


def test_relisted_after_a_long_absence_is_a_new_series():
    days = days_from(date(2018, 1, 1), 400)
    rows = frame([days[0], days[1], days[300], days[301], days[302]], [50.0, 50.0, 52.0, 70.0, 95.0])
    assert jumps_of(rows, days) == [(days[300], "relisted")]


def test_neutral_factors_zero_the_day_and_keep_the_rest():
    days = days_from(date(2010, 6, 1), 5)
    rows = frame(days, [50.4, 50.4, 240.5, 250.0, 25.0])
    jumps = q.find_jumps(rows, q.sessions_of(pl.Series(days)), LIMITS)
    neutral = q.neutral_factors(jumps)
    assert neutral["date"].to_list() == [days[2], days[4]]
    fixed = rows.join_asof(neutral, on="date", by="symbol", check_sortedness=False).with_columns(
        pl.col("close") * pl.col("neutral").fill_null(1.0)
    )
    returns = fixed["close"].pct_change().to_list()[1:]
    assert returns == pytest.approx([0.0, 0.0, 250.0 / 240.5 - 1, 0.0], abs=1e-12)
    text = q.describe(jumps.to_dicts()[0])
    assert "2010-06-03" in text and "+377.2%" in text


def test_rows_before_the_first_official_quote_are_dropped():
    days = days_from(date(2025, 11, 25), 4)
    rows = frame(days, [10.0, 11.0, 12.0, 13.0]).with_columns(
        pl.Series("source", ["finmind", "finmind", "twse", "finmind"])
    )
    assert q.listed_rows(rows)["date"].to_list() == days[2:]
    unofficial = rows.with_columns(pl.lit("finmind").alias("source"))
    assert q.listed_rows(unofficial).height == 4


@pytest.mark.parametrize(("symbol", "common"), [("2330", True), ("9103", False), ("0050", False), ("2881A", False)])
def test_only_common_stocks_are_checked(symbol, common):
    assert q.is_common_code(symbol) is common


def test_empty_input():
    empty = frame([], [])
    assert q.find_jumps(empty, q.sessions_of(pl.Series([], dtype=pl.Date)), LIMITS).schema == pl.Schema(q.JUMP_SCHEMA)
