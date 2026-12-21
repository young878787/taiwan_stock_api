"""執行時點對照（t 收盤／t+1 開盤／t+1 收盤）：拆解隔夜段與日內段貢獻。"""

from __future__ import annotations


import numpy as np
import pandas as pd


from qlab.backtest.ledger import build_trade_ledger
from qlab.backtest.portfolio import _metrics, build_signals, portfolio_daily_returns


def _open_exec_overrides(
    sig_s: pd.Series,
    adj_open_s: pd.Series,
    raw_open_s: pd.Series,
) -> tuple[list, dict, dict]:
    """掃描訊號 run，產生 V1（t+1 開盤進出）所需的序列覆寫。

    引擎語意等價：把進場訊號日 a 的收盤替換成**次日開盤**（adj[a] = open(a+1)），並把
    出場訊號日 b 的訊號延長一天、b+1 日收盤替換成**當日開盤**（adj[b+1] = open(b+1)），
    使 :func:`run_backtest` 在變換後序列上的逐日損益恰為「開盤進、開盤出」——
    進場首日賺 open→close、末日在 open(b+1) 出場。開盤缺值（≤0/NaN）時不覆寫，
    該筆交易退化為 t 收盤口徑。同標的再進場至少隔一個再平衡窗，覆寫日不會相鄰衝突。

    回傳 (flip_dates, entry_overrides, exit_overrides)；
    overrides 為 {日期: (復權開盤, 原始開盤)}。
    """
    s = sig_s.to_numpy(dtype=int)
    ao = adj_open_s.to_numpy(dtype=float)
    ro = raw_open_s.to_numpy(dtype=float)
    dts = sig_s.index
    n = len(s)
    flips: list = []
    entry: dict = {}
    exit_: dict = {}
    i = 0
    while i < n:
        if s[i] != 1 or (i > 0 and s[i - 1] == 1):
            i += 1
            continue
        j = i
        while j + 1 < n and s[j + 1] == 1:
            j += 1
        b = j + 1  # 出場訊號日（壓縮索引）
        if (
            i + 1 < n
            and np.isfinite(ao[i + 1]) and ao[i + 1] > 0
            and np.isfinite(ro[i + 1]) and ro[i + 1] > 0
        ):
            entry[dts[i]] = (float(ao[i + 1]), float(ro[i + 1]))
        if b < n - 1 and np.isfinite(ao[b + 1]) and ao[b + 1] > 0 and np.isfinite(ro[b + 1]) and ro[b + 1] > 0:
            flips.append(dts[b])
            exit_[dts[b + 1]] = (float(ao[b + 1]), float(ro[b + 1]))
        i = j + 1
    return flips, entry, exit_


def execution_timing_variants(
    factor_wide: pd.DataFrame,
    adj_close_wide: pd.DataFrame,
    raw_close_wide: pd.DataFrame,
    adj_open_wide: pd.DataFrame,
    raw_open_wide: pd.DataFrame,
    direction: str,
    top_n: int,
    rebalance_days: int,
    buffer_n: int | None = None,
    commission: float = 0.001425,
    tax: float = 0.003,
    slippage_rate: float = 0.0,
) -> list[dict]:
    """同一份訊號、三種成交時點的對照（回報告用列格式）。

    - ``t 收盤``：回測假設＝台股盤後定價（14:00–14:30 委託、14:30 以當日收盤價撮合）；進場 close(t)、出場 close(t′)
    - ``t+1 開盤``：進場 open(t+1)、出場 open(t′+1)——錯過訊號夜 jump，但流動性最佳
    - ``t+1 收盤``：進場 close(t+1)、出場 close(t′+1)——完全錯過 t→t+1 段（最保守）

    三者訊號、再平衡、緩衝帶、成本完全相同；差異只在成交價基準。
    t收盤 − t+1開盤 的年化差＝**隔夜段貢獻**；t+1開盤 − t+1收盤＝**日內段貢獻**。
    """
    if direction not in ("top", "bottom"):
        raise ValueError(
            f"exec-timing 僅支援 top/bottom（做空為獨立診斷），收到 {direction!r}"
        )
    fee_rate = commission + tax / 2.0
    sig, _ = build_signals(
        factor_wide, top_n=top_n, rebalance_days=rebalance_days, direction=direction, buffer_n=buffer_n
    )
    sig2 = sig.shift(1).fillna(0.0)  # t+1 收盤＝訊號再延一天生效（引擎語意）

    sig1 = sig.copy()
    c1 = adj_close_wide.copy()
    p1 = raw_close_wide.copy()
    for sym in sig.columns:
        if sym not in adj_close_wide.columns:
            continue
        adj_s = adj_close_wide[sym].dropna()
        if len(adj_s) < 3 or sym not in adj_open_wide.columns:
            continue
        sig_s = sig[sym].reindex(adj_s.index).fillna(0.0)
        ao_s = adj_open_wide[sym].reindex(adj_s.index)
        if sym in raw_open_wide.columns:
            ro_s = raw_open_wide[sym].reindex(adj_s.index)
        else:
            ro_s = pd.Series(np.nan, index=adj_s.index)
        flips, entry_ov, exit_ov = _open_exec_overrides(sig_s, ao_s, ro_s)
        for d in flips:
            sig1.loc[d, sym] = 1.0
        for d, (va, _vr) in entry_ov.items():
            c1.loc[d, sym] = va
        for d, (va, _vr) in exit_ov.items():
            c1.loc[d, sym] = va
        for d, (_va, vr) in {**entry_ov, **exit_ov}.items():
            if d in p1.index:
                p1.loc[d, sym] = vr

    plan = [
        ("t 收盤（盤後定價，回測假設）", "close(t)", "close(t′)", sig, adj_close_wide, raw_close_wide),
        ("t+1 開盤", "open(t+1)", "open(t′+1)", sig1, c1, p1),
        ("t+1 收盤", "close(t+1)", "close(t′+1)", sig2, adj_close_wide, raw_close_wide),
    ]
    rows: list[dict] = []
    for vname, epx, xpx, sigx, adjx, rawx in plan:
        daily, n_trades = portfolio_daily_returns(
            sigx, adjx, top_n=top_n, fee_rate=fee_rate, slippage_rate=slippage_rate
        )
        m = _metrics(daily)
        led = build_trade_ledger(
            factor_wide,
            rawx,
            direction=direction,
            top_n=top_n,
            rebalance_days=rebalance_days,
            buffer_n=buffer_n,
            commission=commission,
            tax=tax,
            slippage_rate=slippage_rate,
            adj_close_wide=adjx,
            signals=sigx,
        )
        closed = led[led["status"] == "closed"] if len(led) else led
        rows.append(
            {
                "執行時點": vname,
                "進場價": epx,
                "出場價": xpx,
                "淨年化": m["annual_return"],
                "夏普": m["sharpe"],
                "最大回撤": m["max_drawdown"],
                "進出場次數": n_trades,
                "單筆淨報酬平均": float(closed["net_return"].mean()) if len(closed) else float("nan"),
                "勝率": float((closed["net_return"] > 0).mean()) if len(closed) else float("nan"),
                "平均持有日": float(closed["holding_days"].mean()) if len(closed) else float("nan"),
            }
        )
    return rows
