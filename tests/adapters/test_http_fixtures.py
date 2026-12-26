"""WP-A0 錄製樣本（tests/fixtures/http/）的完整性檢查。

只驗樣本本身：可解析、manifest 與檔案互相對得上、不含憑證字樣、大小上限、
WP-A2 端到端測試需要的兩日完整表組與代表性代碼。解析邏輯由各 adapter 的測試負責。
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "http"
MAX_FILE_BYTES = 200 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
CREDENTIAL_RE = re.compile(rb"token|authorization|cookie", re.IGNORECASE)
MANIFEST_KEYS = {"file", "url", "fetched_at", "http_status", "original_rows", "kept_rows",
                 "trimmed", "trim_rule", "synthetic"}
PAIR_DAYS = ("20261218", "20261221")
# 停牌中的股票仍列在融資券表、但不在價量表：6141 減資停牌（12-21 恢復買賣）、6870 面額變更停牌
SUSPENDED_IN_MARGIN = {("mi_margn", "20261218"): {"6141"},
                       ("margin_balance", "20261218"): {"6870"},
                       ("margin_balance", "20261221"): {"6870"}}
PAIR_TABLES = {
    "twse": {"mi_index": "證券代號", "t86": "證券代號", "mi_margn": "代號"},
    "tpex": {"daily_quotes": "代號", "insti_daily": "代號", "margin_balance": "代號"},
}

FIXTURE_FILES = sorted(p for p in ROOT.rglob("*") if p.is_file() and p.name != "_manifest.json")
FIXTURE_DIRS = sorted({p.parent for p in FIXTURE_FILES})


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _manifest(directory: Path) -> dict[str, dict]:
    payload = json.loads((directory / "_manifest.json").read_text(encoding="utf-8"))
    return {entry["file"]: entry for entry in payload["files"]}


def _codes(source: str, endpoint: str, day: str, key: str) -> set[str]:
    payload = json.loads((ROOT / source / endpoint / f"{day}.json").read_text(encoding="utf-8"))
    tables = payload.get("tables") or [payload]
    return {str(row[0]).strip()
            for table in tables if (table.get("fields") or [None])[0] == key
            for row in table["data"]}


def test_fixtures_exist():
    assert FIXTURE_FILES, f"{ROOT} 沒有任何錄製樣本"


@pytest.mark.parametrize("path", FIXTURE_FILES, ids=_rel)
def test_fixture_parses(path: Path):
    raw = path.read_bytes()
    if path.suffix == ".json":
        assert json.loads(raw.decode("utf-8")) not in (None, "")
    elif path.suffix == ".csv":
        utf8 = path.parent.name == "t21sc03"  # 月營收；116 年 1 月是還沒有資料的月份，只有欄名列
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8" if utf8 else "cp950"))))
        assert len(rows) > 2 or (utf8 and "_116_1" in path.name)
    elif path.suffix == ".html":
        assert "<" in raw.decode("cp950" if path.parent.name in ("isin", "t21sc03") else "utf-8")
    else:
        pytest.fail(f"未知的樣本格式：{path.suffix}")


@pytest.mark.parametrize("directory", FIXTURE_DIRS, ids=_rel)
def test_manifest_covers_directory(directory: Path):
    entries = _manifest(directory)
    assert sorted(entries) == sorted(p.name for p in directory.iterdir() if p.name != "_manifest.json")
    for name, entry in entries.items():
        assert MANIFEST_KEYS <= set(entry), f"{name} 缺欄位 {MANIFEST_KEYS - set(entry)}"
        if not entry["synthetic"]:
            assert str(entry["url"]).startswith("https://"), name
            assert re.match(r"^\d{4}-\d{2}-\d{2}T", entry["fetched_at"]), name
        if entry["trimmed"]:
            assert entry["trim_rule"], name
        else:
            assert entry["kept_rows"] == entry["original_rows"], name


@pytest.mark.parametrize("path", FIXTURE_FILES, ids=_rel)
def test_kept_rows_match_manifest(path: Path):
    if path.suffix != ".json":
        return
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        actual = [len(payload)]
    elif "tables" in payload:
        actual = [len(table.get("data") or []) for table in payload["tables"]]
    else:
        actual = [len(payload["data"])] if "data" in payload else []
    assert _manifest(path.parent)[path.name]["kept_rows"] == actual


def test_no_credential_strings():
    hits = [_rel(p) for p in ROOT.rglob("*") if p.is_file() and CREDENTIAL_RE.search(p.read_bytes())]
    assert hits == []


def test_size_limits():
    sizes = {_rel(p): p.stat().st_size for p in ROOT.rglob("*") if p.is_file()}
    assert {name: size for name, size in sizes.items() if size > MAX_FILE_BYTES} == {}
    assert sum(sizes.values()) <= MAX_TOTAL_BYTES


@pytest.mark.parametrize("source", sorted(PAIR_TABLES))
def test_two_day_table_set(source: str):
    """兩個交易日的價量、法人、融資券齊備；法人與融資券代號都在當日價量表上（停牌股例外）。"""
    price_endpoint, *others = PAIR_TABLES[source]
    for day in PAIR_DAYS:
        prices = _codes(source, price_endpoint, day, PAIR_TABLES[source][price_endpoint])
        assert prices
        for endpoint in others:
            codes = _codes(source, endpoint, day, PAIR_TABLES[source][endpoint])
            assert codes, f"{endpoint} {day}"
            assert codes - prices == SUSPENDED_IN_MARGIN.get((endpoint, day), set()), f"{endpoint} {day}"


@pytest.mark.parametrize("source", sorted(PAIR_TABLES))
def test_two_days_keep_same_codes(source: str):
    """兩日裁切用同一組代號；差集只能是真實的上下市／停牌事件。"""
    expected = {"twse": ({"2314"}, {"6141"}), "tpex": (set(), set())}[source]
    endpoint = next(iter(PAIR_TABLES[source]))
    key = PAIR_TABLES[source][endpoint]
    first, second = (_codes(source, endpoint, day, key) for day in PAIR_DAYS)
    assert (first - second, second - first) == expected


def test_representative_codes_present():
    twse = _codes("twse", "mi_index", "20261221", "證券代號")
    tpex = _codes("tpex", "daily_quotes", "20261221", "代號")
    # 4 碼股、4～6 碼 ETF 與尾碼、特別股、TDR、受益證券、ETN
    assert {"2330", "2317", "1590", "0050", "00878", "006208", "00400A", "00710B", "00625K", "00631L",
            "00632R", "00635U", "2881A", "2887Z1", "9103", "910322", "01001T", "020000", "02001L"} <= twse
    assert {"6488", "8349A", "00679B", "00687C", "006201", "020001", "700019", "72572U"} <= tpex


def test_synthetic_block_page_is_marked():
    entry = _manifest(ROOT / "twse" / "blocked")["security_page_synthetic.html"]
    assert entry["synthetic"] is True
    assert entry["url"] is None
