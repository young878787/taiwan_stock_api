"""EMA 交叉：短天期均線在長天期均線之上就持有。買賣規則寫在這個檔案，股票與期間寫在 config.toml。"""

from kstock.backtest.strategy import Int, Strategy, ta


class MyStrategy(Strategy):
    timeframe = "1d"  # 1d 日線／1w 週線／1mo 月線
    stop_loss = 0.10  # 跌 10% 停損；另有 take_profit、trailing_stop、max_hold

    # 參數：第一個數字是回測用的值，low～high 與 step 是最佳化要試的範圍
    fast = Int(10, low=5, high=20, step=5)
    slow = Int(40, low=20, high=80, step=20)
    ordered = [("fast", "slow")]  # fast 必須小於 slow

    def entry(self, data):
        """回傳「條件成立中」：data["close"] 是 日期 × 股票 的矩陣，一次算完全部股票。

        沒有寫 exit，所以條件不再成立就賣。
        """
        close = data["close"]
        return ta.ema(close, self.fast) > ta.ema(close, self.slow)
