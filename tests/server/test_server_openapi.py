"""openapi.v2.json 與程式一致；回應模型與手寫 Schema 對同一批範例的判定相同。"""

from __future__ import annotations

import json

import pytest
from pydantic import TypeAdapter, ValidationError
from server_support import CONTRACTS, clean_env, make_settings, schema_errors  # noqa: F401

from kstock.server import models, openapi
from kstock.userstate.backtests.catalog import StrategyCatalog
from kstock.userstate.backtests.job import BacktestJobV2, BacktestList, BacktestUpdate
from kstock.userstate.backtests.result import BacktestResultV2, BacktestTrades, OptimizeResult
from kstock.userstate.backtests.spec import OptimizeSpec, StrategySpecV2
from kstock.userstate import (
    BacktestJob,
    BacktestResult,
    DrawingEvent,
    DrawingOpsRequest,
    DrawingOpsResponse,
    DrawingSet,
    Layout,
    Preference,
    PreferenceRequest,
    Watchlist,
)

COMMITTED = CONTRACTS / "openapi.v2.json"

# contracts 的 Schema → 回應（請求）模型
MODELS = {
    "api/alerts": models.AlertsResponse,
    "api/auth_user": models.AuthUser,
    "api/login_request": models.LoginRequest,
    "api/password_request": models.PasswordRequest,
    "api/preference": Preference,
    "api/preference_request": PreferenceRequest,
    "api/backtest_job": BacktestJobV2,
    "api/backtest_list": BacktestList,
    "api/backtest_result": BacktestResultV2,
    "api/backtest_trades": BacktestTrades,
    "api/backtest_update": BacktestUpdate,
    "api/optimize_result": OptimizeResult,
    "api/strategies": StrategyCatalog,
    "optimize_spec": OptimizeSpec,
    "strategy_blocks": StrategyCatalog,
    "strategy_spec": StrategySpecV2,
    "api/backtest_job_v1": BacktestJob,
    "api/backtest_result_v1": BacktestResult,
    "api/bars_json": models.BarsResponse,
    "api/chips_json": models.ChipsResponse,
    "api/drawing_event": DrawingEvent,
    "api/drawing_ops_request": DrawingOpsRequest,
    "api/drawing_ops_response": DrawingOpsResponse,
    "api/error": models.ErrorBody,
    "api/indicator_compute_request": models.IndicatorComputeRequest,
    "api/indicator_compute_response": models.IndicatorComputeResponse,
    "api/bars_intraday": models.IntradayBarsResponse,
    "api/job_runs": models.JobRunsResponse,
    "api/layout": Layout,
    "api/layout_list": models.LayoutListResponse,
    "api/live_focus_request": models.LiveFocusRequest,
    "api/live_quotes": models.LiveQuotesResponse,
    "api/logs": models.LogsResponse,
    "api/market_cap": models.MarketCapResponse,
    "api/query_bars": models.QueryBarsResponse,
    "api/query_chips": models.QueryChipsResponse,
    "api/quotes": models.QuotesResponse,
    "api/research_report": models.ResearchReport,
    "api/research_reports": models.ResearchReportsResponse,
    "api/strategies_v1": models.StrategiesResponse,
    "api/symbol_list": models.SymbolListResponse,
    "api/symbol_meta": models.SymbolMeta,
    "api/system_status": models.SystemStatus,
    "api/watchlist": Watchlist,
    "api/watchlist_list": models.WatchlistListResponse,
    "drawing": DrawingSet,
    "log_event": models.LogEvent,
}


EXAMPLES = [
    pytest.param(name, path, id=f"{name}/{path.name}")
    for name in MODELS
    for path in sorted((CONTRACTS / "examples" / name).glob("*.json"))
]


@pytest.mark.parametrize(("name", "path"), EXAMPLES)
def test_model_agrees_with_schema_on_examples(name, path):
    adapter = TypeAdapter(MODELS[name])
    text = path.read_text(encoding="utf-8")
    if path.name.startswith("valid_"):
        adapter.validate_json(text)
    else:
        assert path.name.startswith("invalid_")
        with pytest.raises(ValidationError):
            adapter.validate_json(text)


def test_every_api_schema_has_a_model():
    schemas = {f"api/{p.name.removesuffix('.schema.json')}" for p in (CONTRACTS / "api").glob("*.schema.json")}
    assert schemas - set(MODELS) - {"api/common"} == set()
    assert all(list((CONTRACTS / "examples" / name).glob("valid_*.json")) for name in MODELS)


