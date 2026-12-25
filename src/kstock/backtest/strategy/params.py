"""策略參數：預設值供回測使用，範圍與間隔供檢查與最佳化使用。

在 `entry`、`exit`、`rank` 裡寫 `self.<名稱>` 拿到的是數值，不是這裡的物件。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from kstock.backtest.blocks.base import Param
from kstock.backtest.blocks.check import SpecError, param_value
from kstock.backtest.strategy.errors import StrategyProblem
from kstock.userstate.backtests.catalog import BlockParam, Choice as Option


@dataclass(frozen=True)
class Parameter:
    type: str  # int／float／choice
    default: Any
    low: float | None = None
    high: float | None = None
    step: float | None = None
    options: tuple[str, ...] = ()

    def __get__(self, instance: object, owner: type | None = None) -> Parameter:
        if instance is None:
            return self
        raise StrategyProblem("用到一個檢查時沒有發現的參數；請直接寫 self.<參數名稱>，不要用 getattr 之類的方式取得")

    def as_block_param(self, name: str) -> Param:
        choices = tuple((option, option) for option in self.options) or None
        return Param(name, self.type, self.default, self.low, self.high, self.step, None, choices)

    def check(self, name: str, value: object) -> Any:
        """型別與範圍；規則與網頁的積木參數是同一份。"""
        model = BlockParam(
            name="value", title=name, type=self.type, default=self.default, min=self.low, max=self.high, step=self.step,
            unit=None, choices=[Option(value=o, title=o) for o in self.options] or None, description="",
        )
        try:
            return param_value(value, model, ())
        except SpecError as exc:
            raise StrategyProblem(exc.reason) from None

    def candidates(self) -> list:
        """最佳化要試的值：從 low 起每次加 step，不超過 high。"""
        if self.options:
            return list(self.options)
        count = int((self.high - self.low) / self.step + 1e-9) + 1
        values = [self.low + i * self.step for i in range(count)]
        return [int(v) for v in values] if self.type == "int" else [round(v, 10) for v in values]


def _number(kind: str, default: float, low: float, high: float, step: float) -> Parameter:
    if not low < high:
        raise StrategyProblem(f"low（{low}）必須小於 high（{high}）")
    if not step > 0:
        raise StrategyProblem(f"step 必須大於 0，收到 {step}")
    found = Parameter(kind, default, low, high, step)
    found.check("預設值", default)
    return found


def Int(default: int, *, low: int, high: int, step: int = 1) -> Parameter:
    """整數參數。"""
    if any(isinstance(v, bool) or not isinstance(v, int) for v in (default, low, high, step)):
        raise StrategyProblem("Int 的預設值、low、high、step 都必須是整數；小數請用 Float")
    return _number("int", default, low, high, step)


def Float(default: float, *, low: float, high: float, step: float) -> Parameter:
    """小數參數。"""
    if any(isinstance(v, bool) or not isinstance(v, int | float) for v in (default, low, high, step)):
        raise StrategyProblem("Float 的預設值、low、high、step 都必須是數字")
    return _number("float", float(default), float(low), float(high), float(step))


def Choice(default: str, options: Sequence[str]) -> Parameter:
    """從幾個名稱中選一個。"""
    options = tuple(options)
    if len(options) < 2 or len(set(options)) != len(options) or not all(isinstance(o, str) for o in options):
        raise StrategyProblem("Choice 的 options 要有 2 個以上不重複的文字")
    if default not in options:
        raise StrategyProblem(f"Choice 的預設值 {default!r} 不在 options 裡")
    return Parameter("choice", default, options=options)
