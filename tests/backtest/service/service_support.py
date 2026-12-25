"""回測服務與 API 測試共用：小市場、策略設定、契約驗證。"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

REPO = Path(__file__).resolve().parents[3]
CONTRACTS = REPO / "contracts"
for folder in ("tests/server", "tests/backtest/portfolio"):
    sys.path.insert(0, str(REPO / folder))

from portfolio_market import seed_everything, sessions  # noqa: E402

from kstock.backtest.blocks.check import resolve  # noqa: E402
from kstock.config.settings import Settings  # noqa: E402
from kstock.userstate.backtests.spec import StrategySpecV2  # noqa: E402

DAYS: list[date] = sessions()
START, END = DAYS[0].isoformat(), DAYS[-1].isoformat()


def strategy(**changes) -> dict:
    """單檔 EMA 交叉；`changes` 直接覆寫最上層欄位。"""
    return {
        "schema_version": 2,
        "universe": {"block": "symbols", "params": {"symbols": ["1101"]}},
        "period": {"start": START, "end": END},
        "entry": {"block": "ema_cross", "params": {"fast": 3, "slow": 8}},
        "exits": [{"block": "signal_off", "params": {}}],
        **changes,
    }


def portfolio(**changes) -> dict:
    return strategy(
        **{
            "universe": {"block": "all_common", "params": {}},
            "ranking": {"block": "momentum", "params": {"days": 10}},
            "portfolio": {"max_positions": 4},
            "capital_twd": 10_000_000.0,
            **changes,
        }
    )


def resolved(document: dict) -> dict:
    return resolve(StrategySpecV2.model_validate(document), CONTRACTS)


def seeded(tmp_path: Path) -> Settings:
    settings = Settings(project_root=REPO, data_dir=tmp_path / "data")
    seed_everything(settings)
    return settings


def _registry() -> Registry:
    schemas = [json.loads(path.read_text(encoding="utf-8")) for path in CONTRACTS.rglob("*.schema.json")]
    return Registry().with_resources([(schema["$id"], Resource.from_contents(schema)) for schema in schemas])


_REGISTRY = _registry()


def schema_errors(name: str, document: object) -> list[str]:
    schema = json.loads((CONTRACTS / f"{name}.schema.json").read_text(encoding="utf-8"))
    found = Draft202012Validator(schema, registry=_REGISTRY).iter_errors(document)
    return [f"{list(error.absolute_path)}: {error.message[:300]}" for error in found]
