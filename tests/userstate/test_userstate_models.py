"""pydantic 模型與 contracts/ JSON Schema 的一致性，以及指標目錄驗證。"""

from __future__ import annotations

import copy
import json

import pytest
from pydantic import ValidationError
from userstate_support import CASES, CONTRACTS, example, example_files, load_json, schema_errors

from kstock.userstate import DrawingSet, Layout, StrategySpec, Watchlist

SCHEMA_ONLY = {"skip_catalog": True}


@pytest.mark.parametrize(("name", "filename"), example_files("valid"))
def test_valid_examples_accepted_and_output_matches_schema(name, filename):
    model = CASES[name][2]
    doc = example(name, filename)
    parsed = model.model_validate(doc)
    assert parsed.to_contract() == doc
    assert schema_errors(name, parsed.to_contract()) == []
    # WP-D 以回應模型直接序列化時（含預設值）也必須符合 Schema
    assert schema_errors(name, parsed.model_dump(mode="json")) == []
    assert schema_errors(name, json.loads(parsed.model_dump_json())) == []


@pytest.mark.parametrize(("name", "filename"), example_files("invalid"))
def test_invalid_examples_rejected(name, filename):
    with pytest.raises(ValidationError):
        CASES[name][2].model_validate(example(name, filename))


@pytest.mark.parametrize(("name", "filename"), example_files("invalid"))
def test_invalid_examples_rejected_from_json_text(name, filename):
    with pytest.raises(ValidationError):
        CASES[name][2].model_validate_json(json.dumps(example(name, filename)))


# ---------------------------------------------------------------- 差異比對：逐節點突變，模型與 Schema 判定須一致

_BADS = (None, "x", "", 0, 1, -1, 1.5, 1.0, 101, 100_000, True, False, [], {}, ["x"], "2026-02-30", "2330\u0000")


def _paths(node, prefix=()):
    yield prefix, node
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _paths(value, (*prefix, key))
    elif isinstance(node, list):
        for index, value in enumerate(node[:3]):
            yield from _paths(value, (*prefix, index))


def _replaced(doc, path, value):
    out = copy.deepcopy(doc)
    node = out
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return out


def _mutations(doc):
    for path, node in _paths(doc):
        if path:
            without = copy.deepcopy(doc)
            parent = without
            for key in path[:-1]:
                parent = parent[key]
            del parent[path[-1]]
            yield f"delete {path}", without
            for bad in _BADS:
                # date-time 格式檢查需要非 dev 群組的 rfc3339-validator，另以專屬測試涵蓋
                if str(path[-1]).endswith("_at") and isinstance(bad, str):
                    continue
                yield f"set {path} = {bad!r}", _replaced(doc, path, bad)
        if isinstance(node, dict):
            extra = copy.deepcopy(doc)
            target = extra
            for key in path:
                target = target[key]
            target["zz_extra"] = 1
            yield f"extra {path}", extra
        if isinstance(node, list) and node:
            for label, value in (("duplicate", node + [node[0]]), ("overflow", node * 600)):
                yield f"{label} {path}", _replaced(doc, path, value) if path else value


@pytest.mark.parametrize(("name", "filename"), example_files("valid"))
def test_model_agrees_with_schema_on_mutations(name, filename):
    model = CASES[name][2]
    disagreements = []
    for label, mutated in _mutations(example(name, filename)):
        schema_ok = not schema_errors(name, mutated)
        try:
            parsed = model.model_validate(mutated, context=SCHEMA_ONLY)
        except ValidationError:
            model_ok = False
        else:
            model_ok = True
            assert schema_errors(name, parsed.to_contract()) == [], label
        if schema_ok != model_ok:
            disagreements.append(f"{label}: schema={schema_ok} model={model_ok}")
    assert disagreements == []


# ---------------------------------------------------------------- 嚴格型別


@pytest.mark.parametrize(
    "value",
    ["2026-12-20", "2026-12-20T20:00:00", "2026-13-01T00:00:00+08:00", "昨天", "2026-12-20T20:00:00+0800", 1_766_232_000],
)
def test_datetime_must_be_rfc3339_with_offset(value):
    doc = example("watchlist", "valid_core.json") | {"updated_at": value}
    with pytest.raises(ValidationError):
        Watchlist.model_validate(doc)


@pytest.mark.parametrize("value", ["2026-12-20T20:00:00Z", "2026-12-20T20:00:00.123456+08:00"])
def test_datetime_rfc3339_variants_accepted_verbatim(value):
    doc = example("watchlist", "valid_core.json") | {"updated_at": value}
    assert Watchlist.model_validate(doc).updated_at == value


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_non_finite_numbers_rejected(bad):
    doc = example("drawing", "valid_mixed_tools.json")
    doc["items"][0]["points"][0]["price_raw"] = bad
    with pytest.raises(ValidationError):
        DrawingSet.model_validate(doc)


