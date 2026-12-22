"""成本類別與升降單位判定（contracts/cost_schedule.json classification）。"""

from __future__ import annotations

import json

import pytest

from kstock.serving.category import classify, tick_rule
from serving_support import CONTRACTS

RULES = json.loads((CONTRACTS / "cost_schedule.json").read_text(encoding="utf-8"))["classification"]


@pytest.mark.parametrize(
    ("symbol", "industry", "expected"),
    [
        ("2330", "半導體業", "stock"),
        ("2882B", "金融保險", "stock"),  # 特別股尾碼 B 不是債券 ETF
        ("00679B", "上櫃ETF", "bond_etf"),
        ("00687B", "上櫃指數股票型基金(ETF)", "bond_etf"),
        ("00631L", "ETF", "etf"),  # 槓桿債券 ETF 尾碼 L／R 不停徵
        ("0050", "ETF", "etf"),
        ("020000", "ETN", "etn"),
        ("02001L", "指數投資證券(ETN)", "etn"),
        ("9103", "存託憑證", "stock"),
        ("01001T", "受益證券", "stock"),
        ("0015", None, "stock"),
    ],
)
def test_classify(symbol, industry, expected):
    assert classify(symbol, industry) == expected


def test_every_contract_industry_is_honoured():
    for industry in RULES["etf_industries"]:
        assert classify("0050", industry) == "etf"
    for industry in RULES["etn_industries"]:
        assert classify("020000", industry) == "etn"


@pytest.mark.parametrize(
    ("symbol", "industry", "expected"),
    [
        ("2330", "半導體業", "stock"),
        ("0050", "ETF", "etf"),
        ("00679B", "上櫃ETF", "etf"),
        ("020000", "ETN", "etf"),
        ("01001T", "受益證券", "etf"),
        ("0015", None, "stock"),
    ],
)
def test_tick_rule(symbol, industry, expected):
    assert tick_rule(symbol, industry) == expected
