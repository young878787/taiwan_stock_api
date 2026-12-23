"""tests/serving 共用：以正式儲存層寫入測試正本、契約 Schema 驗證器、分塊讀取。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import polars as pl
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from kstock.models.schema import TABLE_DTYPES
from kstock.serving import decode_kbr1, load_meta

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"


def api_validator(name: str) -> Draft202012Validator:
    docs = [json.loads(p.read_text(encoding="utf-8")) for p in (CONTRACTS / "api").glob("*.schema.json")]
    registry = Registry().with_resources([(d["$id"], Resource.from_contents(d)) for d in docs])
    schema = json.loads((CONTRACTS / "api" / f"{name}.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER)


def bars(symbol: str, dates: list[date], close: list[float | None] | None = None, market: str = "TSE") -> pl.DataFrame:
    close = close if close is not None else [100.0 + i for i in range(len(dates))]
    return pl.DataFrame(
        {
            "symbol": [symbol] * len(dates),
            "market": [market] * len(dates),
            "date": dates,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume_shares": [0 if c is None else 1000 * (i + 1) for i, c in enumerate(close)],
            "turnover_twd": [0.0 if c is None else 123456.0 * (i + 1) for i, c in enumerate(close)],
            "trade_count": [1] * len(dates),
            "source": ["finmind"] * len(dates),
        },
        schema=TABLE_DTYPES["daily"],
    )


def instrument(*rows: dict) -> pl.DataFrame:
    base = {
        "name": None,
        "market": "TSE",
        "industry": None,
        "list_date": None,
        "delist_date": None,
        "status": "active",
        "snapshot_date": date(2026, 12, 1),
    }
    return pl.DataFrame([{**base, **r} for r in rows], schema=TABLE_DTYPES["instrument"])


def chunk_path(serve: Path, chunk: dict) -> Path:
    assert chunk["url"].startswith("/serve/")
    return serve / chunk["url"].removeprefix("/serve/")


def chunks_by_part(serve: Path, symbol: str) -> dict[str, dict]:
    return {c["part"]: c for c in load_meta(serve, symbol)["chunks"]}


def decoded_rows(serve: Path, symbol: str) -> pl.DataFrame:
    """meta 指到的分塊解碼後依日期串接。"""
    frames = [decode_kbr1(chunk_path(serve, c).read_bytes()) for c in load_meta(serve, symbol)["chunks"]]
    return pl.concat(frames).sort("date")


def snapshot(serve: Path) -> dict[str, tuple[int, int]]:
    """相對路徑 → (inode, mtime_ns)；原子替換會換 inode。"""
    return {
        p.relative_to(serve).as_posix(): (p.stat().st_ino, p.stat().st_mtime_ns)
        for p in serve.rglob("*")
        if p.is_file()
    }
