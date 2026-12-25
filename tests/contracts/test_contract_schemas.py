"""契約 Schema 與契約資料檔：結構合法、範例對錯分明、Schema 表達不了的語意規則。"""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from contracts_support import CONTRACTS, EXAMPLES, build_registry, example_dir, load_json, schema_files, validator_for
from jsonschema import Draft202012Validator

# 資料檔 → 驗證它的 Schema
DATA_FILES = {
    "cost_schedule.json": "cost_schedule.schema.json",
    "jobs.json": "jobs.schema.json",
    "indicators.json": "indicators.schema.json",
    "price_limits.json": "price_limits.schema.json",
    "strategy_blocks.json": "strategy_blocks.schema.json",
}
# 只供 $ref 的定義檔，不需範例
REF_ONLY = {"common.schema.json"}


# 不放 tests/contracts/conftest.py：tests 不加 __init__.py，第二個 conftest 會以同名模組蓋掉根層 conftest，
# 讓其他測試的 `from conftest import make_daily_bars` 失敗（2026-12-21 實際踩到）。
@pytest.fixture(scope="module")
def registry():
    return build_registry()


@pytest.mark.parametrize("path", schema_files(), ids=lambda p: p.relative_to(CONTRACTS).as_posix())
def test_schema_is_valid_draft_2020_12(path: Path):
    doc = load_json(path)
    assert doc.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
    Draft202012Validator.check_schema(doc)
    expected_id = "https://kstock.local/contracts/" + path.relative_to(CONTRACTS).as_posix()
    assert doc["$id"] == expected_id, "$id 必須對應檔案路徑，跨檔 $ref 才解析得到"


@pytest.mark.parametrize("data_file", sorted(DATA_FILES))
def test_contract_data_file_matches_schema(data_file: str, registry):
    validator = validator_for(CONTRACTS / DATA_FILES[data_file], registry)
    errors = [e.message for e in validator.iter_errors(load_json(CONTRACTS / data_file))]
    assert errors == []


def _example_cases():
    cases = []
    for schema in schema_files():
        if schema.name in REF_ONLY:
            continue
        for ex in sorted(example_dir(schema).glob("*.json")):
            cases.append(pytest.param(schema, ex, id=ex.relative_to(EXAMPLES).as_posix()))
    return cases


@pytest.mark.parametrize(("schema", "example"), _example_cases())
def test_examples_valid_and_invalid(schema: Path, example: Path, registry):
    validator = validator_for(schema, registry)
    errors = list(validator.iter_errors(load_json(example)))
    if example.name.startswith("valid_"):
        assert [e.message for e in errors] == []
    else:
        assert example.name.startswith("invalid_"), "範例檔名須以 valid_ 或 invalid_ 開頭"
        assert errors, f"{example.name} 應該驗證失敗，代表 Schema 漏擋"


def test_every_schema_has_a_valid_example():
    missing = [
        s.relative_to(CONTRACTS).as_posix()
        for s in schema_files()
        if s.name not in REF_ONLY
        and s.name not in DATA_FILES.values()
        and not list(example_dir(s).glob("valid_*.json"))
    ]
    assert missing == []


def test_no_orphan_example_dirs():
    known = {example_dir(s) for s in schema_files()}
    dirs = {p.parent for p in EXAMPLES.rglob("*.json")}
    assert sorted(str(d) for d in dirs - known) == []


# ---------------------------------------------------------------- 成本表


def _d(s: str | None) -> date | None:
    return None if s is None else date.fromisoformat(s)


