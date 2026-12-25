"""出場：任一條件成立就賣。

停損、停利、移動停損在盤中以當日高低價判斷並立即成交；其餘在收盤後判斷，依成交時點賣出。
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
