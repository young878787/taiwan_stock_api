"""代碼篩選（附錄 §7 單一正則）與融資融券交易單位。"""

from __future__ import annotations

import pytest

from kstock.adapters.symbols import is_listed_universe, lot_shares


@pytest.mark.parametrize(
    "code",
    ["2330", "1590", "0050", "00878", "006208", "00400A", "00679B", "00625K", "00631L", "00632R",
     "00635U", "2881A", "2887Z1", "8349A", "9103", "910322", "01001T", "020000", "02001L"],
)
def test_included(code):
    assert is_listed_universe(code, market="TSE")


@pytest.mark.parametrize(
    "code",
    ["0001", "0015",  # 封閉式基金
     "700019", "72572U", "70199P", "70128", "07648", "030001",  # 權證／牛熊證
     "16051", "23442",  # 股款繳納憑證、可轉債
     "", "合計", "2330 ", "00878 "],
)
def test_excluded(code):
    assert not is_listed_universe(code, market="OTC")


@pytest.mark.parametrize(("code", "shares"), [
    ("2330", 1000), ("0050", 1000), ("00679B", 1000), ("00625K", 100), ("00687C", 100),
    ("2881C", 1000),  # 特別股尾碼 C 不是外幣 ETF
])
def test_lot_shares(code, shares):
    assert lot_shares(code) == shares
