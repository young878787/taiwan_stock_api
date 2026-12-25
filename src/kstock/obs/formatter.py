"""LogRecord → contracts/log_event.schema.json 事件（JSON 一行一事件）與金鑰遮罩。

遮罩兩道：已知金鑰（Settings 內的值）直接取代；未知金鑰依樣式（URL query、Authorization、
webhook 網址、`token=…`）取代；`extra` 內金鑰類的鍵整值遮掉。
不合契約的欄位值移到 `extra`，事件本身一定合規。
"""

from __future__ import annotations

import json
import logging
import math
import numbers
import re
import traceback
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from kstock.obs.clock import isoformat_ms, now_taipei
from kstock.obs.context import current_context
from kstock.obs.errors import ErrorType, classify

CATEGORIES = ("scheduler", "ingest", "quality", "serving", "api", "backtest", "shioaji", "audit", "alert")
SOURCES = ("twse", "tpex", "finmind", "shioaji", "yfinance", "mis", "fugle", "internal")
MASK = "***"
SEGMENT_RE = re.compile(r"[a-z0-9_]+")
_NAME_RE = re.compile(r"[a-z][a-z0-9_]*")

_SECRET_KEY_RE = re.compile(
    r"(?i)(.*[_-])?(token|secret|secret_key|shioaji_key|password|passwd|authorization|api[_-]?key"
    r"|webhook|webhook_url|cookie)"
)
_PATTERNS = [
    (re.compile(p, re.I), r"\g<1>" + MASK + suffix)
    for p, suffix in [
        (r"([?&](?:token|api[_-]?key|access_token|key|secret|secret_key|password|auth|sig|signature)=)"
         r"[^&\s\"'<>#\\]+", ""),
        (r"(authorization[\"']?\s*[:=]\s*(?:b?[\"'])?(?:(?:bearer|basic|token)\s+)?)"
         r"(?!(?:bearer|basic|token)\s)[^\s\"',}\]\\]+", ""),
        (r"(authorization[\"']\s*,\s*b?[\"'](?:(?:bearer|basic|token)\s+)?)[^\"'\\]+", ""),  # tuple repr
        (r"\b(bearer\s+)[A-Za-z0-9._~+/=-]{6,}", ""),
        (r"(cookie[\"']?\s*[:=]\s*[\"']?)[^\"'\r\n}]+", ""),
        # 前面只排除英數，`finmind_token=` 之類的前綴自然涵蓋
        (r"((?<![A-Za-z0-9])(?:token|secret|secret_key|api[_-]?key|password|passwd)"
         r"[\"']?\s*[:=]\s*[\"']?)(?!\*\*\*)[^\s\"'&,;}\])\\]+", ""),
        (r"(api\.telegram\.org/bot)[^/\s\"']+", ""),
        (r"(discord(?:app)?\.com/api/webhooks/|hooks\.slack\.com/services/)[^\s\"'<>]+", ""),
        (r"(://)[^/\s\"'@]+(?=@)", ""),  # 網址的 user:password@
    ]
]
_SECRET_SETTINGS = (
    "finmind_token",
    "shioaji_key",
    "shioaji_secret",
    "alert_webhook",
    "db_password",
    "openai_api_key",
    "deepseek_api_key",
    "openrouter_api_key",
    "fugle_api_key",
)
_RECORD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "taskName",
    "kstock_ts",
    "kstock_fields",
}


class Masker:
    """金鑰遮罩器；`secrets` 是要原樣取代的已知值（短於 4 字元者忽略，以免誤遮一般文字）。"""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        literals = {s for s in secrets if s and len(s) >= 4}
        # webhook 這類網址的祕密在路徑上，例外訊息可能只印路徑
        for value in list(literals):
            if value.startswith(("http://", "https://")):
                path = urlsplit(value).path
                if len(path) >= 8:
                    literals.add(path)
        self._literals = sorted(literals, key=len, reverse=True)

    @classmethod
    def from_settings(cls, settings, extra: Iterable[str] = ()) -> Masker:
        return cls([getattr(settings, name, "") for name in _SECRET_SETTINGS] + list(extra))

    def text(self, value: str) -> str:
        value = value.replace("\0", "")  # 上游回應可能夾帶；資料庫的文字欄存不進去
        for secret in self._literals:
            value = value.replace(secret, MASK)
        for pattern, replacement in _PATTERNS:
            value = pattern.sub(replacement, value)
        return value

    def _pair(self, key, value, depth: int):
        """鍵名屬金鑰類就整值遮掉，否則照一般值處理。"""
        if _SECRET_KEY_RE.fullmatch(str(key)) and value not in (None, ""):
            return MASK
        return self.value(value, depth + 1)

    def value(self, value, depth: int = 0):
        """轉成可 JSON 序列化且已遮罩的值。"""
        if value is None or isinstance(value, (bool, int)):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else str(value)
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, bytes):
            return self.text(value.decode("utf-8", "replace"))
        if depth < 8 and isinstance(value, Mapping):
            return {str(k): self._pair(k, v, depth) for k, v in value.items()}
        if depth < 8 and isinstance(value, (list, tuple, set, frozenset)):
            # (名稱, 值) 形式的 header 清單
            if isinstance(value, tuple) and len(value) == 2 and isinstance(value[0], (str, bytes)):
                key = value[0].decode("utf-8", "replace") if isinstance(value[0], bytes) else value[0]
                return [self.text(key), self._pair(key, value[1], depth)]
            return [self.value(v, depth + 1) for v in value]
        return self.text(str(value) if isinstance(value, Path) else repr(value))


