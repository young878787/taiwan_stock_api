"""後端指標對黃金樣本（contracts/fixtures/indicators/）的比對與目錄一致性。"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest

from kstock import indicators

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
FIXTURE_FILES = sorted((CONTRACTS / "fixtures" / "indicators").glob("*.json"))
CATALOG = json.loads((CONTRACTS / "indicators.json").read_text(encoding="utf-8"))
TOLERANCE = CATALOG["tolerance"]["abs_or_rel"]


def _cases():
    for path in FIXTURE_FILES:
        fixture = json.loads(path.read_text(encoding="utf-8"))
        for res in fixture["results"]:
            params = ",".join(f"{k}={v}" for k, v in res["params"].items())
            yield pytest.param(fixture["bars"], res, id=f"{path.stem}-{res['indicator']}({params})")


def test_fixtures_cover_every_catalog_indicator():
    assert len(FIXTURE_FILES) >= 3
    covered = {param.values[1]["indicator"] for param in _cases()}
    assert covered == {spec["id"] for spec in CATALOG["indicators"]}


@pytest.mark.parametrize(("bars", "expected"), list(_cases()))
def test_compute_matches_golden_fixture(bars, expected):
    frame = pl.DataFrame(bars)
    out = indicators.compute(expected["indicator"], frame, expected["params"])

    assert out.columns == list(expected["outputs"])
    assert out.height == frame.height
    for name, values in expected["outputs"].items():
        assert out[name].dtype == pl.Float64
        for i, (actual, want) in enumerate(zip(out[name].to_list(), values, strict=True)):
            if want is None:
                assert actual is None, f"{name}[{i}] 應為 null，得到 {actual}"
            else:
                assert actual is not None, f"{name}[{i}] 應為 {want}，得到 null"
                assert abs(actual - want) <= TOLERANCE * max(1.0, abs(want)), f"{name}[{i}]: {actual} != {want}"
