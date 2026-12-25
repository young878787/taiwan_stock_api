"""kstock.instruments CLI：三頁 ISIN 樣本 → 單檔 upsert，全程離線。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import polars as pl
import pytest

from kstock import instruments
from kstock.adapters.official import OfficialClient
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import NetworkError
from kstock.storage.market import MarketStore

PAGES = Path(__file__).resolve().parents[1] / "fixtures" / "http" / "twse" / "isin"
DAY = date(2026, 12, 25)


def _client(status: int = 200, swap: dict[str, bytes] | None = None) -> OfficialClient:
    def handler(request: httpx.Request) -> httpx.Response:
        mode = request.url.params["strMode"]
        return httpx.Response(status, content=(swap or {}).get(mode) or (PAGES / f"{mode}.html").read_bytes())

    return OfficialClient(httpx.Client(transport=httpx.MockTransport(handler), timeout=5), min_interval_s=0)


def test_run_instruments_is_idempotent_and_keeps_missing_symbols(store: MarketStore):
    gone = {"symbol": "2841", "name": "台開", "market": "TSE", "industry": "建材營造", "list_date": None,
            "delist_date": None, "status": "active", "snapshot_date": date(2022, 8, 1)}
    store.write_reference_table("instrument", pl.DataFrame([gone], schema=TABLE_DTYPES["instrument"]), ["symbol"])
    assert instruments.run_instruments(_client(), store, DAY) == 29
    before = store.states()
    assert instruments.run_instruments(_client(), store, DAY) == 29
    assert store.states() == before
    saved = store.read_normalized("instrument")
    assert saved.height == 30 and "2841" in saved["symbol"].to_list()
    assert saved.filter(pl.col("symbol") == "0050")["industry"].to_list() == ["ETF"]


def test_symbol_on_two_pages_takes_the_senior_market(store: MarketStore):
    """興櫃轉上櫃當天兩頁都有。"""
    emerging = (PAGES / "5.html").read_bytes().replace(b">1260", b">6488")
    assert instruments.run_instruments(_client(swap={"5": emerging}), store, DAY) == 28
    saved = store.read_normalized("instrument").filter(pl.col("symbol") == "6488")
    assert saved["market"].to_list() == ["OTC"]


def test_failed_page_writes_nothing(store: MarketStore):
    with pytest.raises(NetworkError):
        instruments.run_instruments(_client(status=503), store, DAY)
    assert not store.normalized_files("instrument")


@pytest.mark.parametrize(("status", "code"), [(200, 0), (503, 1)])
def test_main_reports_the_result(store: MarketStore, monkeypatch, capsys, status, code):
    monkeypatch.setattr(instruments, "OfficialClient", lambda: _client(status))
    monkeypatch.setattr(instruments, "MarketStore", lambda: store)
    assert instruments.main([]) == code
    out, err = capsys.readouterr()
    if code:
        assert "入庫失敗" in err and not out
    else:
        assert "29 列" in out and "TSE: 16 檔" in out and "EMG: 3 檔" in out
