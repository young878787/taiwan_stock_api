"""策略或設定有問題：訊息直接給使用者看，不附引擎的 traceback。"""

from __future__ import annotations

import difflib
import traceback
from collections.abc import Iterable
from pathlib import Path


class StrategyProblem(ValueError):
    """訊息要寫明是哪個檔案、哪一欄或哪一行。"""


def suggest(name: str, known: Iterable[str]) -> str:
    """拼錯時的提示；沒有相近的就列出全部。"""
    known = list(known)
    close = difflib.get_close_matches(name, known, n=1)
    return f"是不是 {close[0]}？" if close else f"可用：{'、'.join(known)}"


def code_problem(path: Path, where: str, exc: BaseException) -> StrategyProblem:
    """策略程式拋出的例外 → 指到策略檔自己的行號（引擎與套件內部的位置對使用者沒有幫助）。"""
    if isinstance(exc, SyntaxError) and exc.filename == str(path):
        return StrategyProblem(f"{path} 第 {exc.lineno} 行語法錯誤：{exc.msg}")
    lines = [frame.lineno for frame in traceback.extract_tb(exc.__traceback__) if frame.filename == str(path)]
    at = f"{path} 第 {lines[-1]} 行（{where}）" if lines else f"{path}（{where}）"
    detail = str(exc) if isinstance(exc, StrategyProblem) else f"{type(exc).__name__}: {exc}"
    return StrategyProblem(f"{at}：{detail}")