def _checked(name: str, value):
    """回傳符合契約的值；不合規回傳 None。"""
    if name in ("run_id", "request_id", "symbol", "payload_path"):
        return str(value)
    if name == "job":
        return value if isinstance(value, str) and _NAME_RE.fullmatch(value) else None
    if name == "trade_date":
        if isinstance(value, date):
            return value.isoformat()[:10]
        try:
            return value if date.fromisoformat(value).isoformat() == value else None
        except (TypeError, ValueError):
            return None
    if name == "source":
        return value if value in SOURCES else None
    if name == "error_type":
        return str(value) if value in set(ErrorType) else None
    number = numbers.Integral if name == "rows" else numbers.Real
    if isinstance(value, bool) or not isinstance(value, number) or not 0 <= value < math.inf:
        return None
    return int(value) if isinstance(value, numbers.Integral) else float(value)


_FIELDS = (
    "run_id",
    "job",
    "request_id",
    "symbol",
    "trade_date",
    "source",
    "rows",
    "duration_ms",
    "error_type",
    "payload_path",
)


def build_event(record: logging.LogRecord, masker: Masker) -> dict:
    fields = {k: v for k, v in vars(record).items() if k not in _RECORD_ATTRS}
    fields.update(getattr(record, "kstock_fields", {}))
    extra: dict = {}
    given = fields.pop("extra", None)
    if isinstance(given, Mapping):
        extra.update(given)
    elif given is not None:
        extra["extra"] = given

    parts = record.name.split(".")
    if len(parts) >= 2 and parts[0] == "kstock" and parts[1] in CATEGORIES and all(
        SEGMENT_RE.fullmatch(p) for p in parts[2:]
    ):
        category, logger = parts[1], record.name
    else:  # 未經 get_logger 的 kstock logger：歸到 scheduler，保留原名
        category, logger = "scheduler", "kstock.scheduler.unrouted"
        extra["logger_name"] = record.name

    levelno = max(logging.DEBUG, min(record.levelno // 10 * 10, logging.CRITICAL))
    name = fields.pop("event", "log")
    if not (isinstance(name, str) and _NAME_RE.fullmatch(name)):
        extra["event_raw"], name = name, "log"
    try:
        message = record.getMessage()
    except Exception:  # 格式字串與參數不符時仍要留下事件
        message = f"{record.msg!r} {record.args!r}"

    event = {
        "ts": isoformat_ms(getattr(record, "kstock_ts", None) or now_taipei()),
        "level": logging.getLevelName(levelno),
        "category": category,
        "logger": logger,
        "event": name,
        "msg": masker.text(message),
    }
    values = current_context()
    values.update({k: fields.pop(k) for k in _FIELDS if fields.get(k) is not None})
    for key in _FIELDS:
        if values.get(key) is None:
            continue
        checked = _checked(key, values[key])
        if checked is None:
            extra[key] = values[key]
        else:
            event[key] = masker.value(checked)
    extra.update({k: v for k, v in fields.items() if k not in _FIELDS})

    exc = record.exc_info[1] if record.exc_info else None
    if exc is not None:
        event["exc"] = masker.text("".join(traceback.format_exception(*record.exc_info)).rstrip())
        event.setdefault("error_type", classify(exc).value)
        payload = getattr(exc, "payload_path", None)
        if payload is not None:
            event.setdefault("payload_path", masker.text(str(payload)))
    if levelno >= logging.ERROR:
        event.setdefault("error_type", ErrorType.BUG.value)
    if record.stack_info:
        extra["stack"] = record.stack_info
    if extra:
        event["extra"] = masker.value(extra)
    return event


def to_json_line(event: dict) -> str:
    return json.dumps(event, ensure_ascii=False, allow_nan=False)


def _one_line(value: str) -> str:
    return " ".join(value.splitlines())


class ConsoleFormatter(logging.Formatter):
    """stdout／journald 用：一行、人類可讀；traceback 只留最後一行。"""

    def __init__(self, masker: Masker) -> None:
        super().__init__()
        self.masker = masker

    def format(self, record: logging.LogRecord) -> str:
        event = build_event(record, self.masker)
        line = f"{event['ts']} {event['level']} {event['logger'].removeprefix('kstock.')} {event['event']}"
        if event["msg"]:
            line += f": {event['msg']}"
        if "exc" in event:
            line += f" | {event['exc'].splitlines()[-1]}"
        tags = [f"{k}={event[k]}" for k in ("run_id", "job", "request_id", "error_type") if k in event]
        if tags:
            line += f" [{' '.join(tags)}]"
        return _one_line(line)