def test_serialization_json_schema_keeps_object_shape():
    """WP-D 產生 OpenAPI 用：自訂序列化器不得把欄位定義抹掉。"""
    for _, _, model in CASES.values():
        schema = model.model_json_schema(mode="serialization")
        assert schema["properties"] and schema["additionalProperties"] is False, model.__name__


@pytest.mark.parametrize("mode", ["validation", "serialization"])
def test_json_schema_has_no_null_default_on_non_nullable_fields(mode):
    """「可省略但不可為 null」的欄位不得在 OpenAPI 宣告 default: null（型別產生器會誤判）。"""
    for _, _, model in CASES.values():
        schema = model.model_json_schema(mode=mode)
        for owner in (schema, *schema.get("$defs", {}).values()):
            for name, prop in owner.get("properties", {}).items():
                if "default" in prop and prop["default"] is None:
                    assert {"type": "null"} in prop["anyOf"], f"{owner['title']}.{name}"


def test_strategy_spec_omitted_and_explicit_defaults_serialize_identically():
    """spec_hash 依「補預設值」後的內容計算：省略與明寫預設值必須序列化成相同文字。"""
    minimal = example("strategy_spec", "valid_ema_cross_minimal.json")
    explicit = minimal | {
        "direction": "long_only",
        "position_size": "all_in",
        "cost": {"schedule": "cost_schedule.json@1", "category_override": None, "slippage_bps": 0},
        "initial_capital_twd": 1_000_000,
    }
    canonical = [
        json.dumps(StrategySpec.model_validate(doc).model_dump(mode="json"), sort_keys=True) for doc in (minimal, explicit)
    ]
    assert canonical[0] == canonical[1]


# ---------------------------------------------------------------- 指標目錄


def _layout(*indicators) -> dict:
    return example("layout", "valid_default.json") | {"indicators": list(indicators)}


def test_every_catalog_indicator_accepts_its_defaults_and_bounds():
    for spec in load_json(CONTRACTS / "indicators.json")["indicators"]:
        params = {p["name"]: p["default"] for p in spec["params"]}
        Layout.model_validate(_layout({"id": spec["id"], "params": params}))
        Layout.model_validate(_layout({"id": spec["id"], "params": {}}))
        for p in spec["params"]:
            if p["type"] == "enum" or spec.get("constraints"):
                continue
            for edge in (p["min"], p["max"]):
                Layout.model_validate(_layout({"id": spec["id"], "params": {p["name"]: edge}}))


@pytest.mark.parametrize(
    "indicator",
    [
        {"id": "vwap", "params": {}},
        {"id": "ema", "params": {"period": 5}},
        {"id": "ema", "params": {"n": 0}},
        {"id": "ema", "params": {"n": 501}},
        {"id": "ema", "params": {"n": 2.5}},
        {"id": "ema", "params": {"n": "20"}},
        {"id": "ema", "params": {"n": True}},
        {"id": "ema", "params": {"source": "volume"}},
        {"id": "boll", "params": {"k": 0.05}},
        {"id": "boll", "params": {"k": float("nan")}},
        {"id": "macd", "params": {"fast": 26, "slow": 26}},
        {"id": "macd", "params": {"fast": 30}},  # 與 slow 預設 26 衝突
    ],
    ids=lambda i: f"{i['id']}-{i['params']}",
)
def test_layout_rejects_indicator_not_in_catalog_or_out_of_range(indicator):
    with pytest.raises(ValidationError):
        Layout.model_validate(_layout(indicator))


def test_layout_params_kept_as_sent():
    layout = Layout.model_validate(_layout({"id": "ema", "params": {"n": 5.0}}))
    assert layout.to_contract()["indicators"][0]["params"] == {"n": 5.0}


@pytest.mark.parametrize(
    "patch",
    [
        {"compare": [{"symbol": "2317", "color": "#4c6ef5"}, {"symbol": "2317", "color": "#e8890c"}]},
        {"chips": [{"kind": "margin", "series": "margin_balance"}, {"kind": "margin", "series": "short_ratio"}]},
    ],
    ids=["比較標的重複", "籌碼副圖重複"],
)
def test_layout_rejects_duplicate_overlays(patch):
    doc = example("layout", "valid_default.json") | patch
    with pytest.raises(ValidationError, match="不可重複"):
        Layout.model_validate(doc)
    Layout.model_validate(doc, context=SCHEMA_ONLY)  # 已存的舊資料仍讀得出來
