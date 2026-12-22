"""四個模板：手算小序列、暖機期空手、參數限制、params_schema 與無前視。"""

from __future__ import annotations

import random

import polars as pl
import pytest
from backtest_support import REPO

from kstock.backtest import templates

CONTRACTS = REPO / "contracts"


def signals(template: str, close: list[float], params: dict) -> list[int]:
    series = pl.Series("close", close, dtype=pl.Float64)
    return templates.signals(template, series, params, contracts_dir=CONTRACTS)


# EMA(2)：種子 idx1=10.5，之後 11.5、11.17、9.72、8.57、9.52、11.84
# EMA(3)：種子 idx2=11，之後 11、10、9、9.5、11.25
_CLOSE = [10, 11, 12, 11, 9, 8, 10, 13]


def test_ema_cross_by_hand():
    assert signals("ema_cross", _CLOSE, {"fast": 2, "slow": 3}) == [0, 0, 1, 1, 0, 0, 1, 1]


# dif（idx2 起）= 0.5、0.167、-0.278、-0.426、0.025、0.592
# signal(2)（idx3 起）= 0.333、-0.074、-0.309、-0.086、0.366
@pytest.mark.parametrize(
    ("rule", "expected"),
    [("dif_above_signal", [0, 0, 0, 0, 0, 0, 1, 1]), ("dif_above_zero", [0, 0, 1, 1, 0, 0, 1, 1])],
)
def test_macd_cross_by_hand(rule, expected):
    assert signals("macd_cross", _CLOSE, {"fast": 2, "slow": 3, "signal": 2, "rule": rule}) == expected


def test_rsi_band_by_hand():
    # RSI(2) = [null, null, 0, 50, 75, 87.5, 43.75, 21.875]：idx3 上穿 30 進場、idx5 上穿 80 出場
    close = [10, 9, 8, 9, 10, 11, 10, 9]
    params = {"n": 2, "buy_below": 30, "sell_above": 80}
    assert signals("rsi_band", close, params) == [0, 0, 0, 1, 1, 0, 0, 0]


def test_rsi_band_needs_a_cross_not_just_a_level():
    # 一路上漲：RSI 第一個值就是 100，沒有「由下往上穿越」，不進場
    params = {"n": 2, "buy_below": 30, "sell_above": 80}
    assert signals("rsi_band", [10, 11, 12, 13, 14], params) == [0, 0, 0, 0, 0]


def test_rsi_band_holds_until_the_upper_cross():
    # 進場後 RSI 回落再跌破 buy_below 也不出場（出場只看上穿 sell_above）
    close = [10, 9, 8, 9, 8, 7, 6]
    params = {"n": 2, "buy_below": 30, "sell_above": 80}
    assert signals("rsi_band", close, params) == [0, 0, 0, 1, 1, 1, 1]


def test_breakout_by_hand():
    close = [10, 11, 12, 11, 13, 12, 12, 11, 10, 14]
    # idx4 突破前 3 根高 12；idx7 跌破前 2 根低 12（idx6 等於最低不出場）；idx9 再突破
    assert signals("breakout", close, {"entry_n": 3, "exit_n": 2}) == [0, 0, 0, 0, 1, 1, 1, 0, 0, 1]


def test_breakout_equal_high_is_not_a_breakout():
    assert signals("breakout", [10, 11, 11, 11], {"entry_n": 2, "exit_n": 2}) == [0, 0, 0, 0]


_PARAMS = {
    "ema_cross": {"fast": 3, "slow": 8},
    "macd_cross": {"fast": 3, "slow": 8, "signal": 4, "rule": "dif_above_signal"},
    "rsi_band": {"n": 4, "buy_below": 40, "sell_above": 60},
    "breakout": {"entry_n": 5, "exit_n": 3},
}


@pytest.mark.parametrize("template", sorted(_PARAMS))
def test_future_prices_do_not_change_past_signals(template):
    rng = random.Random(7)
    close = [100.0]
    for _ in range(199):
        close.append(round(close[-1] * (1 + rng.uniform(-0.06, 0.06)), 2))
    full = signals(template, close, _PARAMS[template])
    assert 0 < sum(full) < len(full), "樣本要有進有出，才測得到東西"
    for t in (30, 90, 150):
        altered = close[: t + 1] + [c * rng.uniform(0.2, 3.0) for c in close[t + 1 :]]
        assert signals(template, altered, _PARAMS[template])[: t + 1] == full[: t + 1]
        assert signals(template, close[: t + 1], _PARAMS[template]) == full[: t + 1]


@pytest.mark.parametrize("template", sorted(_PARAMS))
def test_too_short_series_stays_flat(template):
    assert signals(template, [10.0, 11.0], _PARAMS[template]) == [0, 0]


@pytest.mark.parametrize(
    ("template", "changes", "field"),
    [
        ("ema_cross", {"fast": 8}, "fast"),
        ("ema_cross", {"fast": 9}, "fast"),
        ("macd_cross", {"slow": 3}, "fast"),
        ("macd_cross", {"fast": 201, "slow": 300}, "fast"),  # 指標目錄上限 200
        ("rsi_band", {"n": 201}, "n"),
        ("rsi_band", {"buy_below": 60}, "buy_below"),
    ],
)
def test_invalid_params_name_the_field(template, changes, field):
    with pytest.raises(templates.ParamError) as caught:
        templates.check_params(template, {**_PARAMS[template], **changes}, contracts_dir=CONTRACTS)
    assert caught.value.field == field


@pytest.mark.parametrize("template", sorted(_PARAMS))
def test_params_schema_is_self_contained(template):
    schema = templates.TEMPLATES[template].params_schema(CONTRACTS)
    assert "$ref" not in str(schema)
    assert set(schema["required"]) == set(schema["properties"]) == set(_PARAMS[template])
    assert all("default" in p for p in schema["properties"].values())
    for name, prop in schema["properties"].items():
        if "enum" not in prop:
            assert "maximum" in prop or "exclusiveMaximum" in prop, name


def test_params_schema_carries_constraints_and_tighter_limits():
    macd = templates.TEMPLATES["macd_cross"].params_schema(CONTRACTS)
    assert macd["x-constraints"] == [["fast", "<", "slow"]]
    assert (macd["properties"]["fast"]["maximum"], macd["properties"]["slow"]["minimum"]) == (200, 2)
    assert templates.TEMPLATES["rsi_band"].params_schema(CONTRACTS)["x-constraints"] == [["buy_below", "<", "sell_above"]]
    assert "x-constraints" not in templates.TEMPLATES["breakout"].params_schema(CONTRACTS)


def test_registry_matches_the_contract_enum():
    assert sorted(templates.TEMPLATES) == sorted(_PARAMS)
