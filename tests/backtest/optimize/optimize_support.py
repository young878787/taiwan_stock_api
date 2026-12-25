"""最佳化測試共用：純隨機與植入規律的合成市場、執行小工具。"""

from __future__ import annotations

import random
import sys
import threading
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "tests/backtest/service"))

from service_support import CONTRACTS, schema_errors  # noqa: E402, F401
from portfolio_support import make_settings, seed_market  # noqa: E402

from kstock.backtest.optimize.space import resolve_optimization  # noqa: E402
from kstock.backtest.worker.engine import Engine, Finished  # noqa: E402
from kstock.userstate.backtests.spec import OptimizeSpec  # noqa: E402

START = date(2012, 1, 2)


def weekdays(count: int) -> list[date]:
    days, day = [], START
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def market(days: list[date], step, *, symbols: int = 1, seed: int = 0) -> dict:
    """`step(t, rng, history)` 回傳第 t 天的報酬；開盤等於前一日收盤，高低為開收兩端。"""
    items = []
    for i in range(symbols):
        rng, closes, rows = random.Random(f"{seed}-{i}"), [100.0], []
        for t, day in enumerate(days):
            opened = closes[-1]
            close = max(1.0, round(opened * (1 + step(t, rng, closes)), 4))
            rows.append([day.isoformat(), opened, max(opened, close), min(opened, close), close, "twse"])
            closes.append(close)
        items.append({"symbol": f"{1101 + i}", "category": "stock", "rows": rows, "events": []})
    return {"sessions": [day.isoformat() for day in days], "symbols": items}


def noise(t, rng, closes) -> float:
    """沒有任何規律：報酬彼此獨立、期望值 0。"""
    return max(-0.09, min(0.09, rng.gauss(0, 0.015)))


def engine(folder: Path, data: dict, workers: int = 8) -> Engine:
    settings = make_settings(folder)
    seed_market(settings, data)
    return Engine(settings, workers=workers)


def request(days: list[date], space: list[dict], **changes) -> dict:
    base = {
        "schema_version": 2,
        "universe": {"block": "symbols", "params": {"symbols": ["1101"]}},
        "period": {"start": days[0].isoformat(), "end": days[-1].isoformat()},
        "entry": {"block": "ema_cross", "params": {"fast": 5, "slow": 20}},
        "exits": [{"block": "signal_off", "params": {}}],
        **changes.pop("base", {}),
    }
    return {"schema_version": 1, "base": base, "space": space, **changes}


def resolved(document: dict) -> dict:
    return resolve_optimization(OptimizeSpec.model_validate(document), CONTRACTS)


def run(worker: Engine, document: dict, stop: threading.Event | None = None, progress=lambda *_: None) -> Finished:
    return worker.execute("optimization", resolved(document), progress, stop or threading.Event())
