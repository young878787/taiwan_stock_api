"""多檔行情：黃金樣本（與前端 quoteOf 共用）、跨分塊、缺檔與單檔壞掉的隔離。"""

from __future__ import annotations

import json
from datetime import date, timedelta

import polars as pl
import pytest
from serving_support import CONTRACTS, api_validator, bars

from kstock.models.schema import TABLE_DTYPES
from kstock.serving import latest_quotes, rebuild
from kstock.serving.layout import BARS_DIR
from kstock.serving.quotes import quote_of
from kstock.storage.parquet import ParquetStore

CASES = json.loads((CONTRACTS / "fixtures/quotes/daily_quotes.json").read_text(encoding="utf-8"))["cases"]


def _approx(expected: dict) -> dict:
    return {k: pytest.approx(v, rel=1e-12) if isinstance(v, float) else v for k, v in expected.items()}


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_quote_matches_golden_sample(case):
    columns = case["columns"]
    meta = {k: case[k] for k in ("adjust_events", "provisional_volume_date")}
    days = [date.fromisoformat(d) for d in columns["date"]]
    assert quote_of(days, columns["close"], columns["volume_shares"], meta) == _approx(case["expected"])


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_golden_sample_through_serving_files(case, tmp_path):
    """同一組樣本由正本建成服務層再讀回來，結果相同。"""
    columns, store = case["columns"], ParquetStore(root=tmp_path)
    days = [date.fromisoformat(d) for d in columns["date"]]
    daily = bars("2330", days, columns["close"]).with_columns(pl.Series("volume_shares", columns["volume_shares"], pl.Float64))
    store.write_normalized("daily", daily)
    events = [{"symbol": "2330", "source": "twse", **e, "ex_date": date.fromisoformat(e["ex_date"])} for e in case["adjust_events"]]
    if events:
        store.write_normalized("adj_event", pl.DataFrame(events, schema=TABLE_DTYPES["adj_event"]))
    provisional = case["provisional_volume_date"]
    rebuild(store, tmp_path / "serve", provisional_volume_date=provisional and date.fromisoformat(provisional), today=date(2026, 12, 22), workers=1)
    quotes, missing = latest_quotes(tmp_path / "serve", ["2330"])
    assert (quotes, missing) == ([{"symbol": "2330", **_approx(case["expected"])}], [])


@pytest.fixture
def served(tmp_path):
    """2330 的 tail 只有 3 列（年初），均量與基準要跨到 hist；2303 全在 hist（下市）。"""
    recent = [date(2024, 11, 1) + timedelta(days=i) for i in range(61)] + [date(2025, 1, d) for d in (2, 3, 6)]
    old = [date(2022, 1, 3) + timedelta(days=i) for i in range(40)]
    store = ParquetStore(root=tmp_path)
    store.write_normalized("daily", pl.concat([bars("2330", recent), bars("2303", old), bars("2317", recent)]))
    rebuild(store, tmp_path / "serve", provisional_volume_date=None, today=date(2026, 1, 7), workers=1)
    return tmp_path / "serve"


def test_window_spans_chunks_and_order_follows_request(served):
    quotes, missing = latest_quotes(served, ["2303", "9999", "2330"])
    assert missing == ["9999"]
    assert [(q["symbol"], q["date"]) for q in quotes] == [("2303", "2022-02-11"), ("2330", "2025-01-06")]
    assert quotes[1]["base"] == 162.0 and quotes[1]["change"] == 1.0
    assert quotes[1]["avg_volume_30d_shares"] == sum(1000 * i for i in range(34, 64)) / 30
    document = {"schema_version": 1, "data_version": "2025-01-06+00000000", "quotes": quotes, "missing": missing}
    assert list(api_validator("quotes").iter_errors(document)) == []


@pytest.mark.parametrize("damage", ["missing_chunk", "bad_chunk", "bad_meta"])
def test_one_damaged_symbol_does_not_fail_the_batch(served, damage):
    if damage == "bad_meta":
        (served / "meta" / "2317.json").write_text("{", encoding="utf-8")
    for path in (served / BARS_DIR).glob("2317.*.kbr"):
        if damage == "missing_chunk":
            path.unlink()
        elif damage == "bad_chunk":
            path.write_bytes(b"KBR1")
    quotes, missing = latest_quotes(served, ["2317", "2330"])
    assert [q["symbol"] for q in quotes] == ["2330"] and missing == ["2317"]


def test_rebuilt_data_is_not_served_from_cache(served, tmp_path):
    assert latest_quotes(served, ["2330"])[0][0]["close"] == 163.0
    store = ParquetStore(root=tmp_path)
    store.write_normalized("daily", bars("2330", [date(2025, 1, 7)], [170.0]))
    rebuild(store, served, provisional_volume_date=None, today=date(2026, 1, 8), workers=1)
    quote = latest_quotes(served, ["2330"])[0][0]
    assert (quote["date"], quote["close"], quote["change"]) == ("2025-01-07", 170.0, 7.0)