def test_cost_schedule_periods_contiguous_from_2008_and_open_ended():
    entries = load_json(CONTRACTS / "cost_schedule.json")["entries"]
    by_cat: dict[str, list[dict]] = {}
    for e in entries:
        by_cat.setdefault(e["category"], []).append(e)
    assert set(by_cat) == {"stock", "etf", "etn", "bond_etf", "day_trade_stock"}
    for cat, rows in by_cat.items():
        rows.sort(key=lambda e: e["effective_from"])
        assert rows[0]["effective_from"] == "2008-01-01", cat
        assert rows[-1]["effective_to"] is None, f"{cat} 最後一段必須開放（effective_to=null）"
        for a, b in zip(rows, rows[1:]):
            assert a["effective_to"] is not None, cat
            assert _d(a["effective_to"]) + timedelta(days=1) == _d(b["effective_from"]), f"{cat} 區段重疊或留空檔"
        for r in rows:
            if r["effective_to"] is not None:
                assert _d(r["effective_from"]) <= _d(r["effective_to"])


def test_cost_schedule_current_rates_match_agents_rules():
    """與 AGENTS 評估規則一致：股票來回 0.585%、ETF 證交稅 0.1%、債券 ETF 2017–2036 停徵。"""
    doc = load_json(CONTRACTS / "cost_schedule.json")

    def rate(cat: str, day: str) -> dict:
        d = date.fromisoformat(day)
        hits = [
            e for e in doc["entries"]
            if e["category"] == cat and _d(e["effective_from"]) <= d and (e["effective_to"] is None or d <= _d(e["effective_to"]))
        ]
        assert len(hits) == 1, (cat, day)
        return hits[0]

    stock = rate("stock", "2026-12-21")
    assert stock["commission_rate"] * 2 + stock["sell_tax_rate"] == pytest.approx(0.00585)
    assert rate("etf", "2026-12-21")["sell_tax_rate"] == 0.001
    assert rate("etn", "2026-12-21")["sell_tax_rate"] == 0.001
    assert rate("bond_etf", "2020-06-01")["sell_tax_rate"] == 0.0
    assert rate("bond_etf", "2016-06-01")["sell_tax_rate"] == 0.001
    assert rate("day_trade_stock", "2026-12-21")["sell_tax_rate"] == 0.0015
    # 2026-12-22 三讀：停徵延長至 2036-12-31；期滿後的稅率仍是假設
    assert (rate("bond_etf", "2027-01-02")["sell_tax_rate"], rate("bond_etf", "2027-01-02")["status"]) == (0.0, "enacted")
    assert rate("bond_etf", "2037-01-02")["status"] == "pending_legislation"


def test_backtest_engine_defaults_match_stock_cost_schedule():
    """kstock 回測引擎預設成本＝成本表股票類別（目前區段），兩邊改一邊即失敗。"""
    import inspect

    from kstock.backtest.engine import run_backtest

    params = inspect.signature(run_backtest).parameters
    stock = next(
        e for e in load_json(CONTRACTS / "cost_schedule.json")["entries"]
        if e["category"] == "stock" and e["effective_to"] is None
    )
    assert params["fee_rate"].default == stock["commission_rate"]
    assert params["tax_rate"].default == stock["sell_tax_rate"]


def test_cost_classification_industries_cover_live_instrument_values():
    """分類用的 industry 字串須與 instrument 表實際值一致（2026-12 快照；不連網、不讀 data/）。"""
    cls = load_json(CONTRACTS / "cost_schedule.json")["classification"]
    assert set(cls["etf_industries"]) == {"ETF", "上櫃ETF", "上櫃指數股票型基金(ETF)"}
    assert set(cls["etn_industries"]) == {"ETN", "指數投資證券(ETN)"}


# ---------------------------------------------------------------- 工作表


