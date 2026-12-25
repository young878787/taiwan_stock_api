"""突破：收盤創新高且放量就買，跌破前低就賣。買賣規則寫在這個檔案，股票與期間寫在 config.toml。"""

from kstock.backtest.strategy import Float, Int, Strategy, ta


class MyStrategy(Strategy):
    timeframe = "1d"  # 1d 日線／1w 週線／1mo 月線
    stop_loss = 0.10  # 跌 10% 停損；另有 take_profit、trailing_stop、max_hold、rank_out

    # 參數：第一個數字是回測用的值，low～high 與 step 是最佳化要試的範圍
    entry_n = Int(20, low=10, high=60, step=10)
    exit_n = Int(10, low=5, high=30, step=5)
    surge = Float(1.2, low=1.0, high=2.0, step=0.25)

    def entry(self, data):
        """回傳「條件成立中」：data["close"] 是 日期 × 股票 的矩陣，一次算完全部股票。"""
        close, volume = data["close"], data["volume"]
        breakout = close > ta.highest(ta.lag(close, 1), self.entry_n)  # lag 1：和「昨天以前」的高點比
        return breakout & (volume > self.surge * ta.mean(volume, 20))

    def exit(self, data):
        """成立就賣；整個省略時，改成進場條件不再成立就賣。"""
        close = data["close"]
        return close < ta.lowest(ta.lag(close, 1), self.exit_n)

    def rank(self, data):
        """名額不足時先買分數高的；只和當天在名單內的股票比。"""
        return data["close"] / ta.lag(data["close"], 60)
