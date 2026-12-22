"""以 DuckDB（記憶體連線）查 `<log_dir>/<category>/*.jsonl[.gz]`。`kstock.ops` 與 API 共用。

回傳的事件是檔案裡的原始 JSON（符合 `contracts/log_event.schema.json`），遮罩在寫入時已完成。
寫到一半或壞掉的行略過。
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

import duckdb

from kstock.obs import isoformat_ms
from kstock.obs.formatter import CATEGORIES

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_FILE_RE = re.compile(r"[a-z]+-(\d{4}-\d{2}-\d{2})\.jsonl(\.gz)?")


def _files(log_dir: Path, categories: tuple[str, ...], first_day: str | None) -> list[str]:
    files = []
    for category in categories:
        for path in sorted((log_dir / category).glob("*")):
            match = _FILE_RE.fullmatch(path.name)
            if match and (first_day is None or match.group(1) >= first_day):
                files.append(str(path))
    return files


def query_logs(
    log_dir: str | Path,
    *,
    run_id: str | None = None,
    job: str | None = None,
    request_id: str | None = None,
    category: str | None = None,
    level: str | None = None,
    since: date | datetime | str | None = None,
    limit: int = 200,
) -> tuple[list[dict], bool]:
    """回傳（事件由舊到新, 是否超過 `limit` 被截斷）；超過時保留最新的 `limit` 筆。

    `level` 是最低等級；`since` 為日期、時間或 ISO 字串。未知的分類或等級 raise ValueError。
    """
    if category is not None and category not in CATEGORIES:
        raise ValueError(f"未知的日誌分類：{category!r}")
    if level is not None and level.upper() not in LEVELS:
        raise ValueError(f"未知的日誌等級：{level!r}")
    if limit < 1:
        raise ValueError("limit 至少為 1")
    if isinstance(since, datetime):
        since = isoformat_ms(since)
    elif isinstance(since, date):
        since = since.isoformat()
    files = _files(Path(log_dir), (category,) if category else CATEGORIES, since[:10] if since else None)
    if not files:
        return [], False

    where, params = ["1 = 1"], []
    for field, value in (("run_id", run_id), ("job", job), ("request_id", request_id)):
        if value is not None:
            where.append(f"json_extract_string(json, '$.{field}') = ?")
            params.append(value)
    if level is not None:
        allowed = LEVELS[LEVELS.index(level.upper()) :]
        where.append(f"json_extract_string(json, '$.level') IN ({', '.join('?' for _ in allowed)})")
        params += allowed
    if since is not None:
        where.append("json_extract_string(json, '$.ts') >= ?")
        params.append(since)

    sql = (
        "SELECT json FROM (SELECT json, row_number() OVER () AS n FROM "
        "read_json_objects(?, format = 'newline_delimited', ignore_errors = true)) "
        f"WHERE {' AND '.join(where)} ORDER BY json_extract_string(json, '$.ts') DESC, n DESC LIMIT ?"
    )
    connection = duckdb.connect()
    try:
        rows = connection.execute(sql, [files, *params, limit + 1]).fetchall()
    finally:
        connection.close()
    events = [event for (line,) in reversed(rows[:limit]) if isinstance(event := json.loads(line), dict)]
    return events, len(rows) > limit
