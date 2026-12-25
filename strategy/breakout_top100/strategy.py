"""範例：放量突破加停損，市值前 100 名。示範 exit、rank、停損與選擇參數；不是投資建議。"""

from kstock.backtest.strategy import Choice, Float, Int, Strategy, ta


class Breakout(Strategy):
    stop_loss = Float(0.10, low=0.05, high=0.20, step=0.05)  # 停損幅度也可以最佳化

    entry_n = Int(20, low=10, high=60, step=10)
    surge = Float(1.2, low=1.0, high=2.0, step=0.25)
    exit_n = Int(10, low=5, high=30, step=5)
    first = Choice("momentum", ["momentum", "volume"])  # 名額不足時先買哪一種

    def entry(self, data):
        close, volume = data["close"], data["volume"]
        breakout = close > ta.highest(ta.lag(close, 1), self.entry_n)
        return breakout & (volume > self.surge * ta.mean(volume, 20))

    def exit(self, data):
        close = data["close"]
        return close < ta.lowest(ta.lag(close, 1), self.exit_n)

    def rank(self, data):
        if self.first == "momentum":
            return data["close"] / ta.lag(data["close"], 60)
        return data["volume"] / ta.mean(data["volume"], 20)
