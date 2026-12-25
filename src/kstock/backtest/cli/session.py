"""一次執行：讀行情 → 檢查策略 → 補齊設定 → 交給引擎計算。

引擎與網頁的回測服務是同一份（`worker.engine.Engine`）。策略轉成的積木寫進暫存資料夾裡的積木目錄，
用 `Settings.contracts_dir` 指過去，所以引擎與 `contracts/` 都不必改。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from kstock.backtest.blocks import catalog, check
from kstock.backtest.cli.config import Request, explain
from kstock.backtest.cli.text import Say
from kstock.backtest.panel import PanelError
from kstock.backtest.strategy import guard
from kstock.backtest.strategy.convert import Converted
from kstock.backtest.strategy.errors import StrategyProblem
from kstock.backtest.worker.engine import WORKERS, Engine, Finished
from kstock.config.settings import Settings
from kstock.userstate.backtests.spec import StrategySpec

CHECKS_DIR = ".checks"  # data/backtests/ 底下；通過的檢查紀錄，刪掉只會重做
_ATTEMPTS = 3


@dataclass(frozen=True)
class Ready:
    """檢查通過、設定補齊，可以計算。"""

    spec: dict[str, Any]
    data_version: str
    notes: list[str]
    reused: bool  # 檢查沿用先前的結果


def backtests_dir(settings: Settings) -> Path:
    return settings.data_dir / "backtests"


class Session:
    """用 `open_session` 建立；離開時移除登錄的積木與暫存資料夾。"""

    def __init__(self, settings: Settings, request: Request, contracts: Path, say: Say, workers: int) -> None:
        self.settings, self.request, self.say = settings, request, say
        self.contracts = contracts
        self.engine = Engine(replace(settings, contracts_dir=contracts), workers=workers)
        self.converted = Converted(request.definition, request.universe)

    # ------------------------------------------------------------ 準備

    def validate(self, document: Mapping[str, Any]) -> StrategySpec:
        try:
            return StrategySpec.model_validate(document)
        except ValidationError as exc:
            raise explain(exc, self.request) from None

    def document(self, start: str, end: str) -> dict[str, Any]:
        return self.request.document(self.converted.rules(self.request.values, self.request.exits), start, end)

    def ready(self, variants: tuple[Mapping[str, Any], ...] = ()) -> Ready:
        """`variants`：除了設定的參數，還要一起檢查的其他組參數（最佳化會跑到的選項）。"""
        request = self.request
        self.validate(self.document(request.start, request.end or request.start))  # 格式錯誤不必等讀完行情才說
        self.say("讀取行情")
        try:
            evaluator = self.engine.evaluator()
        except PanelError as exc:
            raise StrategyProblem(
                f"{exc}（找的是 {self.settings.normalized_dir}）。行情在別的資料夾時，請設定環境變數 KSTOCK_DATA_DIR"
            ) from None
        panel = evaluator.panel
        end = request.end or panel.days[-1].isoformat()
        spec = self.document(request.start, end)
        rows = evaluator.rows(request.start, end)
        found, reused = [], True
        for values in (request.values, *variants):
            inspection, known = self._inspect(evaluator, values, rows)
            found.append(inspection)
            reused &= known
        # 讀到的欄位取聯集：不同選項可能讀不同的欄位
        self.converted.seal({name: sorted({f for i in found for f in i.fields[name]}) for name in self.converted.methods})
        self._publish()
        try:
            resolved = check.resolve(self.validate(spec), self.contracts)
        except check.SpecError as exc:
            raise explain(exc, request) from None
        return Ready(resolved, panel.data_version, found[0].notes, reused)

    def _inspect(self, evaluator: Any, values: Mapping[str, Any], rows: tuple[int, int]) -> tuple[guard.Inspection, bool]:
        """通過的結果記下來：策略、參數、宇宙、期間與資料都沒變就不重做。"""
        request, panel = self.request, evaluator.panel
        key = json.dumps(
            [guard.VERSION, check.RULES_VERSION, request.definition.sha256, request.universe, dict(values),
             panel.days[rows[0]].isoformat(), panel.days[rows[1]].isoformat(), panel.data_version],
            sort_keys=True, ensure_ascii=False,
        )
        path = backtests_dir(self.settings) / CHECKS_DIR / f"{hashlib.sha256(key.encode()).hexdigest()}.json"
        if path.is_file():
            try:
                known = json.loads(path.read_text(encoding="utf-8"))
                return guard.Inspection(known["fields"], known["notes"]), True
            except (json.JSONDecodeError, KeyError):
                self.say(f"檢查紀錄 {path.name} 無法讀取，重新檢查")
        # 換一份：前一組參數記錄到的欄位不能算到這一組，封存過的也不能再記錄
        fresh = Converted(request.definition, request.universe)
        inspection = guard.inspect_strategy(fresh, evaluator, request.universe, values, rows, self.say)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(vars(inspection), ensure_ascii=False), encoding="utf-8")
        return inspection, False

    def universe_label(self) -> str:
        return check.universe_label(self.request.universe, check.load_catalog(self.contracts))

    def confirm(self, values: Mapping[str, Any], spec: Mapping[str, Any]) -> None:
        """最佳化選出的參數也要通過同樣的檢查，才能拿給使用者看。"""
        evaluator = self.engine.evaluator()
        self._inspect(evaluator, values, evaluator.rows(spec["period"]["start"], spec["period"]["end"]))

    def _publish(self) -> None:
        """登錄積木並產生暫存的積木目錄；重做時蓋掉前一次的。"""
        self.converted.register()
        text = json.dumps(catalog.build_catalog(), ensure_ascii=False)
        (self.contracts / catalog.FILE_NAME).write_text(text, encoding="utf-8")
        check.load_catalog.cache_clear()

    # ------------------------------------------------------------ 計算

    def backtest(self) -> tuple[Ready, Finished]:
        return self.stable(lambda ready: self.engine.execute("backtest", ready.spec, self._progress, threading.Event()))

    def _progress(self, done: int, total: int, label: str) -> None:
        self.say(label)

    def stable(self, work: Callable[[Ready], Finished], variants: tuple[Mapping[str, Any], ...] = ()) -> tuple[Ready, Finished]:
        """計算途中正本更新時引擎會改用新版本；檢查是對舊版本做的，所以整個重來。"""
        for _ in range(_ATTEMPTS):
            ready = self.ready(variants)
            finished = work(ready)
            if finished.data_version == ready.data_version:
                return ready, finished
            self.say("行情剛更新，用新的資料重做")
        raise StrategyProblem("行情持續更新中，請稍後再執行")


@contextmanager
def open_session(settings: Settings, request: Request, say: Say, *, workers: int = WORKERS) -> Iterator[Session]:
    with tempfile.TemporaryDirectory(prefix="kbt-") as folder:
        contracts = Path(folder)
        for path in settings.contracts_dir.glob("*.json"):
            shutil.copyfile(path, contracts / path.name)
        session = Session(settings, request, contracts, say, workers)
        try:
            yield session
        finally:
            session.converted.unregister()
            check.load_catalog.cache_clear()
