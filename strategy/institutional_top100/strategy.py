"""範例：法人買超排名，市值前 100 名。示範法人資料與跌出排名就賣；不是投資建議。"""

from kstock.backtest.strategy import Int, Strategy, ta


class InstitutionalBuying(Strategy):
    rank_out = 30  # 跌出前 30 名就賣

    trend = Int(60, low=20, high=120, step=20)
    days = Int(20, low=5, high=40, step=5)

    def entry(self, data):
        """只在股價高於均線時持有。"""
        return data["close"] > ta.mean(data["close"], self.trend)

    def rank(self, data):
        """外資加投信的買超占成交量的比例，越高越先買。"""
        bought = ta.total(data["foreign_net"] + data["trust_net"], self.days)
        return bought / ta.total(data["volume"], self.days)
