"""除權息工作：同日合併、查詢區間與端點起點、寫入冪等與 changed_symbols（MockTransport，離線）。"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import httpx
import polars as pl
import pytest

from kstock.adapters.official import OfficialClient
from kstock.ingest.corporate import corporate, coverage_gaps, fetch_events, merge_same_day
from kstock.ingest.job import JobContext
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import UpstreamSchemaChanged

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "http"
# URL 最後一段 → 樣本資料夾
FOLDERS = {
    "TWT49U": "twse/twt49u", "TWTAUU": "twse/twtauu", "TWTB8U": "twse/twtb8u", "TWTCAU": "twse/twtcau",
    "exDailyQ": "tpex/ex_daily_q", "revivt": "tpex/revivt", "pvChgRslt": "tpex/pv_chg_rslt",
    "etfSplitRslt": "tpex/etf_split_rslt", "etfRvsRslt": "tpex/etf_rvs_rslt",
}


class Upstream:
    """依請求年度回放錄製樣本；沒有樣本的端點年度回「沒有事件」。`patch` 可改寫回應。"""

    def __init__(self, patch=None) -> None:
        self.requests: list[tuple[str, dict]] = []
        self.patch = patch

    def __call__(self, request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        params = dict(request.url.params)
        self.requests.append((name, params))
        path = ROOT / FOLDERS[name] / f"{params['startDate'][:4]}.json"
        if path.exists():
            payload = json.loads(path.read_text(encoding="utf-8"))
        elif FOLDERS[name].startswith("twse"):
            payload = {"stat": "很抱歉，沒有符合條件的資料!"}
        else:
            sample = json.loads((ROOT / FOLDERS[name] / "2026.json").read_text(encoding="utf-8"))
            payload = {"stat": "ok", "tables": [{"fields": sample["tables"][0]["fields"], "data": []}]}
        if self.patch:
            payload = self.patch(name, payload)
        return httpx.Response(200, json=payload)


def official_for(upstream: Upstream) -> OfficialClient:
    client = httpx.Client(transport=httpx.MockTransport(upstream), timeout=5.0)
    return OfficialClient(client, min_interval_s=0)


def context(store, settings, upstream: Upstream) -> JobContext:
    return JobContext(date(2026, 12, 22), "run-1", settings, store, official_for(upstream))


def frame(*rows: tuple) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=TABLE_DTYPES["adj_event"], orient="row")


D = date(2026, 7, 1)


def merged(*rows: tuple) -> dict:
    out = merge_same_day(frame(*rows))
    assert out.height == 1
    return out.row(0, named=True)


# ---------------------------------------------------------------- 同日合併


def test_merge_cash_and_stock_rows_multiplies_ratios():
    """現金與股票分列、同一前收：(100-3)/100 × 1/1.1 ＝ (100-3)/1.1/100。"""
    row = merged(
        ("2330", D, 100.0, 97.0, "cash_dividend", "twse"),
        ("2330", D, 100.0, 100 / 1.1, "stock_dividend", "twse"),
    )
    assert row["kind"] == "cash_and_stock"
    assert row["prev_close"] == 100.0
    assert row["ref_price"] == pytest.approx(97 / 1.1, rel=1e-12)


def test_merge_reduction_with_dividend_keeps_halt_close():
    """除權息與減資同日：前收取停牌前收盤（減資列），比例連乘；鏈式（前收＝上一步參考價）結果相同。"""
    for dividend in ((10.0, 9.8), (16.0, 15.68)):
        row = merged(
            ("2323", D, *dividend, "cash_dividend", "twse"),
            ("2323", D, 10.0, 16.0, "capital_reduction", "twse"),
        )
        assert row["kind"] == "capital_reduction"
        assert row["prev_close"] == 10.0
        assert row["ref_price"] == pytest.approx(15.68, rel=1e-12)


def test_merge_split_beats_dividend_and_reduction_beats_split():
    div = ("8932", D, 100.0, 99.0, "cash_dividend", "tpex")
    split = ("8932", D, 100.0, 50.0, "split", "tpex")
    reduction = ("8932", D, 100.0, 200.0, "capital_reduction", "tpex")
    assert merged(div, split)["kind"] == "split"
    assert merged(split, reduction, div)["kind"] == "capital_reduction"
    assert merged(split, reduction, div)["ref_price"] == pytest.approx(99.0)


def test_merge_drops_identical_duplicate_and_mixed_kind_is_other():
    cash = ("1101", D, 40.0, 39.0, "cash_dividend", "twse")
    assert merged(cash, cash) == dict(zip(TABLE_DTYPES["adj_event"], cash))  # 重複列舉不重複計算
    assert merged(cash, ("1101", D, 40.0, 38.0, "other", "twse"))["kind"] == "other"


def test_merge_keeps_other_rows_and_sorts():
    out = merge_same_day(
        frame(
            ("2330", D, 100.0, 97.0, "cash_dividend", "twse"),
            ("1101", date(2026, 8, 1), 40.0, 39.0, "cash_dividend", "twse"),
            ("1101", D, 40.0, 39.0, "cash_dividend", "twse"),
        )
    )
    assert out.select("symbol", "ex_date").rows() == [("1101", D), ("1101", date(2026, 8, 1)), ("2330", D)]
    assert merge_same_day(frame()).schema == pl.Schema(TABLE_DTYPES["adj_event"])


# ---------------------------------------------------------------- fetch_events 與查詢區間


def test_fetch_events_covers_all_endpoints():
    upstream = Upstream()
    events = fetch_events(official_for(upstream), date(2026, 1, 1), date(2026, 12, 31))
    assert sorted(name for name, _ in upstream.requests) == sorted(FOLDERS)  # 9 個端點各一次
    assert events.schema == pl.Schema(TABLE_DTYPES["adj_event"])
    assert events.select("symbol", "ex_date").is_duplicated().sum() == 0
    assert set(events["kind"]) == {
        "cash_dividend", "stock_dividend", "cash_and_stock", "capital_reduction", "split", "other"
    }
    assert set(events["source"]) == {"twse", "tpex"}


def test_fetch_events_clips_to_endpoint_start_and_reports_gap(caplog):
    upstream = Upstream()
    with caplog.at_level(logging.WARNING, logger="kstock.ingest"):
        events = fetch_events(official_for(upstream), date(2008, 1, 1), date(2011, 12, 31))
    starts = {name: params["startDate"] for name, params in upstream.requests}
    assert starts["TWTAUU"] == "20110101"  # 早於起點會被官方拒絕
    assert "revivt" not in starts  # 整段早於 2013
    assert starts["exDailyQ"] == "2008/01/01"
    assert set(events["ex_date"].dt.year()) == {2008}
    gaps = coverage_gaps(date(2008, 1, 1), date(2011, 12, 31))
    assert len(gaps) == 2 and "TWTAUU" in gaps[0] and "revivt" in gaps[1]
    logged = [r.kstock_fields for r in caplog.records if r.kstock_fields["event"] == "coverage_gap"]
    assert len(logged) == 2
    assert coverage_gaps(date(2013, 1, 1), date(2026, 12, 31)) == []


def test_reduction_listed_twice_is_not_compounded(caplog):
    """同一減資事件重複公告（有無除權參考價各一列）：只算一次並記警告，不得把比例連乘。"""

    def twice(name: str, payload: dict) -> dict:
        if name == "TWTAUU":
            row = next(r for r in payload["data"] if r[1] == "6141")
            payload["data"].append([*row[:8], "30.00", *row[9:]])
        return payload

    with caplog.at_level(logging.WARNING, logger="kstock.ingest"):
        events = fetch_events(official_for(Upstream(twice)), date(2026, 1, 1), date(2026, 12, 31))
    assert events.filter(pl.col("symbol") == "6141").select("prev_close", "ref_price").rows() == [(26.75, 30.0)]
    assert [r.kstock_fields["event"] for r in caplog.records] == ["event_listed_twice"]


def test_fetch_events_rejects_reversed_range():
    with pytest.raises(ValueError):
        fetch_events(official_for(Upstream()), date(2026, 2, 1), date(2026, 1, 1))


def test_rows_outside_requested_range_raise():
    """端點忽略查詢參數、回傳別的區間時不得靜默收下。"""
    with pytest.raises(UpstreamSchemaChanged):
        fetch_events(official_for(Upstream()), date(2026, 1, 1), date(2026, 1, 31))


# ---------------------------------------------------------------- corporate 工作


def test_corporate_writes_events_idempotently(store, test_settings, caplog):
    upstream = Upstream()
    with caplog.at_level(logging.INFO, logger="kstock.audit"):
        first = corporate(context(store, test_settings, upstream))
    assert {p["startDate"][:4] for _, p in upstream.requests} == {"2026"}
    assert {p["endDate"].replace("/", "") for _, p in upstream.requests} == {"20261231"}
    stored = store.read_normalized("adj_event")
    assert first.rows == stored.height > 0
    assert first.detail["new_events"] == stored.height
    assert first.detail["updated_events"] == 0
    assert first.changed_symbols == frozenset(stored["symbol"])
    assert {"6141", "5274", "0053"} <= first.changed_symbols
    audit = [r.kstock_fields for r in caplog.records if r.name.startswith("kstock.audit")]
    assert [a["event"] for a in audit] == ["normalized_written"] and audit[0]["added"] == stored.height

    path = store.normalized_files("adj_event")[0]
    before = path.read_bytes()
    second = corporate(context(store, test_settings, Upstream()))
    assert (second.detail["new_events"], second.detail["updated_events"], second.changed_symbols) == (0, 0, frozenset())
    assert path.read_bytes() == before


def test_corporate_reports_only_changed_symbols(store, test_settings):
    corporate(context(store, test_settings, Upstream()))

    def revise(name: str, payload: dict) -> dict:
        if name == "TWTAUU":
            for row in payload["data"]:
                if row[1] == "6141":
                    row[4] = "33.70"
        return payload

    result = corporate(context(store, test_settings, Upstream(revise)))
    assert result.changed_symbols == {"6141"}
    assert (result.detail["new_events"], result.detail["updated_events"]) == (0, 1)
    assert store.read_normalized("adj_event", ["6141"])["ref_price"].to_list() == [33.70]


def test_corporate_writes_nothing_when_any_endpoint_fails(store, test_settings):
    def broken(name: str, payload: dict) -> dict:
        return {"stat": "系統維護中"} if name == "etfRvsRslt" else payload

    with pytest.raises(UpstreamSchemaChanged):
        corporate(context(store, test_settings, Upstream(broken)))
    assert store.normalized_files("adj_event") == []


def test_event_that_disappears_upstream_is_kept_and_reported(store, test_settings, caplog):
    """官方改期或撤銷：不擅自刪正本，但必須看得到（否則同一次除息會被算兩次）。"""
    corporate(context(store, test_settings, Upstream()))

    def withdraw(name: str, payload: dict) -> dict:
        if name == "TWTAUU":
            payload["data"] = [row for row in payload["data"] if row[1] != "6141"]
        return payload

    with caplog.at_level(logging.WARNING, logger="kstock.ingest"):
        result = corporate(context(store, test_settings, Upstream(withdraw)))
    assert result.detail["missing_upstream"] == 1
    assert store.read_normalized("adj_event", ["6141"]).height == 1
    [record] = [r for r in caplog.records if r.kstock_fields["event"] == "event_missing_upstream"]
    assert record.levelname == "WARNING" and "6141" in str(record.kstock_fields)