def test_jobs_names_unique_references_exist_and_acyclic():
    jobs = load_json(CONTRACTS / "jobs.json")["jobs"]
    names = [j["name"] for j in jobs]
    assert len(names) == len(set(names))
    graph: dict[str, list[str]] = {}
    for j in jobs:
        nxt = list(j["on_success"])
        for ref in nxt:
            assert ref in names, f"{j['name']}.on_success 指向不存在的 {ref}"
        graph[j["name"]] = nxt
    for j in jobs:
        if j["trigger"]["type"] == "chained":
            for parent in j["trigger"]["after"]:
                assert j["name"] in graph[parent], f"{j['name']} 由 {parent} 連鎖觸發，{parent}.on_success 須列出它"

    def visit(node: str, stack: tuple[str, ...]) -> None:
        assert node not in stack, f"連鎖循環：{' → '.join((*stack, node))}"
        for n in graph[node]:
            visit(n, (*stack, node))

    for name in names:
        visit(name, ())


def test_jobs_deadline_after_trigger_and_freshness_tables_exist():
    from kstock.models.schema import TABLES

    for j in load_json(CONTRACTS / "jobs.json")["jobs"]:
        if "at" in j["trigger"] and "at" in j["deadline"]:
            assert j["trigger"]["at"] < j["deadline"]["at"], j["name"]
        for f in j["freshness"]:
            assert f["table"] in TABLES, f"{j['name']} freshness 表 {f['table']} 不在 Normalized Schema"


def test_jobs_prices_two_phase_per_adr_0008():
    """ADR 0008 第 3 條：開高低收 14:30 首次公告即入庫；最終成交量 18:00 另一工作覆寫，兩者成功都重建服務層。"""
    jobs = {j["name"]: j for j in load_json(CONTRACTS / "jobs.json")["jobs"]}
    prices, final = jobs["prices"], jobs["prices_final"]
    assert prices["trigger"]["at"] < "15:00", "S2：價格須在 15:00 前可見"
    assert final["trigger"]["at"] >= "18:00", "TWSE 鉅額交易約 17:36 才併入成交量（ADR 0008 背景）"
    assert {"prices", "prices_final"} <= set(jobs["serving_rebuild"]["trigger"]["after"])


def test_every_job_that_changes_chart_data_rebuilds_serving():
    """改寫 daily 或 adj_event 的工作都要重建服務層，否則畫面停在舊值；兩個方向的宣告須一致。"""
    jobs = {j["name"]: j for j in load_json(CONTRACTS / "jobs.json")["jobs"]}
    writers = {"prices", "prices_final", "corporate", "cross_check"}
    assert set(jobs["serving_rebuild"]["trigger"]["after"]) == writers
    assert {name for name, j in jobs.items() if "serving_rebuild" in j["on_success"]} == writers


# ---------------------------------------------------------------- 指標目錄


def _catalog() -> dict:
    return load_json(CONTRACTS / "indicators.json")


def test_indicator_catalog_semantics():
    ids = [i["id"] for i in _catalog()["indicators"]]
    assert len(ids) == len(set(ids))
    assert set(ids) == {"sma", "ema", "boll", "macd", "rsi", "kd", "vol_ma", "bias", "wr", "atr", "dmi", "obv"}
    for ind in _catalog()["indicators"]:
        outs = [o["name"] for o in ind["outputs"]]
        assert sorted(ind["warmup"]) == sorted(outs), ind["id"]
        names = {p["name"] for p in ind["params"]}
        for p in ind["params"]:
            if p["type"] == "enum":
                assert p["default"] in p["values"], (ind["id"], p["name"])
            else:
                assert p["min"] <= p["default"] <= p["max"], (ind["id"], p["name"])
        for expr in ind["warmup"].values():
            for token in re.split(r"[+\-]", expr):
                assert token.isdigit() or token in names, f"{ind['id']} warmup 引用未知參數 {token}"


def test_layout_and_strategy_examples_reference_catalog():
    ids = {i["id"] for i in _catalog()["indicators"]}
    for ex in (EXAMPLES / "api" / "layout").glob("valid_*.json"):
        assert {i["id"] for i in load_json(ex)["indicators"]} <= ids
    for ex in (EXAMPLES / "api" / "indicator_compute_request").glob("valid_*.json"):
        assert {i["id"] for i in load_json(ex)["indicators"]} <= ids


