"""出場：任一條件成立就賣。

停損、停利、移動停損在盤中以當日高低價判斷並立即成交；其餘在收盤後判斷，依成交時點賣出。
收盤判斷的條件同一天成立多個時只記一個原因，順序見 `sim.core._judge`。
"""

from __future__ import annotations

from kstock.backtest.blocks.base import Float, Int, block


@block(id="signal_off", kind="exit", title="反向訊號", description="進場條件不再成立時賣出。")
def signal_off(data, p, state):
    return ~state


def _setting(**given):
    """只需要設定值、不需要計算的出場條件。"""
    block(kind="exit", **given)(lambda data, p, state: None)


_setting(
    id="stop_loss", title="停損", setting="stop_loss", fields=("close",),
    description="含息報酬跌到這個幅度就賣；跳空越過時以開盤價成交。",
    params={"pct": Float(0.005, 0.9, 0.1, "幅度", step=0.01, unit="percent")},
)
_setting(
    id="take_profit", title="停利", setting="take_profit", fields=("close",),
    description="含息報酬漲到這個幅度就賣；同一天也碰到停損時算停損。",
    params={"pct": Float(0.005, 10, 0.2, "幅度", step=0.01, unit="percent")},
)
_setting(
    id="trailing_stop", title="移動停損", setting="trailing_stop", fields=("close",),
    description="從買進後的最高價回落這個幅度就賣；當天創的新高從次日起才計入。",
    params={"pct": Float(0.005, 0.9, 0.1, "幅度", step=0.01, unit="percent")},
)
_setting(
    id="max_hold", title="最長持有", setting="max_hold",
    description="買進後經過這麼多個交易日就賣。",
    params={"days": Int(1, 1000, 60, "交易日", step=5)},
)
_setting(
    id="rank_out", title="跌出排名", setting="rank_out",
    description="在宇宙裡的排名落到這個名次以外就賣；要搭配排名積木。名次門檻放寬可以減少換手。",
    params={"n": Int(1, 2000, 30, "名次", step=5)},
)

# ---------------------------------------------------------------- 收盤判斷（B24）；最高價含當日高點，成本是含滑價的買價

_setting(
    id="breakeven", title="保本出場", setting="breakeven", fields=("close",),
    description="曾經漲過這個幅度後，收盤跌回保本線就賣。保本線是扣掉手續費、證交稅與滑價後不賺不賠的價格。",
    params={"pct": Float(0.005, 10, 0.1, "曾漲過", step=0.01, unit="percent")},
)
_setting(
    id="stale_exit", title="久抱保本", setting="stale_exit", fields=("close",),
    description="抱滿這麼多個交易日、期間最高漲幅仍不到門檻，收盤一回到保本線就賣。",
    params={"days": Int(1, 1000, 60, "交易日", step=5), "gain": Float(0.005, 10, 0.05, "最高漲幅門檻", step=0.01, unit="percent")},
)
_setting(
    id="profit_lock", title="鎖利", setting="profit_lock", fields=("close",),
    description="曾經漲過這個幅度後，收盤從買進後的最高價回落指定幅度就賣。",
    params={
        "pct": Float(0.005, 10, 0.3, "曾漲過", step=0.05, unit="percent"),
        "trail": Float(0.005, 0.9, 0.12, "回落幅度", step=0.01, unit="percent"),
    },
)
_setting(
    id="atr_stop", title="ATR 停損", setting="atr_stop", fields=("high", "low", "close"),
    description="收盤跌破「成本 − 倍數 × 訊號日的 ATR」就賣。訊號日的 ATR 天數不足時不作用。",
    params={"multiple": Float(0.1, 20, 2.5, "倍數", step=0.5), "days": Int(1, 250, 20, "ATR 天數", step=5)},
)
_setting(
    id="atr_trail", title="ATR 移動停損", setting="atr_trail", fields=("high", "low", "close"),
    description="收盤跌破「買進後的最高價 − 倍數 × 當日的 ATR」就賣。",
    params={"multiple": Float(0.1, 20, 5.0, "倍數", step=0.5), "days": Int(1, 250, 20, "ATR 天數", step=5)},
)
_setting(
    id="time_exit", title="時間停損", setting="time_exit", fields=("close",),
    description="抱滿這麼多個交易日、收盤的獲利仍低於門檻就賣，不等解套。",
    params={"days": Int(1, 1000, 60, "交易日", step=5), "gain": Float(0.0, 10, 0.0, "獲利門檻", step=0.01, unit="percent")},
)
