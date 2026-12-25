"""執行一件工作：資料面板留在記憶體，資料版本變了才重建。"""

from __future__ import annotations

import gc
import json
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from kstock.backtest.blocks.evaluate import Evaluator
from kstock.backtest.panel import PanelError, StalePanel, load_panel
from kstock.backtest.worker import optimization, report
from kstock.config.settings import Settings
from kstock.storage.parquet import ParquetStore

Progress = Callable[[int, int, str], None]
_STEPS = ("讀取資料", "計算訊號", "逐日模擬", "整理結果")
_ATTEMPTS = 3
WORKERS = 8  # 最佳化的執行緒數：再多幾乎不會更快，其餘核心留給看盤與採集


class Stopped(RuntimeError):
    """被要求停下（取消、逾時或服務停止）。"""


@dataclass(frozen=True)
class Finished:
    data_version: str
    result: dict[str, Any]
    summary: dict[str, Any]
    trades: dict[str, list] | None = None
    partial: bool = False


def _cost_entries(settings: Settings) -> list[dict]:
    return json.loads((settings.contracts_dir / "cost_schedule.json").read_text(encoding="utf-8"))["entries"]


class Engine:
    def __init__(self, settings: Settings, *, workers: int = WORKERS) -> None:
        self._settings, self._workers = settings, min(workers, os.cpu_count() or 1)
        self._store = ParquetStore(settings_=settings)
        self._evaluator: Evaluator | None = None

    def evaluator(self) -> Evaluator:
        """目前資料版本的面板；換版本時先放掉舊的，記憶體不會同時有兩份。"""
        if self._evaluator is None or self._evaluator.panel.data_version != self._store.data_version():
            self._evaluator = None
            gc.collect()
            self._evaluator = Evaluator(load_panel(self._settings), _cost_entries(self._settings))
        return self._evaluator

    def execute(self, kind: str, spec: Mapping[str, Any], progress: Progress, stop: threading.Event) -> Finished:
        """執行途中正本更新就用新版本重做。"""
        for _ in range(_ATTEMPTS):
            try:
                return (self._optimization if kind == "optimization" else self._backtest)(spec, progress, stop)
            except StalePanel:
                self._evaluator = None
            except MemoryError:
                self._evaluator = None  # 面板與快取是最大的一塊，先放掉才接得了下一件
                raise
        raise PanelError("正本資料持續更新中，請稍後重新送出")

    def _backtest(self, spec: Mapping[str, Any], progress: Progress, stop: threading.Event) -> Finished:
        def step(done: int) -> None:
            if stop.is_set():
                raise Stopped
            progress(done, len(_STEPS), _STEPS[done])

        step(0)
        evaluator = self.evaluator()
        step(1)
        first, last = evaluator.rows(spec["period"]["start"], spec["period"]["end"])
        prepared = evaluator.prepare(spec, first, last)
        step(2)
        outcome = prepared.run()
        step(3)
        built = report.build(evaluator, spec, prepared, outcome, self._settings.contracts_dir)
        return Finished(evaluator.panel.data_version, built.result, built.summary, built.trades)

    def _optimization(self, spec: Mapping[str, Any], progress: Progress, stop: threading.Event) -> Finished:
        progress(0, 0, _STEPS[0])
        evaluator = self.evaluator()
        built = optimization.optimize(evaluator, spec, self._settings.contracts_dir, progress, stop, workers=self._workers)
        if built is None:
            raise Stopped
        return Finished(evaluator.panel.data_version, built.result, built.summary, partial=built.result["partial"])
