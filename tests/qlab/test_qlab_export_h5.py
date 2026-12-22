"""`export-h5` 的官方事件復權、舊來源失敗處理，以及 `export-mcap100`。

手算案例：復權後事件日報酬必須等於「當日收盤 / 官方參考價 - 1」。
"""

from __future__ import annotations

import sys
from datetime import date
from types import ModuleType

import pandas as pd
import polars as pl
import pytest

from conftest import make_daily_bars
from kstock.adapters.finmind import FinMindAdapter
from kstock.config.settings import Settings
from kstock.models.schema import TABLE_DTYPES
from kstock.storage.parquet import ParquetStore
from qlab.__main__ import main
from qlab.dataset import export_h5, export_mcap

DATES = ["2024-07-01", "2024-07-02", "2024-07-03"]


@pytest.fixture
def settings(test_settings, monkeypatch) -> Settings:
    monkeypatch.setattr(export_h5, "kstock_settings", test_settings)
    monkeypatch.setattr(export_mcap, "kstock_settings", test_settings)
    monkeypatch.setattr(export_h5.time, "sleep", lambda _seconds: None)
    return test_settings


def _bars(settings: Settings, symbol: str, prices: list[float], dates: list[str] = DATES) -> None:
    ParquetStore(settings_=settings).write_normalized("daily", make_daily_bars(symbol, dates, prices))


def _events(settings: Settings, rows: list[tuple[str, date, float, float, str]]) -> None:
    frame = pl.DataFrame(
        [(*row, "twse") for row in rows], schema=TABLE_DTYPES["adj_event"], orient="row"
    )
    ParquetStore(settings_=settings).write_normalized("adj_event", frame)


def _export(tmp_path, **kwargs):
    return export_h5.export_daily_pv(output_dir=tmp_path / "full", debug_dir=tmp_path / "debug", **kwargs)


def _adj_returns(path, instrument: str) -> list[float]:
    frame = pd.read_hdf(path, key="data").xs(instrument, level="instrument")
    return (frame["$close"] * frame["$factor"]).pct_change().tolist()[1:]


def test_official_adjustment_matches_reference_price(settings, tmp_path):
    _bars(settings, "1101", [100.0, 96.0, 97.0])  # 除息 5 元：參考價 95
    _bars(settings, "2201", [10.0, 21.0, 21.0])  # 減資：參考價 20
    _bars(settings, "0050", [200.0, 51.0, 52.0])  # 1 拆 4：參考價 50
    _bars(settings, "9999", [30.0, 30.0, 33.0])  # 沒有事件
    ex = date(2024, 7, 2)
    _events(
        settings,
        [
            ("1101", ex, 100.0, 95.0, "cash_dividend"),
            ("2201", ex, 10.0, 20.0, "capital_reduction"),
            ("0050", ex, 200.0, 50.0, "split"),
        ],
    )
    full, debug = _export(tmp_path, debug_symbols=1)

    assert _adj_returns(full.path, "TSE1101")[0] == pytest.approx(96 / 95 - 1)
    assert _adj_returns(full.path, "TSE2201")[0] == pytest.approx(21 / 20 - 1)
    assert _adj_returns(full.path, "TSE0050")[0] == pytest.approx(51 / 50 - 1)
    assert _adj_returns(full.path, "TSE9999") == pytest.approx([0.0, 0.1])
    # 向後復權：最早價＝真實價
    frame = pd.read_hdf(full.path, key="data")
    assert frame.xs(pd.Timestamp(DATES[0]), level="datetime")["$factor"].tolist() == [1.0] * 4
    assert frame.xs("TSE2201", level="instrument")["$factor"].tolist() == pytest.approx([1.0, 0.5, 0.5])
    assert full.n_adjusted == 3 and full.failed == ()
    # debug 版是正式版的子集，因子一致
    assert debug.n_symbols == 1
    pd.testing.assert_frame_equal(
        pd.read_hdf(debug.path, key="data"), frame[frame.index.get_level_values("instrument") == "TSE0050"]
    )
    readme = (full.path.parent / "README.md").read_text(encoding="utf-8")
    assert export_h5.read_adjust_note(full.path).startswith("official")
    assert "yfinance" not in readme


