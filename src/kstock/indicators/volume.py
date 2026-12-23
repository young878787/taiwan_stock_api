"""量能類指標：OBV。介面同 averages。"""

from __future__ import annotations

import polars as pl


def obv(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    """首根沒有昨收，方向為 null，補 0。"""
    direction = inputs["close"].diff().sign().fill_null(0.0)
    return {"value": (direction * inputs["volume_shares"]).cum_sum()}
