"""用 Python 類別寫回測策略（ADR 0017）：`from kstock.backtest.strategy import Float, Int, Strategy, ta`。

策略檔由 `kbt` 指令載入：`loader` 讀檔與檢查 → `convert` 轉成引擎的積木 → `guard` 檢查輸出與偷看未來。
網頁與 API 不載入這個套件。
"""

from kstock.backtest.strategy.base import Strategy
from kstock.backtest.strategy.params import Choice, Float, Int
from kstock.backtest.strategy import ta

__all__ = ["Choice", "Float", "Int", "Strategy", "ta"]
