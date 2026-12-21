"""後端技術指標（WP-C）：依 contracts/indicators.json 的定義，以 Polars 實作。

用法::

    from kstock import indicators

    out = indicators.compute("macd", bars, {"fast": 12})  # 欄：dif、signal、hist

與 `kstock.features.technical` 無關（該模組是 qlab 依賴的舊行為，定義不同，見設計文件 D6）。
"""

from kstock.indicators.dispatch import compute
from kstock.indicators.errors import IndicatorInputError, IndicatorParamError
from kstock.indicators.spec import catalog, validate_params, warmup, warmup_by_output

__all__ = [
    "IndicatorInputError",
    "IndicatorParamError",
    "catalog",
    "compute",
    "validate_params",
    "warmup",
    "warmup_by_output",
]
