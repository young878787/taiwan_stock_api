"""`kbt` 測試共用：隔離的專案資料夾、執行指令、確認過程中沒有連資料庫。"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
for folder in ("tests/backtest/strategy", "tests/backtest/optimize", "tests/backtest/service"):
    sys.path.insert(0, str(REPO / folder))

from conftest import ensure_user  # noqa: E402
from optimize_support import market, noise, weekdays  # noqa: E402, F401
from portfolio_support import seed_market  # noqa: E402, F401
from service_support import schema_errors  # noqa: E402, F401
from strategy_support import CONTRACTS, TWINS, entry_only, seed_everything, write_strategy  # noqa: E402, F401

from kstock import db  # noqa: E402
from kstock.backtest.blocks.check import resolve  # noqa: E402
from kstock.backtest.cli.main import main  # noqa: E402
from kstock.backtest.optimize.space import resolve_optimization  # noqa: E402
from kstock.backtest.worker.service import Worker  # noqa: E402
from kstock.config.settings import Settings  # noqa: E402
from kstock.userstate import UserStates  # noqa: E402
from kstock.userstate.backtests.spec import OptimizeSpec, StrategySpec  # noqa: E402

ALL = 'max_positions = 4\ncapital_twd = 10_000_000\n[stocks]\nsymbols = "all"\n[period]\nstart = "2020-01-01"\n'
MOMENTUM = """
class Momentum(Strategy):
    stop_loss = 0.08
    days = Int(10, low=5, high=20, step=5)
    leave = Int(5, low=3, high=9, step=2)

    def entry(self, data):
        return (data["close"] > ta.mean(data["close"], self.days)) & (data["volume"] > 0)

    def exit(self, data):
        return data["close"] < ta.lowest(ta.lag(data["close"], 1), self.leave)

    def rank(self, data):
        return data["close"] / ta.lag(data["close"], self.leave)
"""


@dataclass
class Done:
    code: int
    out: str
    err: str

    def json(self) -> dict:
        assert self.code == 0, self.err
        return json.loads(self.out)


class Kbt:
    """在暫存的專案資料夾執行指令；連資料庫一律失敗（V2）。"""

    def __init__(self, root: Path, data: Path, capsys, monkeypatch) -> None:
        self.settings = Settings(project_root=root, data_dir=data, contracts_dir=CONTRACTS)
        self.root, self._capsys, self._monkeypatch = root, capsys, monkeypatch

    def write(self, name: str, body: str, config: str = ALL) -> Path:
        folder = self.root / "strategy" / name
        write_strategy(folder, body)
        (folder / "config.toml").write_text(config, encoding="utf-8")
        return folder

    def __call__(self, *argv: str) -> Done:
        def refuse(*_, **__):
            raise AssertionError("kbt 不得連資料庫")

        self._capsys.readouterr()
        with self._monkeypatch.context() as patch:
            patch.setattr(db.Database, "__init__", refuse)
            try:
                code = main([str(a) for a in argv], self.settings)
            except SystemExit as exc:  # argparse
                code = exc.code
        found = self._capsys.readouterr()
        return Done(code, found.out, found.err)

    @property
    def runs(self) -> list[Path]:
        return sorted(p for p in (self.settings.data_dir / "backtests").glob("*") if p.name != ".checks")


_MARKET: dict[str, Settings] = {}


def saved_market(tmp_path_factory) -> Settings:
    """整個測試程序共用一份人工行情，只讀。"""
    if "one" not in _MARKET:
        settings = Settings(project_root=REPO, data_dir=tmp_path_factory.mktemp("cli") / "data")
        seed_everything(settings)
        _MARKET["one"] = settings
    return _MARKET["one"]


def link_market(source: Settings, data: Path) -> Path:
    """共用唯讀的行情，結果各自分開。"""
    data.mkdir(parents=True, exist_ok=True)
    (data / "normalized").symlink_to(source.normalized_dir, target_is_directory=True)
    return data


def through_the_service(settings: Settings, kind: str, document: dict) -> tuple[dict, dict]:
    """同樣的設定用內建積木走回測服務：佇列 → Worker → 結果與交易明細。"""
    user = UserStates(settings).of(ensure_user(settings).id)
    if kind == "backtest":
        spec = resolve(StrategySpec.model_validate(document), CONTRACTS)
    else:
        spec = resolve_optimization(OptimizeSpec.model_validate(document), CONTRACTS)
    job, *_ = user.backtests.submit(kind, spec, name="", spec_hash="0" * 64, data_version="2020-12-29+00000000", request_id="r")
    assert Worker(settings).run_once()
    found = user.backtests.get(job)
    assert found["state"] == "done", found["error"]
    return found["result"], user.backtests.trades(job)[1]
