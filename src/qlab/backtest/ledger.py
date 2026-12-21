"""交易明細：逐標的進出倉、含息報酬與 CSV 匯出。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


from qlab.backtest.portfolio import build_signals


TRADE_LEDGER_COLUMNS = [
    "symbol",  # 標的（{market}{symbol}）
    "status",  # closed=已平倉、open=樣本結束仍持倉（exit_* 為最後標記值）
    "entry_date",  # 建倉訊號日（以當日收盤價成交＝台股盤後定價口徑，14:30 以當日收盤價撮合）
    "entry_price",  # 建倉成交價（未復權原始收盤，實際金額）
    "exit_date",  # 出場訊號日（open 時為空）
    "exit_price",  # 出場成交價（原始價；open 時為最後標記價）
    "holding_days",  # 持有交易日（標的壓縮序列：缺價日不計）
    "factor_value_at_entry",  # 建倉日因子值
    "rank_at_entry",  # 建倉日橫截面排名（bottom：1=因子最小）
    "universe_size_at_entry",  # 建倉日有因子值的檔數
    "gross_return",  # 毛報酬（復權口徑、含股息，≠ exit_price/entry_price − 1）
    "net_return",  # 淨報酬（復權口徑 + 來回成本，與回測引擎逐槽複利一致）
    "exit_reason",  # 出場原因
]


def _symbol_trades(
    symbol: str,
    sig_s: pd.Series,
    adj_s: pd.Series,
    raw_s: pd.Series,
    factor_wide: pd.DataFrame,
    direction: str,
    band: int,
    fee_rate: float,
) -> list[dict]:
    """單一標的壓縮序列上的訊號 → 逐筆交易（與 :func:`run_backtest` 的部位/成本時點一致）。

    成交慣例（引擎語意）：**訊號變化日的收盤價成交**——t 日訊號買進、以 close(t) 成交並賺
    close(t)→close(t+1)；出場訊號日以 close(出場日) 賣出。進場費記在進場後首日、出場費記在
    出場後首日（引擎 strat 的 turnover 項），淨報酬即逐槽複利結果。
    成交價（``entry_price``/``exit_price``）為**原始價**（實際金額）；
    毛淨報酬以**復權序列**計算（含股息，除權息日不視為虧損）。
    """
    c = adj_s.to_numpy(dtype=float)
    p = raw_s.to_numpy(dtype=float)
    dts = adj_s.index
    s = sig_s.to_numpy(dtype=int)
    n = len(s)
    ascending = direction == "bottom"
    trades: list[dict] = []
    i = 0
    while i < n:
        if s[i] != 1 or (i > 0 and s[i - 1] == 1):
            i += 1
            continue
        j = i
        while j + 1 < n and s[j + 1] == 1:
            j += 1
        # 進場價 = 訊號日 close[i]；部位最早 i+1 日生效 → 訊號落在末列時引擎不會建立部位
        if i + 1 < n:
            is_open = j == n - 1
            exit_i = None if is_open else j + 1  # 出場價 = 出場訊號日收盤
            mark_i = (n - 1) if is_open else exit_i
            entry_row = factor_wide.loc[dts[i]]
            net_mult = c[i + 1] / c[i] - fee_rate  # 進場日：價差 − 單邊成本
            if mark_i > i + 1:
                net_mult *= float(np.prod(c[i + 2 : mark_i + 1] / c[i + 1 : mark_i]))
            if not is_open:
                net_mult *= 1.0 - fee_rate  # 出場日：單邊成本
            if is_open:
                reason = ""
            else:
                exit_row = factor_wide.loc[dts[exit_i]]
                if pd.isna(exit_row.get(symbol, np.nan)):
                    reason = "因子值缺失（停牌或壞資料）"
                else:
                    r_exit = exit_row.rank(ascending=ascending).get(symbol, np.nan)
                    reason = (
                        f"跌出前 {band} 名（排名第 {int(r_exit)}）"
                        if pd.notna(r_exit) and r_exit > band
                        else "再平衡換倉"
                    )
            trades.append(
                {
                    "symbol": symbol,
                    "status": "open" if is_open else "closed",
                    "entry_date": dts[i],
                    "entry_price": float(p[i]),
                    "exit_date": None if is_open else dts[exit_i],
                    "exit_price": float(p[mark_i]),
                    "holding_days": int(mark_i - i),
                    "factor_value_at_entry": float(entry_row.get(symbol, np.nan)),
                    "rank_at_entry": float(entry_row.rank(ascending=ascending).get(symbol, np.nan)),
                    "universe_size_at_entry": int(entry_row.notna().sum()),
                    "gross_return": float(c[mark_i] / c[i] - 1.0),
                    "net_return": float(net_mult - 1.0),
                    "exit_reason": reason,
                }
            )
        i = j + 1
    return trades


def build_trade_ledger(
    factor_wide: pd.DataFrame,
    close_wide: pd.DataFrame,
    direction: str,
    top_n: int,
    rebalance_days: int,
    buffer_n: int | None = None,
    commission: float = 0.001425,
    tax: float = 0.003,
    slippage_rate: float = 0.0,
    adj_close_wide: pd.DataFrame | None = None,
    signals: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """因子訊號 → 實際進出倉明細表（一列＝一筆交易；樣本末端未出場者 status=open）。

    訊號以 :func:`build_signals` 重建（與回測同一份），或以 ``signals`` 直接提供
    （執行時點變換等場景：明細必須與變換後訊號一致）。逐標的在其「壓縮序列」（缺價日剔除，
    與 :func:`portfolio_daily_returns` 口徑一致）上拆出進出場：

    - ``close_wide``：**原始收盤價**（成交價顯示用）；``adj_close_wide``：**復權收盤價**
      （報酬計算用，含股息；壓縮序列必須與回測引擎一致）。``adj_close_wide=None`` 時
      退回用 ``close_wide`` 本身計算報酬（純價差、不含股息）。
    - 建倉：訊號首日**收盤價**（台股盤後定價以收盤價成交的口徑；量能因子需收盤後才確定，
      盤中無法搶先）。
    - 出場：出場訊號日收盤價；原因為跌出緩衝帶，或因子值缺失（停牌/壞資料被剔出選股）。
    - ``net_return``：進場日 (1+r−fee) × 持有日 (1+r) × 出場日 (1−fee)，其中
      fee = commission + tax/2 + slippage（與引擎單邊費率一致，來回恰為 2×commission + tax）。
    """
    if direction not in ("top", "bottom"):
        raise ValueError(f"direction 必須是 top/bottom，收到 {direction!r}")
    if signals is None:
        sig, _ = build_signals(
            factor_wide, top_n=top_n, rebalance_days=rebalance_days, direction=direction, buffer_n=buffer_n
        )
    else:
        sig = signals.copy()
    band = buffer_n or top_n
    fee_rate = commission + tax / 2.0 + slippage_rate
    adj_wide = close_wide if adj_close_wide is None else adj_close_wide
    rows: list[dict] = []
    for symbol in sig.columns:
        if symbol not in adj_wide.columns:
            continue
        adj_s = adj_wide[symbol].dropna()
        if len(adj_s) < 3:
            continue
        sig_s = sig[symbol].reindex(adj_s.index).fillna(0.0).astype(int)
        if adj_close_wide is None or symbol not in close_wide.columns:
            raw_s = adj_s
        else:
            raw_s = close_wide[symbol].reindex(adj_s.index)
        rows.extend(
            _symbol_trades(symbol, sig_s, adj_s, raw_s, factor_wide, direction, band, fee_rate)
        )
    return pd.DataFrame(rows, columns=TRADE_LEDGER_COLUMNS)


def export_trade_ledgers(
    factor_wides: dict[str, pd.DataFrame],
    close_wide: pd.DataFrame,
    directions: dict[str, str],
    top_n: int,
    rebalance_days: int,
    buffer_n: int | None,
    commission: float,
    tax: float,
    slippage_rate: float,
    output_dir: Path,
    prefix: str = "",
    adj_close_wide: pd.DataFrame | None = None,
) -> tuple[dict[str, pd.DataFrame], dict[str, Path]]:
    """逐因子輸出交易明細 CSV（``<prefix>trades_<因子>.csv``，utf-8-sig 供 Excel 直接開啟）。

    ``close_wide`` 為原始價、``adj_close_wide`` 為復權價（含股息、與回測引擎同序列）。
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    ledgers: dict[str, pd.DataFrame] = {}
    paths: dict[str, Path] = {}
    for name, fw in factor_wides.items():
        df = build_trade_ledger(
            fw,
            close_wide,
            direction=directions[name],
            top_n=top_n,
            rebalance_days=rebalance_days,
            buffer_n=buffer_n,
            commission=commission,
            tax=tax,
            slippage_rate=slippage_rate,
            adj_close_wide=adj_close_wide,
        )
        path = output_dir / f"{prefix}trades_{name}.csv"
        df.to_csv(path, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")
        ledgers[name], paths[name] = df, path
    return ledgers, paths


def _ledger_summary_section(
    ledgers: dict[str, pd.DataFrame], csv_paths: dict[str, Path]
) -> list[str]:
    """交易明細摘要（附於回測報告尾端）。"""
    lines = [
        "",
        "## 交易明細",
        "",
        "成交慣例：建倉/出場皆以**訊號日收盤價**成交（台股盤後定價口徑：14:30 以當日收盤價撮合，"
        "量能因子需收盤後才確定）；成交價為原始價，毛/淨報酬以**復權價**計（含股息）；"
        "淨報酬含來回成本，與回測引擎逐槽複利一致；"
        "持有交易日以標的自身壓縮序列計（缺價日不計）。",
        "",
    ]
    for name, df in ledgers.items():
        path = csv_paths.get(name)
        suffix = f" → `{path.name}`" if path else ""
        if df.empty:
            lines.append(f"- `{name}`：期間內無交易{suffix}")
            continue
        closed = df[df["status"] == "closed"]
        n_open = int((df["status"] == "open").sum())
        win = float((closed["net_return"] > 0).mean()) if len(closed) else float("nan")
        mean_net = float(closed["net_return"].mean()) if len(closed) else float("nan")
        avg_hold = float(closed["holding_days"].mean()) if len(closed) else float("nan")
        mean_s = f"{mean_net:+.2%}" if np.isfinite(mean_net) else "-"
        win_s = f"{win:.0%}" if np.isfinite(win) else "-"
        hold_s = f"{avg_hold:.1f} 個交易日" if np.isfinite(avg_hold) else "-"
        lines.append(
            f"- `{name}`：{len(df)} 筆（已平倉 {len(closed)}、持倉中 {n_open}）；"
            f"單筆淨報酬平均 {mean_s}、勝率 {win_s}、平均持有 {hold_s}{suffix}"
        )
    return lines
