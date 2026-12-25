"""期間切分：搜尋期、保留期、滾動驗證的各段。都以列號表示，頭尾皆含。"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from kstock.backtest.optimize.space import add_years

MIN_ROWS = 200  # 搜尋期少於這麼多交易日就沒有意義
Rows = tuple[int, int]


@dataclass(frozen=True)
class Window:
    train: Rows
    test: Rows


@dataclass(frozen=True)
class Plan:
    search: Rows
    holdout: Rows | None
    windows: list[Window]


def _before(days: list[date], day: date) -> int:
    """`day` 之前的最後一列。"""
    return bisect_left(days, day) - 1


def split(days: list[date], first: int, last: int, validation: Mapping[str, Any]) -> Plan | None:
    """`days`：面板的全部交易日。搜尋期太短時為 None。

    滾動驗證只用搜尋期，保留期完全不參與選參數。最後一段測試期不滿一半就不列。
    """
    years = validation["holdout_years"]
    end = bisect_right(days, add_years(days[last], -years)) - 1  # 往前推 N 年的那一天仍屬搜尋期
    search, holdout = ((first, last), None) if years == 0 else ((first, end), (end + 1, last))
    if search[1] - search[0] + 1 < MIN_ROWS:
        return None

    windows = []
    start, stop = days[first], days[search[1]]
    train, test = validation["train_years"], validation["test_years"]
    step = 0
    while validation["walk_forward"]:
        begin = add_years(start, step)
        middle, finish = add_years(start, step + train), add_years(start, step + train + test)
        half = middle + (finish - middle) / 2
        if half > stop:
            break
        last_test = min(_before(days, finish), search[1])
        windows.append(Window((bisect_left(days, begin), _before(days, middle)), (bisect_left(days, middle), last_test)))
        step += test
    return Plan(search, holdout, windows)
