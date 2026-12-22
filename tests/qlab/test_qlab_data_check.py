"""`qlab verify-data`：正本 close 為 null 的列（官方無成交）是合法的，不算不符。"""

from __future__ import annotations

from datetime import date

import pandas as pd
import polars as pl
import pytest

from conftest import make_daily_bars
from kstock.config.settings import Settings
from kstock.models.schema import TABLE_DTYPES
from kstock.storage.parquet import ParquetStore
from qlab.dataset import data_check, export_h5

DATES = ["2024-01-02", "2024-01-03", "2024-01-04"]
PRICES = ("open", "high", "low", "close")


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Settings:
    settings = Settings(data_dir=tmp_path / "data")
    monkeypatch.setattr(data_check, "kstock_settings", settings)
    bars = make_daily_bars("2330", DATES, [590.0, 598.0, 601.0])
    blank = pl.when(pl.col("date") == pl.date(2024, 1, 3))
    bars = bars.with_columns(blank.then(None).otherwise(pl.col(c)).alias(c) for c in PRICES)
    ParquetStore(settings_=settings).write_normalized("daily", bars)
    return settings


def _h5(settings: Settings, close: list[float]) -> str:
    index = pd.MultiIndex.from_arrays(
        [pd.to_datetime(DATES), ["TSE2330"] * 3], names=["datetime", "instrument"]
    )
    frame = pd.DataFrame({"$close": close, "$volume": [1_000_000.0] * 3, "$factor": [1.0] * 3}, index=index)
    path = settings.data_dir / "daily_pv.h5"
    frame.to_hdf(path, key="data")
    return path


def _row(report: str, name: str) -> str:
    return next(line for line in report.splitlines() if name in line)


def test_null_close_in_both_is_excluded_and_counted(settings):
    report = data_check.verify_daily_pv(_h5(settings, [590.0, float("nan"), 601.0]))
    assert "結論：全部通過" in report
    assert "排除無成交列 1 列" in _row(report, "每列都能對應")
    assert "排除無成交列 1 列" in _row(report, "close 無 NaN/inf")


def test_price_in_h5_where_source_has_none_is_a_mismatch(settings):
    report = data_check.verify_daily_pv(_h5(settings, [590.0, 598.0, 601.0]))
    assert "❌" in _row(report, "$close ≡ parquet close")


def test_nan_in_h5_where_source_has_a_price_is_flagged(settings):
    report = data_check.verify_daily_pv(_h5(settings, [float("nan"), float("nan"), 601.0]))
    assert "❌" in _row(report, "close 無 NaN/inf")


def test_transfer_from_otc_to_tse_stays_one_instrument(settings):
    """官方列的 market 是當時市場：上櫃轉上市後，h5 與正本仍以最新市場別的單一鍵對應。"""
    store = ParquetStore(settings_=settings)
    early = make_daily_bars("2330", DATES[:1], [590.0]).with_columns(market=pl.lit("OTC"), source=pl.lit("tpex"))
    store.write_normalized("daily", early)
    assert store.read_normalized("daily")["market"].n_unique() == 2

    daily = data_check._load_parquet_daily()
    assert set(daily["market"]) == {"TSE"}
    pv = export_h5.to_daily_pv(daily, adjust=False)
    assert set(pv.index.get_level_values("instrument")) == {"TSE2330"}
    report = data_check.verify_daily_pv(_h5(settings, [590.0, float("nan"), 601.0]))
    assert "結論：全部通過" in report


def test_old_h5_with_outdated_market_label_still_matches_by_symbol(settings):
    """上市轉上櫃：舊 h5 標 TSE、正本最新是 OTC，同一代碼的列仍要對得上，並提示標的鍵會改變。"""
    store = ParquetStore(settings_=settings)
    late = make_daily_bars("2330", ["2024-01-05"], [605.0]).with_columns(market=pl.lit("OTC"), source=pl.lit("tpex"))
    store.write_normalized("daily", late)
    report = data_check.verify_daily_pv(_h5(settings, [590.0, float("nan"), 601.0]))
    assert "結論：全部通過" in report
    assert "市場別與正本最新值不同 1 檔" in _row(report, "h5 標的 ⊆ parquet")


def test_symbol_split_into_two_instruments_is_flagged(settings):
    path = _h5(settings, [590.0, float("nan"), 601.0])
    frame = pd.read_hdf(path, key="data")
    keys = ["OTC2330", "TSE2330", "TSE2330"]
    frame.index = pd.MultiIndex.from_arrays([pd.to_datetime(DATES), keys], names=["datetime", "instrument"])
    frame.to_hdf(path, key="data")
    assert "❌" in _row(data_check.verify_daily_pv(path), "每個代碼只有一個標的鍵")


# ---- 官方事件復權（README 記載復權來源 official 的 h5） ----


def _official_h5(settings, monkeypatch, tmp_path):
    """1 拆 4 ＋ 之後除息：因子 1 → 4 → 4.x，超出舊口徑「≤1」的值域。"""
    monkeypatch.setattr(export_h5, "kstock_settings", settings)
    store = ParquetStore(settings_=settings)
    store.write_normalized("daily", make_daily_bars("0050", DATES, [200.0, 51.0, 49.0]))
    events = [
        ("0050", date(2024, 1, 3), 200.0, 50.0, "split", "twse"),
        ("0050", date(2024, 1, 4), 51.0, 50.0, "cash_dividend", "twse"),
    ]
    store.write_normalized("adj_event", pl.DataFrame(events, schema=TABLE_DTYPES["adj_event"], orient="row"))
    full, _debug = export_h5.export_daily_pv(output_dir=tmp_path / "full", debug_dir=tmp_path / "debug")
    return full.path


def test_official_h5_is_checked_against_adj_event(settings, monkeypatch, tmp_path):
    path = _official_h5(settings, monkeypatch, tmp_path)
    report = data_check.verify_daily_pv(path)
    assert "✅ 不一致 0 列" in _row(report, "$factor ≡ 正本 adj_event")
    assert "孤立 1.0" not in report


def test_official_h5_with_tampered_factor_fails(settings, monkeypatch, tmp_path):
    path = _official_h5(settings, monkeypatch, tmp_path)
    frame = pd.read_hdf(path, key="data")
    frame.loc[(pd.Timestamp(DATES[2]), "TSE0050"), "$factor"] = 1.0
    frame.to_hdf(path, key="data")
    assert "❌ 不一致 1 列" in _row(data_check.verify_daily_pv(path), "$factor ≡ 正本 adj_event")
