"""使用者狀態測試共用：契約 Schema 驗證器與範例讀取（模組名唯一，避免與其他測試資料夾撞名）。"""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from conftest import ensure_user

from kstock.config.settings import Settings
from kstock.userstate import (
    DrawingOpsRequest,
    DrawingOpsResponse,
    DrawingSet,
    Layout,
    UserStates,
    UserStateStore,
    Watchlist,
)
from kstock.userstate.backtests.job import BacktestJob
from kstock.userstate.backtests.result import BacktestResult, OptimizeResult
from kstock.userstate.backtests.spec import OptimizeSpec, StrategySpec

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"

# (Schema 相對路徑, 範例資料夾, 對應模型)
CASES = {
    "drawing": ("drawing.schema.json", "drawing", DrawingSet),
    "drawing_ops_request": ("api/drawing_ops_request.schema.json", "api/drawing_ops_request", DrawingOpsRequest),
    "drawing_ops_response": ("api/drawing_ops_response.schema.json", "api/drawing_ops_response", DrawingOpsResponse),
    "layout": ("api/layout.schema.json", "api/layout", Layout),
    "watchlist": ("api/watchlist.schema.json", "api/watchlist", Watchlist),
    "backtest_job": ("api/backtest_job.schema.json", "api/backtest_job", BacktestJob),
    "backtest_result": ("api/backtest_result.schema.json", "api/backtest_result", BacktestResult),
    "strategy_spec": ("strategy_spec.schema.json", "strategy_spec", StrategySpec),
    "optimize_spec": ("optimize_spec.schema.json", "optimize_spec", OptimizeSpec),
    "optimize_result": ("api/optimize_result.schema.json", "api/optimize_result", OptimizeResult),
}


def open_store(settings: Settings, username: str = "owner", **kwargs) -> UserStateStore:
    return UserStates(settings, **kwargs).of(ensure_user(settings, username).id)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _registry() -> Registry:
    paths = [*CONTRACTS.glob("*.schema.json"), *(CONTRACTS / "api").glob("*.schema.json")]
    docs = [load_json(p) for p in paths]
    return Registry().with_resources([(d["$id"], Resource.from_contents(d)) for d in docs])


_VALIDATORS = {
    name: Draft202012Validator(
        load_json(CONTRACTS / schema), registry=_registry(), format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    for name, (schema, _, _) in CASES.items()
}


def schema_errors(name: str, doc) -> list[str]:
    return [e.message for e in _VALIDATORS[name].iter_errors(doc)]


def example(name: str, filename: str) -> dict:
    return load_json(CONTRACTS / "examples" / CASES[name][1] / filename)


def example_files(prefix: str) -> list[tuple[str, str]]:
    return [
        (name, path.name)
        for name, (_, folder, _) in CASES.items()
        for path in sorted((CONTRACTS / "examples" / folder).glob(f"{prefix}_*.json"))
    ]
