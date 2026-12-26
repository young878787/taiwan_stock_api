"""回測黃金樣本的案例（contracts/fixtures/backtest/）：每個案例標明涵蓋計畫書 2.4 的哪幾條規則（B23 起見 2026-12-26-backtest-issues）。

K 棒寫法：數字＝開高低收同價；四元組＝（開, 高, 低, 收）；None＝有掛牌但沒有成交；"-"＝沒有這一列（停牌）。
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import backtest_ref
import indicators_ref

CONTRACTS = Path(__file__).resolve().parent.parent
RULES = [*(f"B{i}" for i in range(1, 21)), "B23", "B24", "B25"]
SETTINGS = {
    "capital_twd": 1_000_000.0,
    "max_positions": 1,
    "max_weight": 1.0,
    "reentry": "after_reset",
    "execution": "next_open",
    "lot": 1,
    "slippage": 0.0,
    "commission_discount": 1.0,
    "min_commission_twd": 20.0,
    "stop_loss": None,
    "take_profit": None,
    "trailing_stop": None,
    "max_hold": None,
    "rank_out": None,
    "price_limits": False,
    "atr_stop": None,
    "atr_stop_days": 20,
    "breakeven": None,
    "profit_lock": None,
    "profit_lock_trail": 0.12,
    "atr_trail": None,
    "atr_trail_days": 20,
    "stale_exit": None,
    "stale_exit_gain": 0.05,
    "time_exit": None,
    "time_exit_gain": 0.0,
}


def _load(name: str) -> dict:
    return json.loads((CONTRACTS / name).read_text(encoding="utf-8"))


def _sessions(start: str, count: int) -> list[str]:
    out, day = [], date.fromisoformat(start)
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def _stock(sessions, symbol, bars, *, category="stock", events=(), source="twse", early=0) -> dict:
    """`early`：前幾列是非官方舊列（興櫃時期）。"""
    rows = []
    for i, (day, bar) in enumerate(zip(sessions, bars)):
        if bar != "-":
            prices = [None] * 4 if bar is None else [float(v) for v in (bar if isinstance(bar, tuple) else (bar,) * 4)]
            rows.append([day, *prices, "legacy" if i < early else source])
    return {
        "symbol": symbol,
        "category": category,
        "common": category == "stock",
        "rows": rows,
        "events": [{"ex_date": sessions[i], "prev_close": float(prev), "ref_price": float(ref)} for i, prev, ref in events],
    }


def _bits(text: str) -> list[int]:
    return [int(c) for c in text]


def _case(name, covers, why, start, stocks, entry, *, exit=None, allow=None, pool=None, score=None, weight=None, signal_day=None, **settings):
    """`stocks(sessions)` 回傳標的清單；訊號字串一個字元一天，沒給的矩陣為中性值。"""
    days = len(next(iter(entry.values())))
    sessions = _sessions(start, days)
    symbols = stocks(sessions)
    order = sorted(s["symbol"] for s in symbols)
    ones, zeros = "1" * days, "0" * days
    signals = {
        "entry": [_bits(entry[s]) for s in order],
        "exit": [_bits((exit or {}).get(s, zeros)) for s in order],
        "allow": [_bits((allow or {}).get(s, ones)) for s in order],
        "pool": [_bits((pool or {}).get(s, ones)) for s in order],
        "score": [[float(v) if v is not None else None for v in (score or {}).get(s, [0.0] * days)] for s in order],
        "signal_day": _bits(signal_day or ones),
    }
    if weight is not None:
        signals["weight"] = [[None if v is None else float(v) for v in weight[s]] for s in order]
    return {
        "case": name,
        "covers": covers,
        "description": why,
        "market": {"sessions": sessions, "symbols": symbols},
        "signals": signals,
        "settings": {**SETTINGS, **settings},
    }


def _halted(days: int) -> list:
    return ["-"] * days


def _cases() -> list[dict]:
    return [
        _case(
            "open_fill_on_limit_up", ["B1", "B2", "B17"],
            "收盤訊號、次日開盤成交並加減滑價；一字漲停、跌停照樣成交，單量不設上限。",
            "2020-03-02",
            lambda d: [_stock(d, "1101", [100, 100, (110, 110, 110, 110), 115, (103.5, 103.5, 103.5, 103.5), 104])],
            {"1101": "010000"}, exit={"1101": "000100"}, capital_twd=5_000_000_000.0, slippage=0.001,
        ),
        _case(
            "halt_delays_orders", ["B3", "B6"],
            "買單遇到停牌與無成交日，延到恢復交易首日開盤；持有期間停牌以最後收盤計價，賣單同樣順延。",
            "2020-03-02",
            lambda d: [_stock(d, "1101", [50, 50, "-", None, (52, 53, 51, 52), 53, "-", "-", (51, 52, 50, 51), 50])],
            {"1101": "0100000000"}, exit={"1101": "0000010000"},
        ),
        _case(
            "price_jumps", ["B4", "B5", "B8", "B9", "B10"],
            "2015-06-01 前後上限 7%／10%；普通股超限歸零、ETF 不判定；興櫃列排除；新上市前 5 日不判定；除息後以復權價計報酬。",
            "2015-05-25",
            lambda d: [
                _stock(d, "0050", [100, 100, 130, 130, 130, 130, 130, 130, 130, 130, 130], category="etf"),
                _stock(d, "1101", [100, 100, 100, 110, 110, 110, 119.9, 119.9, 119.9, 119.9, 119.9]),
                _stock(d, "1102", [100, 100, 100, 100, 95, 95, 95, 47.5, 47.5, 47.5, 48], events=[(4, 100, 95)]),
                _stock(d, "1103", [20, 90, 30, 40, 60, 60, 60, 60, 60, 60, 60], early=2),
            ],
            {s: "11111111111" for s in ("0050", "1101", "1102", "1103")}, max_positions=4,
        ),
        _case(
            "delisting", ["B7"],
            "最後有價日以收盤價強制出場；買單等不到恢復交易，缺席滿 20 個交易日後取消，名額讓給下一檔。",
            "2020-03-02",
            lambda d: [
                _stock(d, "1101", [30, 30, 29, (28, 28.5, 26, 27), *_halted(24)]),
                _stock(d, "1102", [40, 40, 40, 40, None, None, *_halted(22)]),
                _stock(d, "1103", [10] * 28),
            ],
            {"1101": "1" * 28, "1102": "0001" + "1" * 24, "1103": "0" * 10 + "1" * 18}, max_positions=1,
        ),
        _case(
            "stops_same_day", ["B11", "B12"],
            "進場當日就觸發停損；同日碰到停損與停利算停損；跳空以開盤價成交；停損後進場條件要先消失過才再買。",
            "2021-01-04",
            lambda d: [
                _stock(d, "1101", [100, 100, (100, 101, 94, 96), 97, 98, 99, (99, 115, 93, 100), 100, 100, 100]),
                _stock(d, "1102", [50, 50, (50, 51, 50, 51), (46, 47, 45, 46), 46, 47, (47, 47, 47, 47), (51, 52, 51, 52), 52, 52]),
            ],
            {"1101": "1101110111", "1102": "1100110000"}, max_positions=2, stop_loss=0.05, take_profit=0.1,
        ),
        _case(
            "trailing_stop_and_max_hold", ["B11"],
            "移動停損用前一日為止的最高價；最長持有天數到期後次日開盤賣出。",
            "2021-01-04",
            lambda d: [
                _stock(d, "1101", [100, (100, 104, 100, 104), (105, 112, 104, 110), (110, 111, 100, 101), 101, 101, 101, 101]),
                _stock(d, "1102", [20, 20.5, 21, 21.5, 22, 22.5, 23, 23.5]),
            ],
            {"1101": "10000000", "1102": "10000000"}, max_positions=2, trailing_stop=0.08, max_hold=4,
        ),
        _case(
            "cash_rank_and_lots", ["B13", "B14", "B15"],
            "依分數由高到低買、同分依代碼；先賣後買，賣出款當天可用；整張制下金額不足 1 張就不買、換下一檔。",
            "2022-03-01",
            lambda d: [
                _stock(d, "1101", [100, 100, 100, 101, 102, 102]),
                _stock(d, "1102", [40, 40, 40, 44, 46, 46]),
                _stock(d, "1103", [900, 900, 900, 905, 910, 910]),
                _stock(d, "1104", [60, 60, (64, 66, 63, 65), 66, 67, 67]),
            ],
            {"1101": "111111", "1102": "111111", "1103": "111111", "1104": "001111"},
            exit={"1102": "001000"},
            score={"1101": [1] * 6, "1102": [1] * 6, "1103": [2] * 6, "1104": [0, 0, 3, 3, 3, 3]},
            max_positions=2, lot=1000, capital_twd=250_000.0,
        ),
        _case(
            "insufficient_cash", ["B13", "B15"],
            "部位上漲後，分配金額買得起 1 張但現金不夠：記為現金不足，連續多天只記一次。",
            "2022-03-01",
            lambda d: [_stock(d, "1101", [40, 40, 44, 48, 52.5, 57.5, 58.5, 58.5, 58.5]), _stock(d, "1102", [150] * 9)],
            {"1101": "111111111", "1102": "000001111"}, max_positions=2, lot=1000, capital_twd=250_000.0,
        ),
        _case(
            "commission_and_tax", ["B16"],
            "手續費打折後低於 20 元以 20 元計；債券 ETF 2017-01-01 起停徵證交稅，股票與 ETF 稅率不同。",
            "2016-12-26",
            lambda d: [
                _stock(d, "00679B", [40, 40, 40.5, 40.5, 40.5, 41, 41, 41], category="bond_etf"),
                _stock(d, "0050", [70, 70, 71, 71, 72, 72, 72, 72], category="etf"),
                _stock(d, "1101", [35, 35, 35.5, 36, 36, 36.5, 36.5, 36.5]),
            ],
            {"00679B": "10010000", "0050": "10000000", "1101": "10000000"},
            exit={"00679B": "00100100", "0050": "00001000", "1101": "00001000"},
            max_positions=3, capital_twd=60_000.0, commission_discount=0.28, reentry="immediate",
        ),
        _case(
            "open_position_at_end", ["B18", "B9"],
            "期末仍持有：以最後收盤計價、不計出場成本、不算完整交易；期間的除息與分割反映在等效股數。",
            "2023-05-02",
            lambda d: [_stock(d, "1101", [200, 200, 202, 196, 198, 49.5, 50, 51], events=[(3, 202, 194), (5, 198, 49.5)])],
            {"1101": "10000000"},
        ),
        _warmup_case(),
        _case(
            "no_trades", ["B20"],
            "沒有任何交易：筆數 0，Sharpe、勝率為空值而不是 0。",
            "2024-01-02",
            lambda d: [_stock(d, "1101", [10, 11, 12, 11, 10])],
            {"1101": "00000"},
        ),
        _case(
            "rank_out_weekly", ["B13"],
            "週訊號只在週末評估；跌出前 1 名的次日開盤賣出，換入新的第 1 名。",
            "2024-01-01",
            lambda d: [
                _stock(d, "1101", [10, 10, 10, 10, 10, 11, 11, 11, 11, 11, 12, 12, 12]),
                _stock(d, "1102", [20, 20, 20, 20, 20, 20, 21, 22, 23, 24, 24, 24, 25]),
            ],
            {"1101": "1" * 13, "1102": "1" * 13},
            score={"1101": [5] * 9 + [1] * 4, "1102": [3] * 13},
            signal_day="0000100001000", rank_out=1, reentry="immediate",
        ),
        _case(
            "close_execution", ["B1", "B7"],
            "次日收盤成交：同日先盤中停損、再以收盤先賣後買；剛好買在最後有價日就當天出場。",
            "2024-01-01",
            lambda d: [
                _stock(d, "1101", [30, 30, (31, 32, 30, 31), (30, 30, 27, 28), 28, 29, *[29] * 22]),
                _stock(d, "1102", [30, 31, 32, 33, 34, *_halted(23)]),
            ],
            {"1101": "1" + "0" * 27, "1102": "0011" + "0" * 24}, max_positions=1, execution="next_close", stop_loss=0.05,
        ),
        _case(
            "same_close_execution", ["B1", "B14"],
            "當日收盤（盤後定價）成交：訊號當天以收盤價先賣後買。",
            "2024-01-01",
            lambda d: [_stock(d, "1101", [30, 31, 32, 33, 32, 31]), _stock(d, "1102", [50, 51, 52, 53, 54, 55])],
            {"1101": "110000", "1102": "001111"}, exit={"1101": "001000", "1102": "000001"}, execution="same_close",
        ),
        *_limit_cases(),
        *_close_exit_cases(),
    ]


def _limit_cases() -> list[dict]:
    """B23：漲停買不到、跌停賣不掉。資料起點就在場的標的不是新上市。"""
    return [
        _case(
            "limit_up_blocks_buying", ["B23"],
            "開盤漲停就不買，隔天條件還在再買；名額讓給下一檔；只在觸發當天成立的就錯過；ETF 不判定。",
            "2020-03-02",
            lambda d: [
                _stock(d, "0050", [100, 100, 110, 110, 110, 110], category="etf"),
                _stock(d, "1101", [100, 100, 110, 120.5, 121, 121]),  # 漲停價 110、121
                _stock(d, "1102", [50, 50, 50, 50, 50, 50]),
                _stock(d, "1103", [27.35, 27.35, (30.05, 30.05, 29, 29), 29, 29, 29]),  # 漲停價 30.085 → 30.05
            ],
            {"0050": "010000", "1101": "011111", "1102": "011111", "1103": "010000"},
            score={"0050": [4] * 6, "1101": [3] * 6, "1102": [2] * 6, "1103": [5] * 6}, max_positions=3, price_limits=True,
        ),
        _case(
            "limit_down_delays_selling", ["B23"],
            "跌停開盤賣不掉，連續跌停就一路順延，出場原因不變；期末還鎖著就是仍持有。",
            "2020-03-02",
            lambda d: [
                _stock(d, "1101", [100, 100, 100, 90, 81, 74, 75]),
                _stock(d, "1102", [100, 100, 100, 100, 100, 90, 81]),
            ],
            {"1101": "1000000", "1102": "1000000"}, exit={"1101": "0010000", "1102": "0000100"}, max_positions=2, price_limits=True,
        ),
        _case(
            "limit_down_blocks_the_stop", ["B11", "B23"],
            "開盤就跌停而且跌破停損線：當天賣不掉（收盤打開也一樣），隔天才賣；盤中才跌到停損線的照常成交。",
            "2020-03-02",
            lambda d: [
                _stock(d, "1101", [100, 100, (90, 95, 90, 95), (94, 96, 93, 95), 95]),
                _stock(d, "1102", [100, 100, (97, 98, 90, 90), 90, 90]),
            ],
            {"1101": "10000", "1102": "10000"}, max_positions=2, stop_loss=0.05, execution="next_close", price_limits=True,
        ),
        _case(
            "limit_rate_and_reference_price", ["B23"],
            "2015-06-01 前後為 7%／10%；除息日以參考價（最近檔位）為基準；停牌後的第一天、上市前 5 日、歸零的跳動日不判定。",
            "2015-05-27",
            lambda d: [
                _stock(d, "1101", [100, 107, 107, 107, 114, 114, 114, 114]),  # 05-28 漲停 107；06-02 開 114，7% 時是漲停
                _stock(d, "1102", [100, 100, (104.5, 104.5, 104.5, 104.5), 104, 104, 104, 104, 104], events=[(2, 100, 97.77)]),  # 參考價 97.8 → 漲停 104.5
                _stock(d, "1103", [50, 50, "-", (55, 55, 55, 55), 54, 54, 54, 54]),
                _stock(d, "1104", ["-", 20, (21.4, 21.4, 21.4, 21.4), 21, 21, 21, 21, 21]),
                _stock(d, "1105", [80, 80, 160, 160, 160, 160, 160, 160]),
            ],
            {"1101": "10010000", "1102": "01100000", "1103": "01000000", "1104": "01000000", "1105": "01000000"},
            max_positions=5, price_limits=True,
        ),
    ]


def _close_exit_cases() -> list[dict]:
    """B24：收盤判斷、次日開盤賣出的內建出場。買價 100、不計滑價時，保本線約為 100.59。"""
    return [
        _case(
            "breakeven_and_profit_lock", ["B24"],
            "當日高點漲過 10% 才啟動保本，收盤在成本之上、扣稅費後不賺才賣；漲過 30% 後從最高價回落 12% 鎖利；賣出後條件要先消失過才再買。",
            "2020-03-02",
            lambda d: [
                _stock(d, "1101", [100, 100, (105, 109, 100, 100.5), (105, 110, 105, 105), 100.6, 100.5, 100, 100, 100]),
                _stock(d, "1102", [100, 100, 109, 119, (125, 130.5, 125, 130), 118, 114.5, 114, 114]),
                _stock(d, "1103", [100, 100, 109, 119, (125, 129.5, 118, 119), 110, 101, 100, 100]),
            ],
            {"1101": "111111011", "1102": "111111111", "1103": "100000000"}, max_positions=3, breakeven=0.10, profit_lock=0.30,
        ),
        _case(
            "stale_and_time_exit", ["B24"],
            "抱滿 4 天且最高漲幅不到 5%：回到保本線就賣，沒回到就等第 6 天的時間停損；停牌日算天數但當天不判斷；漲過 5% 的只看時間停損。",
            "2020-03-02",
            lambda d: [
                _stock(d, "1101", [100, 100, 98, 99, 101, 101, 101, 101, 101, 101]),
                _stock(d, "1102", [100, 100, 98, 98, 98, 100.5, 100.5, 99, 99, 99]),
                _stock(d, "1103", [100, 100, (104, 106, 104, 104), 104, 104, 104, 103, 103, 103, 101]),
                _stock(d, "1104", [100, 100, 98, 98, 98, "-", "-", "-", 97, 97]),
            ],
            {s: "1000000000" for s in ("1101", "1102", "1103", "1104")}, max_positions=4, stale_exit=4, time_exit=6, time_exit_gain=0.02,
        ),
        _case(
            "atr_exits", ["B24"],
            "ATR 用復權價的簡單平均：停損看訊號日的 ATR，移動停損看當日的 ATR；除息不算下跌；訊號日的 ATR 天數不足時停損不作用；同日成立時停損優先。",
            "2020-03-02",
            lambda d: [
                _stock(d, "1101", [(100, 102, 98, 100)] * 4 + [(100, 101, 95, 96), (96, 97, 91, 91.5), 91, 91, 91]),
                _stock(d, "1102", [(100, 102, 98, 100)] * 4 + [(100, 110, 100, 109), (109, 119, 109, 118), 112, 106, 106], events=[(6, 118, 112)]),
                _stock(d, "1103", [*["-"] * 2, (50, 51, 49, 50), (50, 51, 49, 50), 46, 45, 45, 45, 45]),
            ],
            {"1101": "000100000", "1102": "000100000", "1103": "001000000"},
            max_positions=3, atr_stop=2.0, atr_stop_days=3, atr_trail=1.5, atr_trail_days=2, breakeven=0.10,
        ),
    ]


def _weight_cases() -> list[dict]:
    """單檔資金權重（B25）。"""
    return [
        _case(
            "weights", ["B25"],
            "每檔金額＝權益 ÷ 檔數 × 訊號日的倍數，再受單檔上限與現金限制；沒有倍數、0 或負數不買，也不占名額；買單因停牌順延時仍用訊號日的倍數。",
            "2020-03-02",
            lambda d: [
                _stock(d, "1101", [100, 100, 102, 104, 110, 110]),
                _stock(d, "1102", [50, 50, 51, 52, 53, 50]),
                _stock(d, "1103", [20, 20, 20, 20, 20, 20]),
                _stock(d, "1104", [30, 30, 30, 30, 30, 30]),
                _stock(d, "1105", [40, 40, "-", 41, 41, 41]),
            ],
            {"1101": "011100", "1102": "011111", "1103": "011111", "1104": "011111", "1105": "011111"},
            exit={"1101": "000100"}, score={"1101": [5] * 6, "1102": [4] * 6, "1103": [3] * 6, "1104": [2] * 6, "1105": [1] * 6},
            weight={"1101": [9, 0.5, 9, 9, 9, 9], "1102": [1, 3, 1, 1, 1, 1], "1103": [1, None, None, None, 1.2, 1], "1104": [1, 0, -1, 0, 0, 0], "1105": [1, 0.8, 9, 9, 9, 9]},
            max_positions=4, max_weight=0.4,
        ),
    ]


def _warmup_case() -> dict:
    """均線多頭（2、3、5 日）；1102 只有 4 個有價日，指標暖不起來，所以沒有訊號（B19）。"""
    closes = {"1101": [10, 10.2, 10.1, 10.4, 10.6, 10.8, 10.7, 10.3, 10.0, 9.8], "1102": ["-"] * 6 + [20, 21, 22, 23]}
    case = _case(
        "warmup", ["B19"], "指標需要的資料不足時該檔不產生訊號；進場條件為均線多頭，條件消失就賣出。",
        "2024-02-01", lambda d: [_stock(d, s, bars) for s, bars in closes.items()],
        {s: "0" * 10 for s in closes}, max_positions=2,
    )
    case["strategy"] = {"entry": {"block": "ma_bull", "params": {"short": 2, "mid": 3, "long": 5}}, "exits": [{"block": "signal_off"}]}
    for j, bars in enumerate(closes.values()):
        days = [i for i, bar in enumerate(bars) if bar != "-"]
        prices = [float(bars[i]) for i in days]
        short, mid, long = (indicators_ref.sma(prices, n) for n in (2, 3, 5))
        for at, a, b, c in zip(days, short, mid, long):
            on = c is not None and a > b > c
            case["signals"]["entry"][j][at], case["signals"]["exit"][j][at] = int(on), int(not on)
    return case


def evaluate(case: dict) -> dict:
    """案例 → 參考實作的完整結果。成本與漲跌幅用契約檔的內容。"""
    market = {**case["market"], "limits": _load("price_limits.json")}
    settings = {**case["settings"], "costs": _load("cost_schedule.json")["entries"]}
    panel = backtest_ref.prepare(market)
    outcome = backtest_ref.simulate(panel, case["signals"], settings)
    return {
        "excluded": panel["excluded"],
        "anomalies": panel["anomalies"],
        "final": [[day for day, last in zip(panel["sessions"], row) if last] for row in panel["final"]],
        **outcome,
        **backtest_ref.summarise(panel, outcome, settings["capital_twd"]),
    }


def build() -> dict[str, dict]:
    cases = [*_cases(), *_weight_cases()]
    missing = set(RULES) - {rule for case in cases for rule in case["covers"]}
    if missing:
        raise ValueError(f"沒有案例涵蓋：{sorted(missing)}")
    return {case["case"]: {**case, "expected": evaluate(case)} for case in cases}