def test_strategy_template_defaults_are_valid_params(registry):
    """每個模板的參數預設值組起來本身就是合法 params（前端表單初始值）。"""
    spec_schema = load_json(CONTRACTS / "strategy_spec_v1.schema.json")
    validator = validator_for(CONTRACTS / "strategy_spec_v1.schema.json", registry)
    for template in spec_schema["properties"]["template"]["enum"]:
        props = spec_schema["$defs"][template]["properties"]
        params = {k: v["default"] for k, v in props.items()}
        spec = {"schema_version": 1, "template": template, "params": params,
                "symbol": "2330", "start": "2020-01-02", "end": "2020-12-31"}
        assert [e.message for e in validator.iter_errors(spec)] == [], template


def test_log_examples_logger_matches_category():
    for ex in (EXAMPLES / "log_event").glob("valid_*.json"):
        doc = load_json(ex)
        assert doc["logger"].split(".")[1] == doc["category"], ex.name


def test_symbol_meta_provisional_volume_date_is_null_or_last_date():
    """暫值只可能出現在最後一根（ADR 0008 第 3 條）；JSON Schema 無法比對兩欄。"""
    for ex in (EXAMPLES / "api" / "symbol_meta").glob("valid_*.json"):
        doc = load_json(ex)
        assert doc["provisional_volume_date"] in (None, doc["last_date"]), ex.name


# ---------------------------------------------------------------- 契約 ↔ 設計文件 §6


def test_design_doc_section6_lists_every_contract_file():
    """§6.3 表格列的契約檔都存在；contracts/ 根層與 api/ 的每個契約檔都在 §6.3 登錄（openapi 由 WP-D 產生，未產生前可缺）。"""
    doc = (CONTRACTS.parent / "docs" / "design" / "trading_terminal_architecture.md").read_text(encoding="utf-8")
    section = doc.split("### 6.3", 1)[1].split("\n## ", 1)[0]
    listed = set(re.findall(r"`contracts/([^`]+)`", section))
    generated_later = {"openapi.v2.json"}
    for rel in listed - generated_later:
        assert (CONTRACTS / rel).exists(), f"§6.3 列了 contracts/{rel} 但檔案不存在"
    actual = {p.name for p in CONTRACTS.glob("*.json")} | {"api/"} | {"README.md"}
    for name in actual:
        assert name in listed, f"contracts/{name} 未登錄於設計文件 §6.3"


# ---------------------------------------------------------------- 漲跌幅表


def test_price_limits_contiguous_from_2008_and_open_ended():
    rows = sorted(load_json(CONTRACTS / "price_limits.json")["entries"], key=lambda e: e["effective_from"])
    assert rows[0]["effective_from"] == "2008-01-01"
    assert rows[-1]["effective_to"] is None
    for a, b in zip(rows, rows[1:]):
        assert _d(a["effective_to"]) + timedelta(days=1) == _d(b["effective_from"])
    assert [(r["effective_from"], r["limit"]) for r in rows] == [("2008-01-01", 0.07), ("2015-06-01", 0.10)]


# ---------------------------------------------------------------- 回測 v2


def test_backtest_v2_schemas_share_one_exit_reason_and_trial_metrics():
    """買賣原因與各組指標只有一份定義，別的檔以 $ref 引用。"""
    trades = load_json(CONTRACTS / "api" / "backtest_trades.schema.json")
    item = trades["properties"]["items"]["items"]["properties"]["exit_reason"]
    assert item["anyOf"][0]["$ref"].endswith("api/backtest_result.schema.json#/$defs/exit_reason")


def test_backtest_curves_in_examples_have_equal_length():
    for ex in (EXAMPLES / "api" / "backtest_result").glob("valid_*.json"):
        curve = load_json(ex)["curve"]
        assert {len(v) for v in curve.values() if v is not None} == {len(curve["date"])}, ex.name