def test_official_without_events_fails_and_writes_nothing(settings, tmp_path):
    _bars(settings, "2330", [590.0, 598.0, 601.0])
    with pytest.raises(export_h5.AdjustCoverageError, match="adj_event 是空的"):
        _export(tmp_path)
    assert not (tmp_path / "full").exists() and not (tmp_path / "debug").exists()


@pytest.mark.parametrize(
    ("event_days", "message"),
    [
        ([date(2023, 7, 1), date(2024, 7, 2)], "起點不足"),
        ([date(2020, 1, 10), date(2024, 7, 2)], "缺 2021、2022、2023 年"),
        ([date(2020, 1, 10), date(2021, 7, 1), date(2022, 7, 1), date(2023, 7, 1)], "迄點不足"),
    ],
)
def test_official_rejects_partial_event_coverage(settings, tmp_path, event_days, message):
    _bars(settings, "2330", [500.0, 510.0], ["2020-01-02", "2024-07-02"])
    _events(settings, [("2330", day, 100.0, 95.0, "cash_dividend") for day in event_days])
    with pytest.raises(export_h5.AdjustCoverageError, match=message):
        _export(tmp_path)
    assert not (tmp_path / "full").exists()


def test_readme_lists_periods_official_source_cannot_query(settings, tmp_path):
    _bars(settings, "2330", [100.0, 101.0], ["2010-01-04", "2010-01-05"])
    _events(settings, [("2330", date(2010, 1, 5), 100.0, 99.0, "cash_dividend")])
    full, _debug = _export(tmp_path)
    note = export_h5.read_adjust_note(full.path)
    assert "2011-01-01 以前查不到" in note  # 上市減資
    assert "2013-01-01 以前查不到" in note  # 上櫃減資


def _many_symbols(settings: Settings, count: int) -> None:
    frames = [make_daily_bars(f"{1000 + i}", DATES[:2], [10.0, 10.0]) for i in range(count)]
    ParquetStore(settings_=settings).write_normalized("daily", pl.concat(frames))


def _failing_finmind(monkeypatch, bad: set[str]) -> None:
    def fetch_rows(self, dataset, data_id, start_date):
        if data_id in bad:
            raise RuntimeError("402 too many requests")
        return []

    monkeypatch.setattr(FinMindAdapter, "fetch_rows", fetch_rows)


def test_finmind_failures_above_one_percent_abort(settings, tmp_path, monkeypatch):
    _many_symbols(settings, 2)
    _failing_finmind(monkeypatch, {"1001"})
    with pytest.raises(RuntimeError, match="抓取失敗 1/2 檔.*TSE1001"):
        _export(tmp_path, adjust_source="finmind")
    assert not (tmp_path / "full").exists()


def test_finmind_failures_within_one_percent_are_listed(settings, tmp_path, monkeypatch):
    _many_symbols(settings, 100)
    _failing_finmind(monkeypatch, {"1042"})
    full, _debug = _export(tmp_path, adjust_source="finmind")
    assert full.failed == ("TSE1042",)
    note = export_h5.read_adjust_note(full.path)
    assert note.startswith("finmind") and "TSE1042" in note and "減資" in note


def test_yfinance_empty_history_counts_as_failure(settings, tmp_path, monkeypatch):
    fake = ModuleType("yfinance")
    fake.Ticker = lambda _symbol: type("T", (), {"history": lambda self, **_kw: pd.DataFrame()})()
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    _many_symbols(settings, 2)
    with pytest.raises(RuntimeError, match="yfinance.*抓取失敗 2/2 檔"):
        _export(tmp_path, adjust_source="yfinance")


def test_no_adjust_is_recorded_in_readme(settings, tmp_path):
    _bars(settings, "2330", [590.0, 598.0, 601.0])
    full, _debug = _export(tmp_path, adjust=False)
    assert export_h5.read_adjust_note(full.path).startswith("未復權")
    assert set(pd.read_hdf(full.path, key="data")["$factor"]) == {1.0}


# ---- export-mcap100 ----

MONTHS = pd.to_datetime(["2024-01-31", "2024-02-01", "2024-02-29", "2024-03-01"])


