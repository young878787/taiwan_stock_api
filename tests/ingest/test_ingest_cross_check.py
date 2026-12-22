"""`cross_check`：重抓官方表覆寫更正、與 FinMind 比對、差異報告。"""

from __future__ import annotations

import io
import json
from dataclasses import replace
from datetime import date

import httpx
import polars as pl
import pytest
from conftest import make_daily_bars
from ingest_support import DAY, LOW_FLOORS, Env, at

from kstock.adapters.finmind import FinMindAdapter
from kstock.ingest.chips import institutional, margin
from kstock.ingest.daily_prices import prices
from kstock.ingest.job import IngestState
from kstock.ingest.reconcile import cross_check
from kstock.obs import UpstreamNotReady, setup_logging, shutdown_logging

SECRET = "fm-secret-token-123"
NEXT_DAY = date(2026, 12, 22)


@pytest.fixture
def env(test_settings, monkeypatch) -> Env:
    """DAY 的資料已由各工作入庫（價量仍是暫值），現在是次一交易日 08:00。"""
    monkeypatch.delenv("FINMIND_TOKEN", raising=False)
    env = Env(replace(test_settings, finmind_token=""))
    prices(env.ctx(), floors=LOW_FLOORS)
    institutional(env.ctx(), floors=LOW_FLOORS)
    margin(env.ctx(), floors=LOW_FLOORS)
    env.replay.calls.clear()
    env.now = at(NEXT_DAY, "08:00")
    return env


def _run(env: Env, **kwargs):
    return cross_check(env.ctx(), floors=LOW_FLOORS, **kwargs)


def _report(env: Env) -> dict:
    return json.loads((env.settings.data_dir / "quality" / f"cross_check-{DAY}.json").read_text(encoding="utf-8"))


def _revise_volume(payload, _):
    table = next(t for t in payload["tables"] if (t.get("fields") or [None])[0] == "證券代號")
    next(r for r in table["data"] if r[0] == "2330")[2] = "28,841,999"
    return payload


def test_no_difference(env):
    result = _run(env)
    assert result.detail["mismatch"] == 0 and result.detail["finmind"] == "skipped:no_token"
    assert result.changed_symbols == frozenset()
    assert _report(env)["official"] == []
    assert IngestState.load(env.settings) == IngestState(final_through=DAY)


def test_official_revision_overwrites_and_is_counted(env):
    env.replay.overrides["twse/mi_index"] = _revise_volume
    result = _run(env)
    assert env.row("daily", "2330")["volume_shares"] == 28_841_999
    assert (result.detail["mismatch"], result.detail["official_conflicts"]) == (1, 1)
    assert result.changed_symbols == frozenset({"2330"})
    assert _report(env)["official"] == [{
        "table": "daily", "market": "TSE", "symbol": "2330", "old_source": "twse",
        "fields": {"volume_shares": {"old": 28_841_692, "new": 28_841_999}}}]


def test_conflict_with_a_finmind_row_is_overridden(env):
    row = env.rows("daily").filter(pl.col("symbol") == "2330")
    path = env.store.normalized_dir / "daily" / "year=2026" / "data.parquet"
    others = pl.read_parquet(path).filter(pl.col("symbol") != "2330")
    path.unlink()
    env.store.write_normalized("daily", others)
    env.store.write_normalized("daily", row.with_columns(
        pl.lit("finmind").alias("source"), pl.lit(2190.0).alias("close")))
    result = _run(env)
    assert env.row("daily", "2330")["source"] == "twse" and env.row("daily", "2330")["close"] == 2195.0
    assert result.detail["official_conflicts"] == 1
    assert _report(env)["official"][0]["old_source"] == "finmind"


def test_data_conflict_is_logged(env):
    setup_logging(env.settings, stream=io.StringIO())
    try:
        env.replay.overrides["twse/mi_index"] = _revise_volume
        _run(env)
    finally:
        shutdown_logging()
    text = "".join(f.read_text(encoding="utf-8") for f in (env.settings.log_dir / "quality").glob("*.jsonl"))
    assert '"data_conflict"' in text


def test_same_day_is_refused(env):
    env.now = at(DAY, "22:00")
    with pytest.raises(UpstreamNotReady):
        _run(env)
    assert env.replay.calls == []


