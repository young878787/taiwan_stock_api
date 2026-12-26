"""讀策略檔：寫法錯誤在讀行情之前就擋下來，並指出檔案與行號。"""

from __future__ import annotations

import pytest
from strategy_support import entry_only, loaded, write_strategy

from kstock.backtest.strategy.errors import StrategyProblem
from kstock.backtest.strategy.loader import check_order, load

GOOD = """
class Breakout(Strategy):
    stop_loss = 0.1
    entry_n = Int(20, low=10, high=60, step=10)
    exit_n = Int(10, low=5, high=30, step=5)
    surge = Float(1.2, low=1.0, high=2.0, step=0.25)
    shared = Int(5, low=1, high=9)
    unused = Int(5, low=1, high=9)

    def _level(self, close):
        return ta.highest(close, self.entry_n)

    def entry(self, data):
        return (data["close"] > self._level(data["close"])) & (data["volume"] > self.surge * self.shared)

    def exit(self, data):
        return data["close"] < ta.lowest(data["close"], self.exit_n) * self.shared
"""


def test_finds_the_class_its_parameters_and_who_uses_them(tmp_path):
    found = loaded(tmp_path, GOOD)
    assert found.title == "Breakout"
    assert found.uses == {"entry": ("entry_n", "surge", "shared"), "exit": ("exit_n", "shared")}
    assert found.settings == {"stop_loss": 0.1}
    assert set(found.params) == {"entry_n", "exit_n", "surge", "shared", "unused"}
    assert found.params["surge"].candidates() == [1.0, 1.25, 1.5, 1.75, 2.0]
    assert found.params["entry_n"].candidates() == [10, 20, 30, 40, 50, 60]


def test_passing_self_away_counts_as_using_everything(tmp_path):
    body = "def helper(s):\n    return s.a\n\n\nclass S(Strategy):\n    a = Int(1, low=1, high=2)\n    b = Int(1, low=1, high=2)\n\n"
    assert loaded(tmp_path, body + "    def entry(self, data):\n        return data['close'] > helper(self)\n").uses == {"entry": ("a", "b")}


def test_inherited_rules_are_followed_through_the_base_class(tmp_path):
    body = GOOD.replace("class Breakout(Strategy)", "class _Base(Strategy)")
    with pytest.raises(StrategyProblem, match="2 個策略類別"):  # 底線開頭也算，避免猜錯是哪一個
        loaded(tmp_path, body + "\n\nclass Breakout(_Base):\n    pass\n")


@pytest.mark.parametrize(
    ("body", "word"),
    [
        ("class S(Strategy:\n    pass", "第 5 行語法錯誤"),
        ("x = 1", "沒有策略類別"),
        (entry_only("data") + "\n\nclass T(S):\n    pass", "2 個策略類別（S、T）"),
        ("class S(Strategy):\n    pass", "要寫 entry"),
        ("import no_such_module", "第 5 行（載入）：ModuleNotFoundError"),
        ("raise RuntimeError('壞了')", "第 5 行（載入）：RuntimeError: 壞了"),
        (entry_only("data", "stoploss = 0.1"), "沒有 stoploss 這個設定，是不是 stop_loss"),
        (entry_only("data", "stop_loss = -0.1"), "stop_loss 要寫正數，例如 0.1"),
        (entry_only("data", "stop_loss = 0.95"), "stop_loss必須介於"),
        (entry_only("data", "max_hold = 2.5"), "max_hold必須是整數"),
        (entry_only("data", "stale_exit = 0"), "stale_exit必須介於 1～1000"),
        (entry_only("data", "break_even = 0.1"), "沒有 break_even 這個設定，是不是 breakeven"),
        (entry_only("data", "stale_exit = 60\n    stale_exit_gain = False"), "stale_exit_gain 不能單獨停用；不要這種出場請寫 stale_exit = false"),
        (entry_only("data", "profit_lock = 0.3\n    profit_lock_trail = -0.1"), "profit_lock_trail 要寫正數，例如 0.1"),
        (entry_only("data", "timeframe = '15m'"), "timeframe 必須是 1d、1w、1mo"),
        (entry_only("data", "reentry = 'x'"), "reentry 必須是"),
        (entry_only("data", "N = Int(5, low=1, high=9)"), "參數名稱 N"),
        (entry_only("data", "order = Int(5, low=1, high=9)"), "參數不能叫 order"),
        (entry_only("data", "n = Int(5, low=6, high=9)"), "第 6 行（載入）：預設值必須介於 6～9"),
        (entry_only("data", "n = Int(5, low=9, high=6)"), "必須小於 high"),
        (entry_only("data", "n = Int(5.0, low=1, high=6)"), "小數請用 Float"),
        (entry_only("data", "n = Float(5, low=1, high=6, step=0)"), "step 必須大於 0"),
        (entry_only("data", "n = Choice('a', ['b', 'c'])"), "不在 options 裡"),
        (entry_only("data", "ordered = [('a', 'b')]"), "沒有定義的參數 a"),
    ],
)
def test_mistakes_are_explained_with_the_file(tmp_path, body, word):
    path = write_strategy(tmp_path, body)
    with pytest.raises(StrategyProblem) as caught:
        load(path)
    assert word in str(caught.value) and str(path) in str(caught.value)


def test_missing_file(tmp_path):
    with pytest.raises(StrategyProblem, match="找不到策略檔"):
        load(tmp_path / "strategy.py")


def test_order_between_parameters():
    check_order([("fast", "slow")], {"fast": 3, "slow": 8})
    with pytest.raises(StrategyProblem, match="fast（8）必須小於 slow（8）"):
        check_order([("fast", "slow")], {"fast": 8, "slow": 8})
