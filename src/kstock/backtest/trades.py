"""交易明細：由訊號拆出逐筆進出，淨報酬直接取引擎逐根損益連乘（與淨值曲線同一份數字）。

成交慣例（同引擎與 qlab 交易明細）：訊號日收盤價成交（盤後定價），損益自次一根起算；
成交價為原始價、報酬為復權口徑。樣本結束仍持倉者 status=open，`exit_price_raw` 是最後標記價。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date


def build_trades(
    dates: Sequence[date],
    raw: Sequence[float],
    adjusted: Sequence[float],
    signals: Sequence[int],
    daily_returns: Sequence[float],
) -> tuple[list[dict], bool]:
    """回傳 (交易明細, 是否有「最後一根才出場」的訊號)。

    最後一根的出場訊號要到下一根才記帳，引擎沒有扣出場成本，故該筆仍列為持倉中。
    """
    n = len(signals)
    trades: list[dict] = []
    pending_exit = False
    i = 0
    while i < n - 1:  # 訊號落在最後一根時引擎不會建立部位
        if signals[i] != 1 or (i > 0 and signals[i - 1] == 1):
            i += 1
            continue
        j = i
        while j + 1 < n and signals[j + 1] == 1:
            j += 1
        closed = j + 1 < n - 1
        mark = j + 1 if closed else n - 1
        pending_exit = pending_exit or j + 1 == n - 1
        booked = mark + 2 if closed else n  # 出場成本記在出場訊號的次一根
        net = 1.0
        for value in daily_returns[i + 1 : booked]:
            net *= 1.0 + value
        trades.append(
            {
                "entry_date": dates[i].isoformat(),
                "entry_price_raw": raw[i],
                "exit_date": dates[mark].isoformat() if closed else None,
                "exit_price_raw": raw[mark],
                "holding_days": mark - i,
                "return_gross": adjusted[mark] / adjusted[i] - 1.0,
                "return_net": net - 1.0,
                "status": "closed" if closed else "open",
            }
        )
        i = j + 1
    return trades, pending_exit
