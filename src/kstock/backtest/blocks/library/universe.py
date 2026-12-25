"""宇宙：每一天哪些股票有資格被買進。已持有的不會因為離開宇宙而賣出。"""

from __future__ import annotations

import numpy as np

from kstock.backtest.blocks import kernels
from kstock.backtest.blocks.base import Int, Symbols, block


@block(
    id="symbols", kind="universe", title="指定代碼",
    description="自己列出的股票或 ETF。標的由使用者事後挑選，績效含選股偏差。",
    params={"symbols": Symbols(1, 50, ["2330"], "代碼", description="最多 50 檔")},
)
def symbols(data, p):
    listed = set(p["symbols"])
    return np.broadcast_to(np.array([s in listed for s in data.symbols]), data.shape)


@block(
    id="mcap_top", kind="universe", title="市值前 N 名",
    description="上市櫃普通股，依早於當日的最近一次市值快照排名；名單逐時點更新，沒有倖存者偏差。",
    fields=("market_cap_rank",), params={"n": Int(1, 2000, 100, "檔數", step=10)},
)
def mcap_top(data, p):
    return data["market_cap_rank"] <= p["n"]


@block(
    id="liquidity_top", kind="universe", title="流動性前 N 名",
    description="普通股中，近一段期間平均成交金額最高的 N 檔；逐日更新。",
    fields=("turnover",), across=True,
    params={"n": Int(1, 2000, 100, "檔數", step=10), "days": Int(1, 250, 20, "平均天數")},
)
def liquidity_top(data, p):
    traded = kernels.mean(data["turnover"], p["days"])
    traded[:, ~data.common] = np.nan
    return kernels.top(traded, p["n"])


@block(
    id="all_common", kind="universe", title="全部普通股",
    description="當天仍在上市櫃交易的全部普通股，含之後下市的；不含 ETF 與興櫃時期。",
)
def all_common(data, p):
    return data.listed & data.common
