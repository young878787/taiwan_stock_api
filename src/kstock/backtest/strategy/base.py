"""策略類別的基底。一個 `strategy.py` 寫一個子類別。"""

from __future__ import annotations

from typing import Any

from kstock.backtest.strategy.errors import StrategyProblem


class Strategy:
    """買賣規則。必須寫 `entry(self, data)`；`exit(self, data)`、`rank(self, data)` 與 `weight(self, data)` 選配。

    - `entry`：回傳布林矩陣「條件成立中」。有名額時，條件還成立就會買。
    - `exit`：回傳布林矩陣「該賣」。沒有寫時，進場條件不再成立就賣。
    - `rank`：回傳分數矩陣，名額不足時先買分數高的；NaN 不買。
    - `weight`：回傳倍數矩陣，1 是平均分配的一份、0.5 是半份，看訊號日的值；NaN 或 ≤ 0 不買。
    """

    timeframe = "1d"  # 1d／1w／1mo；週、月只影響 entry，其他方法仍是日資料
    reentry = "after_reset"  # 停損、停利、到期賣出後：after_reset 等進場條件消失過才再買；immediate 條件還在就能再買

    # 出場設定；None 代表不用。比率寫正數：跌 10% 停損是 0.10
    stop_loss: Any = None
    take_profit: Any = None
    trailing_stop: Any = None
    max_hold: Any = None  # 交易日
    rank_out: Any = None  # 跌出這個名次就賣，要搭配 rank

    # 以下都在收盤判斷；沒有寫附屬參數時用註解裡的預設值
    breakeven: Any = None  # 曾漲過這個幅度，之後收盤跌回保本線（含成本）就賣
    stale_exit: Any = None  # 抱滿這麼多交易日、最高漲幅仍不到 stale_exit_gain，收盤一回到保本線就賣
    stale_exit_gain: Any = None  # 0.05
    profit_lock: Any = None  # 曾漲過這個幅度，之後收盤從最高價回落 profit_lock_trail 就賣
    profit_lock_trail: Any = None  # 0.12
    atr_stop: Any = None  # 收盤跌破「成本 − 倍數 × 訊號日 ATR」
    atr_stop_days: Any = None  # 20
    atr_trail: Any = None  # 收盤跌破「最高價 − 倍數 × 當日 ATR」
    atr_trail_days: Any = None  # 20
    time_exit: Any = None  # 抱滿這麼多交易日、獲利仍低於 time_exit_gain 就賣
    time_exit_gain: Any = None  # 0.0

    ordered: list[tuple[str, str]] = []  # 參數的大小關係，例 [("fast", "slow")] 代表 fast 必須小於 slow

    def __setattr__(self, name: str, value: object) -> None:
        raise StrategyProblem(f"不能在 self 上存資料（self.{name}）：每次計算都是新的物件，最佳化時還會同時計算很多組")
