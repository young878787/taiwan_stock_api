"""symbols.json：名稱／市場／產業／上下市日的來源與排除規則。"""

from __future__ import annotations

import logging
from datetime import date

import polars as pl
import pytest

from kstock.serving import load_meta, load_symbols, rebuild
from serving_support import api_validator, bars, instrument

TODAY = date(2026, 12, 18)
RECENT = [date(2026, 12, 17), date(2026, 12, 18)]
OLD = [date(2008, 1, 2), date(2012, 3, 1)]


@pytest.fixture
def manifests(store):
    folder = store.root / "universe" / "manifests"
    folder.mkdir(parents=True)
    (folder / "delisted_tw_20200101.csv").write_text("symbol,name,delist_date,source\n1111,舊版清單,2012-03-02,twse_terminated\n", encoding="utf-8")
    (folder / "delisted_tw_20260913.csv").write_text(
        "symbol,name,delist_date,source\n"
        "1111,下市公司,2012-03-02,twse_terminated\n"
        "2432,代碼重用,2008-05-05,twse_terminated\n"
        "3333,抽樣下市,,mi_index_sampling\n",
        encoding="utf-8",
    )
    (folder / "tw_seen_20260913.csv").write_text(
        "symbol,name,first_seen,last_seen,n_days\n4444,只在抽樣,2008-01-02,2026-09-01,225\n", encoding="utf-8"
    )
    (folder / "tw_seen_raw_20260913.csv").write_text("symbol,name,seen_date\n4444,原始抽樣,2008-01-02\n", encoding="utf-8")
    return folder


def listed(store, serve) -> dict[str, dict]:
    rebuild(store, serve, provisional_volume_date=None, today=TODAY)
    doc = load_symbols(serve)
    api_validator("symbol_list").validate(doc)
    return {s["symbol"]: s for s in doc["symbols"]}


def test_instrument_then_manifest_then_symbol(store, manifests, tmp_path):
    store.write_normalized(
        "daily",
        pl.concat(
            [
                bars("2330", RECENT),
                bars("5483", RECENT, market="OTC"),
                bars("1111", OLD),
                bars("2432", RECENT),
                bars("3333", OLD),
                bars("4444", RECENT),
                bars("5555", RECENT),
            ]
        ),
    )
    store.write_reference_table(
        "instrument",
        instrument(
            {"symbol": "2330", "name": "台積電", "industry": "半導體業", "list_date": date(1994, 9, 5)},
            {"symbol": "5483", "name": "中美晶", "market": "OTC", "industry": "半導體業"},
            {"symbol": "2432", "name": "倚天酷碁-創", "industry": "創新板股票"},
        ),
        ["symbol"],
    )
    rows = listed(store, tmp_path / "serve")
    assert rows["2330"] == {
        "symbol": "2330",
        "name": "台積電",
        "market": "TSE",
        "category": "stock",
        "industry": "半導體業",
        "list_date": "1994-09-05",
        "delist_date": None,
        "status": "active",
    }
    assert rows["5483"]["market"] == "OTC"
    assert (rows["1111"]["name"], rows["1111"]["status"], rows["1111"]["delist_date"]) == ("下市公司", "delisted", "2012-03-02")
    # 下市日早於資料最後日：代碼已被重用，現在這家仍在交易
    assert (rows["2432"]["status"], rows["2432"]["delist_date"]) == ("active", None)
    assert (rows["3333"]["name"], rows["3333"]["status"], rows["3333"]["delist_date"]) == ("抽樣下市", "delisted", None)
    assert (rows["4444"]["name"], rows["4444"]["industry"], rows["4444"]["status"]) == ("只在抽樣", None, "active")
    assert rows["5555"]["name"] == "5555"
    assert load_meta(tmp_path / "serve", "1111")["delist_date"] == "2012-03-02"


def test_codes_outside_contract_pattern_are_excluded_and_logged(store, tmp_path, caplog):
    store.write_normalized("daily", pl.concat([bars(s, RECENT) for s in ("2330", "TAIEX", "91160611", "00679B")]))
    with caplog.at_level(logging.INFO, logger="kstock.serving"):
        rows = listed(store, tmp_path / "serve")
    assert sorted(rows) == ["00679B", "2330"]
    assert load_meta(tmp_path / "serve", "TAIEX") is None
    [record] = [r for r in caplog.records if r.kstock_fields["event"] == "symbols_excluded"]
    assert sorted(record.kstock_fields["excluded"]) == ["91160611", "TAIEX"]


def test_works_without_instrument_and_manifests(store, tmp_path):
    store.write_normalized("daily", bars("2330", RECENT))
    rows = listed(store, tmp_path / "serve")
    assert (rows["2330"]["name"], rows["2330"]["market"], rows["2330"]["status"]) == ("2330", "TSE", "active")


@pytest.mark.parametrize(
    "content",
    [
        "symbol,name,source\n2330,別的名字,twse_terminated\n",
        "symbol,name,delist_date,source\n2330,別的名字,115/12/18,twse_terminated\n",
        "symbol,name,delist_date,source\n2330,多,2026-12-18,一,欄\n",
    ],
    ids=["missing_column", "bad_date", "ragged_row"],
)
def test_broken_delisting_manifest_does_not_abort(store, tmp_path, caplog, content):
    """清單只補名稱與下市日，壞掉時退回下一順位並留警告，不得讓整批建置中止。"""
    folder = store.root / "universe" / "manifests"
    folder.mkdir(parents=True)
    (folder / "delisted_tw_20260913.csv").write_text(content, encoding="utf-8")
    store.write_normalized("daily", bars("2330", RECENT))
    with caplog.at_level(logging.WARNING, logger="kstock.serving"):
        rows = listed(store, tmp_path / "serve")
    assert (rows["2330"]["name"], rows["2330"]["status"]) == ("2330", "active")
    assert "manifest_unreadable" in [r.kstock_fields["event"] for r in caplog.records]