def _source_h5(path, note: str | None = "official（測試）") -> None:
    index = pd.MultiIndex.from_product(
        [MONTHS, ["OTC0050", "TSE1101", "TSE2330", "TSE9999"]], names=["datetime", "instrument"]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame({c: 1.0 for c in export_h5.PRICE_COLUMNS}, index=index)
    frame.to_hdf(path, key="data")
    if note:
        (path.parent / "README.md").write_text(f"# x\n\n- 復權來源：{note}\n", encoding="utf-8")


def _members(rows: list[tuple[date, str]]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "snapshot_date": [day for day, _ in rows],
            "rank": list(range(1, len(rows) + 1)),
            "symbol": [symbol for _, symbol in rows],
            "market": ["TSE"] * len(rows),
            "close": [1.0] * len(rows),
            "shares_issued": [1] * len(rows),
            "market_cap_twd": [1.0] * len(rows),
        }
    )


MEMBERS = _members(
    [
        (date(2023, 12, 29), "1101"),
        (date(2024, 1, 31), "0050"),
        (date(2024, 1, 31), "8888"),  # 價格資料裡沒有
        (date(2024, 3, 1), "9999"),  # 最後一天盤後才公布 → 期間內沒有任何一天用得到
    ]
)


def _fake_membership(monkeypatch, frame: pl.DataFrame) -> list[tuple]:
    calls: list[tuple] = []
    module = ModuleType("kstock.universe.market_cap")

    def membership(store, start, end, *, top_n=100):
        calls.append((store, start, end, top_n))
        return frame

    module.membership = membership
    monkeypatch.setitem(sys.modules, "kstock.universe.market_cap", module)
    return calls


def test_export_mcap_slices_union_of_effective_snapshots(settings, tmp_path, monkeypatch, capsys):
    src = tmp_path / "src" / "daily_pv.h5"
    _source_h5(src)
    calls = _fake_membership(monkeypatch, MEMBERS)

    assert main(["export-mcap100", "--src", str(src), "--top", "2"]) == 0

    target = settings.data_dir / "qlab" / "factor_source_data_mcap2"
    out = pd.read_hdf(target / "daily_pv.h5", key="data")
    assert sorted(out.index.get_level_values("instrument").unique()) == ["OTC0050", "TSE1101"]
    assert len(out) == 8  # 聯集只是資料範圍：2 檔 × 全部 4 日
    _store, start, end, top_n = calls[0]
    assert (start, end, top_n) == (date(2024, 1, 30), date(2024, 3, 1), 2)

    saved = pl.read_csv(target / "membership.csv", schema_overrides={"symbol": pl.Utf8})
    assert saved["symbol"].to_list() == ["1101", "0050", "8888"]  # 前導零保留、只含用得到的快照

    readme = (target / "README.md").read_text(encoding="utf-8")
    assert "聯集只是資料範圍" in readme and "前視" in readme
    assert "8888" in readme
    assert export_h5.read_adjust_note(target / "daily_pv.h5") == "official（測試）"
    assert "8888" in capsys.readouterr().out


def test_export_mcap_warns_when_source_has_no_adjust_record(settings, tmp_path, monkeypatch):
    src = tmp_path / "src" / "daily_pv.h5"
    _source_h5(src, note=None)
    report = export_mcap.slice_market_cap(src=src, top_n=2, members=MEMBERS)
    assert "未記錄" in export_h5.read_adjust_note(report.path)


def test_export_mcap_without_any_snapshot_fails(settings, tmp_path):
    src = tmp_path / "src" / "daily_pv.h5"
    _source_h5(src)
    with pytest.raises(ValueError, match="快照"):
        export_mcap.slice_market_cap(src=src, top_n=2, members=_members([(date(2024, 3, 1), "1101")]))


@pytest.mark.parametrize("command", ["backtest", "exec-timing"])
@pytest.mark.parametrize("other", ["--top-symbols", "--pit-top-n"])
def test_mcap_top_n_is_exclusive(command, other, capsys):
    with pytest.raises(SystemExit) as exc:
        main([command, "--mcap-top-n", "100", other, "50"])
    assert exc.value.code == 2
    assert "--mcap-top-n" in capsys.readouterr().err
