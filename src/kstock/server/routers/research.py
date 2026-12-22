"""qlab 研究報告唯讀檢視：`<data>/qlab/*.md` 與對應的交易明細 CSV。不 import qlab（HB-08）。

使用者給的檔名只拿來比對列舉結果，不拼進路徑。
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request, Response

from kstock.config.settings import Settings
from kstock.server.models import ResearchReport, ResearchReportsResponse
from kstock.server.responses import NOT_MODIFIED, cached, dumps, errors
from kstock.server.routers.common import AppSettings

router = APIRouter(prefix="/api/v2/research", tags=["research"])

_TAIPEI = ZoneInfo("Asia/Taipei")
_REPORT_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.md")
_TRADES_NAME = re.compile(r"(oos_)?trades_[A-Za-z0-9_.-]+\.csv")
# 檔名前綴 → kind；qlab 的交易明細寫在報告旁，OOS 模式另加 oos_ 前綴
_KINDS = (
    ("oos_", "oos_report"),
    ("factor_report", "factor_report"),
    ("backtest_report", "backtest_report"),
    ("exec_timing", "exec_timing_report"),
)
_TRADES_PREFIX = {"backtest_report": "trades_", "oos_report": "oos_trades_"}
_CSV = "text/csv; charset=utf-8"


def _files(settings: Settings, pattern: re.Pattern[str]) -> dict[str, Path]:
    """資料夾直接底下、檔名合規的檔案；symlink 只接受指向同一資料夾內的合規檔名。"""
    folder = (settings.data_dir / "qlab").resolve()
    if not folder.is_dir():
        return {}
    found = {}
    for path in sorted(folder.iterdir()):
        target = path.resolve()
        if (
            pattern.fullmatch(path.name)
            and pattern.fullmatch(target.name)
            and target.parent == folder
            and target.is_file()
        ):
            found[path.name] = target
    return found


def _kind(name: str) -> str:
    return next((kind for prefix, kind in _KINDS if name.startswith(prefix)), "other")


def _trades(name: str, csv_files: dict[str, Path]) -> list[str]:
    prefix = _TRADES_PREFIX.get(_kind(name))
    return [f for f in csv_files if prefix and f.startswith(prefix)]


def _title(path: Path) -> str:
    with path.open(encoding="utf-8", errors="replace") as handle:
        for _, line in zip(range(20), handle):
            if line.startswith("# "):
                return line[2:].strip()
    return path.stem


def _report(settings: Settings, name: str) -> Path:
    path = _files(settings, _REPORT_NAME).get(name)
    if path is None:
        raise HTTPException(404, "查無此報告")
    return path


@router.get("/reports", response_model=ResearchReportsResponse, responses={**NOT_MODIFIED, **errors()})
def list_reports(request: Request, settings: AppSettings) -> Response:
    csv_files = _files(settings, _TRADES_NAME)
    reports = [
        {
            "name": name,
            "title": _title(path),
            "kind": _kind(name),
            "updated_at": datetime.fromtimestamp(path.stat().st_mtime, _TAIPEI).isoformat(timespec="seconds"),
            "trades": _trades(name, csv_files),
        }
        for name, path in _files(settings, _REPORT_NAME).items()
    ]
    return cached(request, dumps({"reports": reports}))


@router.get("/reports/{name}", response_model=ResearchReport, responses={**NOT_MODIFIED, **errors(404, 422)})
def get_report(request: Request, settings: AppSettings, name: str) -> Response:
    markdown = _report(settings, name).read_text(encoding="utf-8", errors="replace")
    trades = _trades(name, _files(settings, _TRADES_NAME))
    return cached(request, dumps({"name": name, "markdown": markdown, "trades": trades}))


@router.get(
    "/reports/{name}/trades/{file}",
    response_class=Response,
    responses={
        200: {"content": {"text/csv": {"schema": {"type": "string"}}}},
        **NOT_MODIFIED,
        **errors(404, 422),
    },
)
def get_trades(request: Request, settings: AppSettings, name: str, file: str) -> Response:
    """交易明細 CSV 原檔（UTF-8 BOM）。"""
    _report(settings, name)
    csv_files = _files(settings, _TRADES_NAME)
    if file not in _trades(name, csv_files):
        raise HTTPException(404, "查無此交易明細")
    return cached(request, csv_files[file].read_bytes(), _CSV)