def _finmind(env: Env, edits=None, status: int = 200):
    """以正本列回放成 FinMind 格式；`edits[(dataset, symbol)]` 是要加到欄位上的差值。"""
    edits = edits or {}
    seen: list[str] = []

    def handler(request):
        params = request.url.params
        seen.append(params["dataset"])
        if status != 200:
            return httpx.Response(status, json={"msg": "limit"})
        symbol, dataset = params["data_id"], params["dataset"]
        table = {"TaiwanStockPrice": "daily", "TaiwanStockInstitutionalInvestorsBuySellWide": "institutional",
                 "TaiwanStockMarginPurchaseShortSale": "margin"}[dataset]
        found = env.rows(table).filter(pl.col("symbol") == symbol).to_dicts()
        if not found:
            return httpx.Response(200, json={"data": []})
        row = found[0]
        for column, delta in edits.get((table, symbol), {}).items():
            row[column] += delta
        base = {"stock_id": symbol, "date": str(DAY)}
        if table == "daily":
            base |= {"open": row["open"], "max": row["high"], "min": row["low"], "close": row["close"],
                     "Trading_Volume": row["volume_shares"], "Trading_money": row["turnover_twd"],
                     "Trading_turnover": row["trade_count"]}
        elif table == "institutional":
            base |= {"Foreign_Investor_buy": row["foreign_buy"], "Foreign_Investor_sell": row["foreign_sell"],
                     "Investment_Trust_buy": row["investment_trust_buy"],
                     "Investment_Trust_sell": row["investment_trust_sell"],
                     "Dealer_self_buy": row["dealer_buy"], "Dealer_self_sell": row["dealer_sell"]}
        else:
            base |= {"MarginPurchaseTodayBalance": row["margin_balance"] / 1000,
                     "MarginPurchaseBuy": row["margin_buy"] / 1000, "MarginPurchaseSell": row["margin_sell"] / 1000,
                     "ShortSaleTodayBalance": row["short_balance"] / 1000,
                     "ShortSaleSell": row["short_sell"] / 1000, "ShortSaleBuy": row["short_cover"] / 1000}
        return httpx.Response(200, json={"data": [base]})

    adapter = FinMindAdapter(token=SECRET, volume_unit="shares",
                             session=httpx.Client(transport=httpx.MockTransport(handler), timeout=5))
    return adapter, seen


def test_finmind_block_trade_difference_is_counted_apart(env):
    adapter, seen = _finmind(env, edits={
        ("institutional", "2330"): {"foreign_buy": -2000, "foreign_sell": -2000},  # 鉅額未計入
        ("institutional", "6488"): {"investment_trust_buy": -1000},
    })
    result = _run(env, finmind=adapter, symbols=["2330", "6488"])
    assert result.detail["finmind"] == "compared" and len(seen) == 6
    assert (result.detail["finmind_mismatch"], result.detail["finmind_foreign_block"]) == (2, 1)
    assert result.detail["mismatch"] == 2 and result.detail["official_conflicts"] == 0
    diffs = {(d["table"], d["symbol"]): d["category"] for d in _report(env)["finmind"]["diffs"]}
    assert diffs == {("institutional", "2330"): "foreign_buy_sell_equal_increase",
                     ("institutional", "6488"): "other"}
    assert env.row("institutional", "2330")["foreign_buy"] == 20_843_500  # FinMind 不寫入正本


def test_finmind_sample_is_by_turnover(env):
    adapter, seen = _finmind(env)
    result = _run(env, finmind=adapter, sample=2)
    assert len(seen) == 6 and result.detail["finmind_symbols"] == 2 and result.detail["mismatch"] == 0


@pytest.mark.parametrize("status", [402, 400, 500])
def test_finmind_failure_is_skipped_without_leaking_the_token(env, status):
    setup_logging(env.settings, stream=io.StringIO())
    try:
        adapter, seen = _finmind(env, status=status)
        result = _run(env, finmind=adapter)
    finally:
        shutdown_logging()
    assert result.detail["finmind"] == f"skipped:HTTP {status}" and len(seen) == 1
    logs = "".join(f.read_text(encoding="utf-8") for f in env.settings.log_dir.rglob("*.jsonl"))
    assert "finmind_skipped" in logs
    assert SECRET not in logs + json.dumps(_report(env)) + json.dumps(dict(result.detail))


def test_token_in_settings_builds_the_adapter(env, monkeypatch):
    seen = {}

    class Fake:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        def get_daily_bars(self, *args, **kwargs):
            raise httpx.ConnectError("offline")

    monkeypatch.setattr("kstock.ingest.reconcile.FinMindAdapter", Fake)
    env.settings = replace(env.settings, finmind_token="configured")
    result = _run(env)
    assert seen["token"] == "configured" and result.detail["finmind"] == "skipped:ConnectError"


def test_new_rows_are_not_conflicts(env):
    env.store.write_normalized("daily", make_daily_bars("1101", ["2026-12-18"], [30.0]))
    path = env.store.normalized_dir / "daily" / "year=2026" / "data.parquet"
    kept = pl.read_parquet(path).filter(pl.col("symbol") != "2330")
    path.unlink()
    env.store.write_normalized("daily", kept)
    result = _run(env)
    assert result.detail["official_conflicts"] == 0 and result.detail["added"] == 1
    assert result.changed_symbols == frozenset({"2330"})
