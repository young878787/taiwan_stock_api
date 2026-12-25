"""範例：EMA 交叉，指定股票。示範最少要寫什麼；不是投資建議。"""

from kstock.backtest.strategy import Int, Strategy, ta


class EmaCross(Strategy):
    fast = Int(10, low=5, high=20, step=5)
    slow = Int(60, low=20, high=120, step=20)
    ordered = [("fast", "slow")]

    def entry(self, data):
        close = data["close"]
        return ta.ema(close, self.fast) > ta.ema(close, self.slow)
