"""指標模組的專用例外。"""

from __future__ import annotations


class IndicatorParamError(ValueError):
    """指標代號或參數不合目錄定義（API 層轉 422）。

    `field` 是出問題的欄位：參數名稱；指標代號不存在時為 `"id"`；params 不是物件時為 `"params"`。
    """

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}：{reason}")
        self.field = field
        self.reason = reason


class IndicatorInputError(ValueError):
    """輸入 K 棒不可用：不是 DataFrame、缺欄、非數值，或含 null／NaN／無限大。"""
