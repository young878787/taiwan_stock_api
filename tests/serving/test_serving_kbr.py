"""KBR1 正式寫入器／解碼器：對 contracts/fixtures/kbr/ 位元組互測（設計文件 §6.2）。"""

from __future__ import annotations

import json
import math
import struct
from datetime import date

import polars as pl
import pytest

from kstock.serving import KbrError, decode_kbr1, encode_kbr1
from serving_support import CONTRACTS

KBR = CONTRACTS / "fixtures" / "kbr"
CASES = json.loads((KBR / "manifest.json").read_text(encoding="utf-8"))["cases"]
VALID = [c for c in CASES if c["valid"]]
INVALID = [c for c in CASES if not c["valid"]]
FIELDS = ("date", "open", "high", "low", "close", "volume_shares", "turnover_twd")


def _columns(**override) -> dict:
    base = {
        "date": ["2026-12-17", "2026-12-18"],
        "open": [10.0, 10.5],
        "high": [10.0, 10.5],
        "low": [10.0, 10.5],
        "close": [10.0, 10.5],
        "volume_shares": [1.0, 2.0],
        "turnover_twd": [3.0, 4.0],
    }
    return {**base, **override}


@pytest.mark.parametrize("case", VALID, ids=lambda c: c["file"])
def test_encode_matches_fixture_bytes(case):
    assert encode_kbr1(case["columns"]) == (KBR / case["file"]).read_bytes()


@pytest.mark.parametrize("case", VALID, ids=lambda c: c["file"])
def test_decode_matches_fixture_values(case):
    frame = decode_kbr1((KBR / case["file"]).read_bytes())
    assert tuple(frame.columns) == FIELDS
    assert frame.height == case["n"]
    got = frame.with_columns(pl.col("date").dt.strftime("%Y-%m-%d")).to_dict(as_series=False)
    assert got == case["columns"]


@pytest.mark.parametrize("case", INVALID, ids=lambda c: c["file"])
def test_decode_error_codes(case):
    with pytest.raises(KbrError) as info:
        decode_kbr1((KBR / case["file"]).read_bytes())
    assert info.value.code == case["error"]


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"close": [10.0, 10.005]}, "not_cent"),
        ({"open": [float("nan"), 10.0]}, "not_cent"),
        ({"high": [21474836.48, 10.0]}, "range"),
        ({"low": [-21474836.48, 10.0]}, "range"),
        ({"low": [float("inf"), 10.0]}, "range"),
        ({"date": ["2026-12-18", "2026-12-18"]}, "order"),
        ({"date": ["2026-12-18", "2026-12-17"]}, "order"),
        ({"close": [10.0]}, "shape"),
        # 多重違規時依欄序回報（open 先於 close），欄內取最早的列
        ({"open": [10.0, 3e8], "close": [10.005, 10.0]}, "range"),
    ],
)
def test_encode_error_codes(override, code):
    with pytest.raises(KbrError) as info:
        encode_kbr1(_columns(**override))
    assert info.value.code == code


def test_encode_accepts_dataframe_with_native_types():
    frame = pl.DataFrame(_columns()).with_columns(
        pl.col("date").str.to_date("%Y-%m-%d"), pl.col("volume_shares").cast(pl.Int64)
    )
    assert encode_kbr1(frame) == encode_kbr1(_columns())


def test_float_missing_is_canonical_nan_even_for_negative_nan_input():
    negative_nan = struct.unpack("<d", struct.pack("<Q", 0xFFF8000000000000))[0]
    data = encode_kbr1(_columns(volume_shares=[negative_nan, None], turnover_twd=[math.nan, None]))
    assert data[-32:] == struct.pack("<d", math.nan) * 4


def test_roundtrip_keeps_dates_before_and_after_epoch():
    columns = _columns(date=[date(1969, 12, 31), date(2026, 12, 18)])
    assert decode_kbr1(encode_kbr1(columns))["date"].to_list() == columns["date"]
