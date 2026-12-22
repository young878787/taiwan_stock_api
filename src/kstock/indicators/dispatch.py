"""指標代號 → 實作的分派與輸入檢查。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import polars as pl

from kstock.indicators import averages, oscillators, trend, volume
from kstock.indicators.errors import IndicatorInputError
from kstock.indicators.spec import indicator_spec, resolve_params

_IMPLEMENTATIONS = {
    "sma": averages.sma,
    "ema": averages.ema,
    "boll": averages.boll,
    "macd": oscillators.macd,
    "rsi": oscillators.rsi,
    "kd": oscillators.kd,
    "vol_ma": averages.vol_ma,
    "bias": oscillators.bias,
    "wr": oscillators.wr,
    "atr": trend.atr,
    "dmi": trend.dmi,
    "obv": volume.obv,
}


def compute(
    indicator_id: str,
    bars: pl.DataFrame,
    params: Mapping | None = None,
    *,
    contracts_dir: Path | None = None,
) -> pl.DataFrame:
    """計算單一指標。

    bars：**單一標的、依時間升冪**的 K 棒（Normalized Schema 欄名；呼叫端負責排序與篩選，
    並先剔除無價的 K 棒）。只檢查該指標用到的欄位。
    回傳：欄為目錄的 outputs（Float64）、列數與 bars 相同、暖機期為 null。
    """
    spec = indicator_spec(indicator_id, contracts_dir)
    values = resolve_params(spec, params)
    columns = [values["source"] if name == "source" else name for name in spec["inputs"]]
    outputs = _IMPLEMENTATIONS[indicator_id](_inputs(bars, columns), values)
    return pl.DataFrame({o["name"]: outputs[o["name"]] for o in spec["outputs"]})


def _inputs(bars: pl.DataFrame, columns: list[str]) -> dict[str, pl.Series]:
    if not isinstance(bars, pl.DataFrame):
        raise IndicatorInputError(f"bars 必須是 polars DataFrame，收到 {type(bars).__name__}")
    missing = [c for c in columns if c not in bars.columns]
    if missing:
        raise IndicatorInputError(f"缺少欄位 {missing}")
    result = {}
    for name in columns:
        series = bars[name]
        if not series.dtype.is_numeric():
            raise IndicatorInputError(f"{name} 必須是數值欄，收到 {series.dtype}")
        series = series.cast(pl.Float64)
        # is_finite 對 null 回 null（all() 會忽略），故 null 要另外數
        if series.null_count() or not series.is_finite().all():
            raise IndicatorInputError(f"{name} 含 null／NaN／無限大；呼叫端須先剔除無價的 K 棒")
        result[name] = series
    return result
