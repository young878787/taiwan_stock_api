"""發行股數解析：上市 MI_QFIIS、上櫃 dailyQuotes（錄製樣本驅動）。"""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import pytest

from kstock.adapters import tpex, twse
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import UpstreamSchemaChanged

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http"
DAY = date(2026, 12, 21)


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _shares(frame) -> dict[str, int]:
    return dict(zip(frame["symbol"], frame["shares_issued"]))


@pytest.mark.parametrize(("day", "symbol"), [("20080102", "1101"), ("20120502", "2330"), ("20261221", "2330")])
def test_mi_qfiis_by_column_name_across_layouts(day, symbol):
    payload = _load(f"twse/mi_qfiis/{day}.json")
    trade_date = date(int(day[:4]), int(day[4:6]), int(day[6:]))
    frame = twse.parse_mi_qfiis(payload, trade_date)
    assert dict(frame.schema) == TABLE_DTYPES["issued_shares"]
    fields = payload["fields"]
    raw = next(r for r in payload["data"] if r[0] == symbol)
    assert _shares(frame)[symbol] == int(raw[fields.index("發行股數")].replace(",", ""))
    assert set(frame["market"]) == {"TSE"} and set(frame["source"]) == {"twse"}
    assert set(frame["date"]) == {trade_date}
    assert "0015" not in _shares(frame)  # 封閉式基金不在入庫宇宙


def test_mi_qfiis_closed_day_and_not_published_return_none():
    assert twse.parse_mi_qfiis(_load("twse/mi_qfiis/20260101.json"), date(2026, 1, 1)) is None
    assert twse.parse_mi_qfiis(_load("twse/mi_qfiis/20261222.json"), date(2026, 12, 22)) is None


def test_mi_qfiis_drops_non_positive_and_non_integer_rows_and_logs_count(caplog):
    payload = _load("twse/mi_qfiis/20261221.json")
    column = payload["fields"].index("發行股數")
    bad = {"2330": "0", "2317": "--", "1101": "1.5", "2303": "-5"}
    for row in payload["data"]:
        row[column] = bad.get(row[0], row[column])
    before = twse.parse_mi_qfiis(_load("twse/mi_qfiis/20261221.json"), DAY)
    with caplog.at_level("WARNING"):
        frame = twse.parse_mi_qfiis(payload, DAY)
    assert frame.height == before.height - 4 and not set(bad) & set(frame["symbol"])
    [record] = [r for r in caplog.records if "剔除" in r.getMessage()]
    assert "剔除 4 列" in record.getMessage()


def test_mi_qfiis_renamed_column_and_wrong_date_raise():
    payload = _load("twse/mi_qfiis/20261221.json")
    renamed = copy.deepcopy(payload)
    renamed["fields"][renamed["fields"].index("發行股數")] = "股數"
    with pytest.raises(UpstreamSchemaChanged):
        twse.parse_mi_qfiis(renamed, DAY)
    with pytest.raises(UpstreamSchemaChanged):
        twse.parse_mi_qfiis(payload, date(2026, 12, 18))


@pytest.mark.parametrize(
    ("name", "day", "symbol", "shares"),
    [("20070423", date(2007, 4, 23), "1333", 81_000_000), ("20261221", DAY, "3081", 101_869_004)],
)
def test_tpex_daily_quotes_shares(name, day, symbol, shares):
    frame = tpex.parse_issued_shares(_load(f"tpex/daily_quotes/{name}.json"), day)
    assert dict(frame.schema) == TABLE_DTYPES["issued_shares"]
    assert _shares(frame)[symbol] == shares
    assert set(frame["market"]) == {"OTC"} and set(frame["source"]) == {"tpex"}
    quotes = tpex.parse_daily_quotes(_load(f"tpex/daily_quotes/{name}.json"), day)
    assert set(frame["symbol"]) == set(quotes["symbol"])  # 同一套入庫宇宙（權證排除）


def test_tpex_empty_table_returns_none():
    assert tpex.parse_issued_shares(_load("tpex/daily_quotes/20261222.json"), date(2026, 12, 22)) is None