def test_indicator_catalog_model():
    document = json.loads((CONTRACTS / "indicators.json").read_text(encoding="utf-8"))
    models.IndicatorCatalog.model_validate(document)
    assert schema_errors("indicators", document) == []
    broken = {**document, "indicators": [{**document["indicators"][0], "pane": "overlay"}]}
    with pytest.raises(ValidationError):
        models.IndicatorCatalog.model_validate(broken)


def test_committed_openapi_is_current():
    assert COMMITTED.read_text(encoding="utf-8") == openapi.render(), "執行 uv run python -m kstock.server.openapi"


def test_openapi_lists_the_endpoints():
    paths = json.loads(openapi.render())["paths"]
    assert {f"{method.upper()} {path}" for path, item in paths.items() for method in item} == {
        "POST /api/v2/auth/login",
        "POST /api/v2/auth/logout",
        "GET /api/v2/auth/me",
        "POST /api/v2/auth/password",
        "GET /api/v2/user/preferences/{key}",
        "PUT /api/v2/user/preferences/{key}",
        "GET /api/v2/symbols",
        "GET /api/v2/symbols/{symbol}/meta",
        "GET /api/v2/bars/{symbol}",
        "GET /api/v2/bars/{symbol}/intraday",
        "GET /api/v2/live/quotes",
        "POST /api/v2/live/focus",
        "GET /api/v2/chips/{symbol}",
        "GET /api/v2/query/bars",
        "GET /api/v2/query/chips",
        "GET /api/v2/quotes",
        "GET /api/v2/indicators",
        "GET /api/v2/universe/market-cap",
        "POST /api/v2/indicators/compute",
        "GET /api/v2/strategies",
        "POST /api/v2/backtests",
        "POST /api/v2/optimizations",
        "GET /api/v2/backtests",
        "GET /api/v2/backtests/{job_id}",
        "PATCH /api/v2/backtests/{job_id}",
        "DELETE /api/v2/backtests/{job_id}",
        "GET /api/v2/backtests/{job_id}/trades",
        "POST /api/v2/backtests/{job_id}/cancel",
        "GET /api/v2/research/reports",
        "GET /api/v2/research/reports/{name}",
        "GET /api/v2/research/reports/{name}/trades/{file}",
        "GET /api/v2/user/watchlists",
        "GET /api/v2/user/watchlists/{watchlist_id}",
        "PUT /api/v2/user/watchlists/{watchlist_id}",
        "DELETE /api/v2/user/watchlists/{watchlist_id}",
        "GET /api/v2/user/layouts",
        "GET /api/v2/user/layouts/{layout_id}",
        "PUT /api/v2/user/layouts/{layout_id}",
        "DELETE /api/v2/user/layouts/{layout_id}",
        "GET /api/v2/user/drawings/{symbol}",
        "PUT /api/v2/user/drawings/{symbol}",
        "DELETE /api/v2/user/drawings/{symbol}",
        "POST /api/v2/user/drawings/{symbol}/ops",
        "GET /api/v2/user/events",
        "GET /api/v2/system/status",
        "GET /api/v2/system/jobs",
        "GET /api/v2/system/alerts",
        "GET /api/v2/system/logs",
        "GET /metrics",
    }


def test_openapi_errors_use_the_contract_error_body():
    schema = json.loads(openapi.render())
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    for path, item in schema["paths"].items():
        for method, operation in item.items():
            for status, response in operation["responses"].items():
                if status.startswith(("4", "5")):
                    ref = response["content"]["application/json"]["schema"]["$ref"]
                    assert ref == "#/components/schemas/ErrorBody", f"{method} {path} {status}"


def test_generator_cli(tmp_path, monkeypatch, capsys, clean_env):  # noqa: F811
    settings = make_settings(tmp_path, contracts_dir=tmp_path / "contracts")
    (tmp_path / "contracts").mkdir()
    monkeypatch.setattr(openapi, "settings", settings)
    assert openapi.main(["--check"]) == 1
    assert "openapi.v2.json" in capsys.readouterr().err
    assert openapi.main([]) == 0
    assert openapi.main(["--check"]) == 0
    (tmp_path / "contracts" / "openapi.v2.json").write_text("{}", encoding="utf-8")
    assert openapi.main(["--check"]) == 1
    assert not (tmp_path / "data").exists()
