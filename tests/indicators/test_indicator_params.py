"""指標目錄讀取、參數驗證、暖機運算式與輸入檢查。"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest

from kstock import indicators
from kstock.indicators import IndicatorInputError, IndicatorParamError

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
IDS = [spec["id"] for spec in json.loads((CONTRACTS / "indicators.json").read_text(encoding="utf-8"))["indicators"]]


def _bars(n: int = 40) -> pl.DataFrame:
    close = [100.0 + (i % 7) - (i % 3) for i in range(n)]
    return pl.DataFrame(
        {
            "open": close,
            "high": [c + 1 for c in close],
            "low": [c - 1 for c in close],
            "close": close,
            "volume_shares": [1000 * (i + 1) for i in range(n)],
        }
    )


def _catalog_dir(tmp_path: Path, **sma_overrides) -> Path:
    """複製一份目錄到暫存資料夾，並覆寫 sma 的欄位。"""
    doc = indicators.catalog()
    next(s for s in doc["indicators"] if s["id"] == "sma").update(sma_overrides)
    (tmp_path / "indicators.json").write_text(json.dumps(doc), encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------- 目錄


def test_catalog_returns_contract_file_content():
    assert indicators.catalog() == json.loads((CONTRACTS / "indicators.json").read_text(encoding="utf-8"))


def test_catalog_returns_independent_copies():
    indicators.catalog()["indicators"].clear()
    assert [s["id"] for s in indicators.catalog()["indicators"]] == IDS


def test_catalog_directory_is_injectable(tmp_path):
    directory = _catalog_dir(tmp_path, params=[{"name": "n", "type": "integer", "default": 3, "min": 1, "max": 5},
                                               {"name": "source", "type": "enum", "default": "open",
                                                "values": ["open"]}])
    assert indicators.validate_params("sma", contracts_dir=directory) == {"n": 3, "source": "open"}
    assert indicators.warmup("sma", contracts_dir=directory) == 2
    assert indicators.compute("sma", _bars(4), contracts_dir=directory)["value"].null_count() == 2
    with pytest.raises(IndicatorParamError):
        indicators.compute("sma", _bars(4), {"n": 6}, contracts_dir=directory)


# ---------------------------------------------------------------- 參數


def test_defaults_fill_missing_params():
    assert indicators.validate_params("macd") == {"fast": 12, "slow": 26, "signal": 9, "source": "close"}
    assert indicators.validate_params("macd", {"fast": 5}) == {"fast": 5, "slow": 26, "signal": 9, "source": "close"}


def test_number_param_accepts_int_and_normalizes_to_float():
    params = indicators.validate_params("boll", {"k": 3})
    assert params["k"] == 3.0 and type(params["k"]) is float


@pytest.mark.parametrize(
    ("indicator", "params", "field"),
    [
        ("nope", {}, "id"),
        ("sma", [("n", 3)], "params"),
        ("sma", {"period": 3}, "period"),
        ("sma", {"n": 0}, "n"),
        ("sma", {"n": 501}, "n"),
        ("sma", {"n": True}, "n"),
        ("sma", {"n": 5.0}, "n"),
        ("sma", {"n": "5"}, "n"),
        ("sma", {"n": None}, "n"),
        ("sma", {"source": "volume_shares"}, "source"),
        ("sma", {"source": 1}, "source"),
        ("boll", {"n": 1}, "n"),
        ("boll", {"k": 0.09}, "k"),
        ("boll", {"k": 10.5}, "k"),
        ("boll", {"k": True}, "k"),
        ("boll", {"k": "2"}, "k"),
        ("boll", {"k": float("nan")}, "k"),
        ("boll", {"k": float("inf")}, "k"),
        ("boll", {"k": 10**400}, "k"),
        ("macd", {"fast": 26}, "fast"),
        ("macd", {"fast": 10, "slow": 5}, "fast"),
        ("atr", {"smooth": "ema"}, "smooth"),
        ("obv", {"n": 5}, "n"),
    ],
)
def test_invalid_params_raise_with_field(indicator, params, field):
    for call in (
        lambda: indicators.validate_params(indicator, params),
        lambda: indicators.warmup(indicator, params),
        lambda: indicators.compute(indicator, _bars(), params),
    ):
        with pytest.raises(IndicatorParamError) as exc:
            call()
        assert exc.value.field == field
        assert field in str(exc.value)


# ---------------------------------------------------------------- 暖機


@pytest.mark.parametrize(
    ("indicator", "params", "expected"),
    [
        ("sma", None, {"value": 19}),
        ("rsi", None, {"value": 14}),
        ("macd", None, {"dif": 25, "signal": 33, "hist": 33}),
        ("vol_ma", {"short": 30, "long": 10}, {"ma_short": 29, "ma_long": 9}),
        ("kd", {"n": 1}, {"k": 0, "d": 0}),
        ("atr", None, {"value": 13}),
        ("dmi", None, {"plus_di": 14, "minus_di": 14, "adx": 27}),
        ("obv", None, {"value": 0}),
    ],
)
def test_warmup_follows_catalog_expression(indicator, params, expected):
    assert indicators.warmup_by_output(indicator, params) == expected
    assert indicators.warmup(indicator, params) == max(expected.values())


@pytest.mark.parametrize(
    "expression",
    ["__import__('os').getcwd()", "n.__class__", "n*n", "n**9", "m-1", "source-1", "n-1.5", "-n", ""],
)
def test_warmup_expression_is_not_arbitrary_code(tmp_path, expression):
    directory = _catalog_dir(tmp_path, warmup={"value": expression})
    with pytest.raises(ValueError, match="目錄運算式"):
        indicators.warmup("sma", contracts_dir=directory)


@pytest.mark.parametrize("constraint", ["print(1)", "n < 5 < 9", "n == 3", "n"])
def test_constraint_expression_is_not_arbitrary_code(tmp_path, constraint):
    directory = _catalog_dir(tmp_path, constraints=[constraint])
    with pytest.raises(ValueError, match="目錄運算式"):
        indicators.validate_params("sma", contracts_dir=directory)


# ---------------------------------------------------------------- 輸入


def _with_value(column: str, value) -> pl.DataFrame:
    bars = _bars()
    values = bars[column].cast(pl.Float64).to_list()
    values[7] = value
    return bars.with_columns(pl.Series(column, values, dtype=pl.Float64))


@pytest.mark.parametrize("bad", [None, float("nan"), float("inf")], ids=["null", "nan", "inf"])
@pytest.mark.parametrize(
    ("indicator", "column"),
    [("sma", "close"), ("kd", "high"), ("kd", "low"), ("kd", "close"), ("vol_ma", "volume_shares")],
)
def test_missing_input_value_raises(indicator, column, bad):
    with pytest.raises(IndicatorInputError, match=column):
        indicators.compute(indicator, _with_value(column, bad))


@pytest.mark.parametrize("indicator", IDS)
def test_missing_column_raises(indicator):
    needed = {"kd": "high", "vol_ma": "volume_shares"}.get(indicator, "close")
    with pytest.raises(IndicatorInputError, match=needed):
        indicators.compute(indicator, _bars().drop(needed))


def test_non_numeric_column_raises():
    with pytest.raises(IndicatorInputError, match="close"):
        indicators.compute("sma", _bars().with_columns(pl.col("close").cast(pl.String)))


def test_non_dataframe_input_raises():
    with pytest.raises(IndicatorInputError):
        indicators.compute("sma", {"close": [1.0, 2.0]})


def test_unused_columns_are_ignored_even_with_nulls():
    bars = _bars().with_columns(pl.lit(None, dtype=pl.Float64).alias("turnover_twd"))
    assert indicators.compute("sma", bars, {"n": 3}).height == bars.height


def test_source_param_selects_column():
    bars = _bars(5)
    assert indicators.compute("sma", bars, {"n": 1, "source": "high"})["value"].to_list() == bars["high"].to_list()


@pytest.mark.parametrize("indicator", IDS)
def test_empty_input_returns_empty_outputs(indicator):
    out = indicators.compute(indicator, _bars().clear())
    spec = next(s for s in indicators.catalog()["indicators"] if s["id"] == indicator)
    assert out.height == 0
    assert out.columns == [o["name"] for o in spec["outputs"]]


def test_input_frame_is_not_modified():
    bars = _bars()
    before = bars.clone()
    indicators.compute("macd", bars)
    assert bars.equals(before)
