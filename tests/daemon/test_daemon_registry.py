"""正式工作表的接線：serving_rebuild 讀暫值狀態、個別標的失敗要讓工作失敗。"""

from __future__ import annotations

import polars as pl
import pytest
from daemon_support import MON, at, make_settings, write_calendar, write_daily

from kstock.daemon.registry import default_registry
from kstock.ingest.job import IngestState, JobContext
from kstock.obs import HolidayError, QualityGateFailed
from kstock.serving import load_meta
from kstock.storage.parquet import ParquetStore


@pytest.fixture
def ctx(tmp_path):
    settings = make_settings(tmp_path)
    write_daily(settings, MON)
    return JobContext(
        trade_date=MON,
        run_id="r-test-1",
        settings=settings,
        store=ParquetStore(settings_=settings),
        official=None,
        clock=lambda: at(MON, "14:35"),
    )


def test_serving_rebuild_marks_provisional_volume_until_final(ctx):
    job = default_registry(ctx.settings)["serving_rebuild"]
    [symbol] = ctx.store.read_normalized("daily")["symbol"].unique().to_list()
    IngestState().with_provisional(MON).save(ctx.settings)
    assert job(ctx).rows == 1
    assert load_meta(ctx.settings.serve_dir, symbol)["provisional_volume_date"] == MON.isoformat()
    IngestState.load(ctx.settings).with_final(MON).save(ctx.settings)
    job(ctx)
    assert load_meta(ctx.settings.serve_dir, symbol)["provisional_volume_date"] is None
    assert job(ctx).detail["skipped"] == 1


def test_serving_rebuild_fails_loudly_but_updates_other_symbols(ctx):
    daily = ctx.store.read_normalized("daily")
    bad = daily.with_columns(pl.lit("9999").alias("symbol"), (pl.col("close") + 0.001).alias("close"))
    ctx.store.write_normalized("daily", bad)
    with pytest.raises(QualityGateFailed, match="9999"):
        default_registry(ctx.settings)["serving_rebuild"](ctx)
    assert load_meta(ctx.settings.serve_dir, daily["symbol"][0]) is not None


def test_prices_on_holiday_stops_before_fetching_quotes(ctx):
    """`official=None`：只要真的去抓行情就會出錯；日曆已標休市時不該走到那一步。"""
    write_calendar(ctx.settings, {MON: False})
    with pytest.raises(HolidayError):
        default_registry(ctx.settings)["prices"](ctx)
