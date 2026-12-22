"""`deploy/mark_closed.py`：臨時停市日寫進交易日曆。"""

import importlib.util
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from kstock.ingest.lock import collector_lock
from kstock.ingest.trading_calendar import calendar_says
from kstock.models.schema import TABLE_DTYPES
from kstock.storage.parquet import ParquetStore

TOOL = Path(__file__).resolve().parents[2] / "deploy" / "mark_closed.py"
DAY = date(2026, 12, 21)


@pytest.fixture
def tool(monkeypatch, test_settings):
    spec = importlib.util.spec_from_file_location("deploy_mark_closed", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "settings", test_settings)
    monkeypatch.setattr(module, "setup_logging", lambda settings_: None)
    return module


def _seed(store: ParquetStore) -> None:
    rows = [{"date": DAY, "is_trading_day": True, "market": m, "note": None, "source": "twse"} for m in ("TSE", "OTC")]
    store.write_normalized("calendar", pl.DataFrame(rows, schema=TABLE_DTYPES["calendar"]))


def test_marks_both_markets_closed_and_reopens(tool, store):
    _seed(store)

    assert tool.main([str(DAY), "--note", "颱風停市"]) == 0
    rows = store.read_normalized("calendar").filter(pl.col("date") == DAY)
    assert rows["is_trading_day"].to_list() == [False, False]
    assert set(rows["note"]) == {"颱風停市"}

    assert tool.main([str(DAY), "--open"]) == 0
    assert calendar_says(store, DAY) is True


def test_refuses_a_day_missing_from_the_calendar(tool, store):
    assert tool.main([str(DAY)]) == 1
    assert calendar_says(store, DAY) is None


def test_refuses_while_the_collector_holds_the_lock(tool, store, test_settings, capsys):
    _seed(store)

    with collector_lock(test_settings, wait=False):
        assert tool.main([str(DAY)]) == 1

    assert calendar_says(store, DAY) is True
    assert "先 sudo systemctl stop kstock-collector" in capsys.readouterr().out
