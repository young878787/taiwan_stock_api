"""error_type 分類（D12）：列舉對齊契約、例外 → 分類，未歸類一律 bug。"""

from __future__ import annotations

import http.client
import json
import socket
import subprocess
import sys

import httpx
import pytest

from kstock.config.settings import PROJECT_ROOT
from kstock.obs import (
    DataConflict,
    ErrorType,
    HolidayError,
    KstockError,
    NetworkError,
    QualityGateFailed,
    RateLimited,
    UpstreamNotReady,
    UpstreamSchemaChanged,
    classify,
)


def _status(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://x.test/")
    return httpx.HTTPStatusError("x", request=request, response=httpx.Response(code, request=request))


def test_enum_matches_contracts():
    common = json.loads((PROJECT_ROOT / "contracts/api/common.schema.json").read_text(encoding="utf-8"))
    log = json.loads((PROJECT_ROOT / "contracts/log_event.schema.json").read_text(encoding="utf-8"))
    values = [e.value for e in ErrorType]
    assert values == common["$defs"]["error_type"]["enum"]
    assert set(values) == set(log["properties"]["error_type"]["enum"]) - {None}


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (NetworkError("x"), "network"),
        (RateLimited("x", retry_after=60), "rate_limited"),
        (UpstreamNotReady("x"), "upstream_not_ready"),
        (HolidayError("x"), "holiday"),
        (UpstreamSchemaChanged("x"), "upstream_schema_changed"),
        (QualityGateFailed("x"), "quality_gate"),
        (DataConflict("x"), "data_conflict"),
        (KstockError("x"), "bug"),
        (httpx.ConnectError("x"), "network"),
        (httpx.ReadTimeout("x"), "network"),
        (httpx.RemoteProtocolError("x"), "network"),
        (_status(428), "rate_limited"),
        (_status(429), "rate_limited"),
        (_status(402), "rate_limited"),
        (_status(500), "network"),
        (_status(503), "network"),
        (_status(408), "network"),
        (_status(404), "bug"),
        (httpx.LocalProtocolError("x"), "bug"),
        (httpx.UnsupportedProtocol("x"), "bug"),
        (httpx.InvalidURL("x"), "bug"),
        (TimeoutError(), "network"),
        (ConnectionResetError(), "network"),
        (socket.gaierror(), "network"),
        (http.client.IncompleteRead(b""), "network"),
        (PermissionError(), "bug"),
        (ValueError(), "bug"),
        (KeyError("x"), "bug"),
    ],
)
def test_classify(exc, expected):
    assert classify(exc) is ErrorType(expected)


def test_subclass_of_business_exception_keeps_type():
    class TpexNotReady(UpstreamNotReady):
        pass

    assert classify(TpexNotReady("x")) is ErrorType.UPSTREAM_NOT_READY


def test_rate_limited_and_payload_attributes():
    exc = RateLimited("x", retry_after=180, payload_path="p.json.gz")
    assert (exc.retry_after, str(exc.payload_path), str(exc)) == (180, "p.json.gz", "x")
    assert UpstreamNotReady().payload_path is None


def test_obs_import_does_not_pull_business_or_http_libraries():
    code = (
        "import sys, kstock.obs, kstock.obs.health, kstock.obs.alerts, kstock.obs.metrics, "
        "kstock.obs.retention, kstock.obs.opsdb\n"
        "print(sorted(m for m in ('httpx', 'polars', 'duckdb', 'jsonschema') if m in sys.modules))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        env={"PYTHONPATH": str(PROJECT_ROOT / "src"), "PATH": ""},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"
