"""告警（D11）：寫 `alert` 日誌、寫 ops.sqlite3.alert、選配 webhook。

以 `(rule, key)` 去重：未解除前只送一次（黃升紅再送一次）；解除時送「恢復」；解除後再發生是新的一列。
webhook 送達失敗只記日誌，不拋例外、不重送。
"""

from __future__ import annotations

import http.client
import json
import re
import sqlite3
from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings
from kstock.obs import opsdb
from kstock.obs.clock import Clock, isoformat_ms, now_taipei
from kstock.obs.formatter import Masker
from kstock.obs.logging_setup import get_logger, log_event

COMPONENT = "alerts"
_MIGRATIONS = [
    """
    CREATE TABLE alert (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rule TEXT NOT NULL,
        key TEXT NOT NULL,
        light TEXT NOT NULL CHECK (light IN ('yellow', 'red')),
        notified TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('open', 'resolved')),
        first_at TEXT NOT NULL,
        last_at TEXT NOT NULL,
        resolved_at TEXT,
        message TEXT NOT NULL,
        run_id TEXT
    );
    CREATE UNIQUE INDEX alert_open_key ON alert(rule, key) WHERE state = 'open';
    """
]
_COLUMNS = "id, rule, key, light, state, first_at, last_at, resolved_at, message, run_id"
_LABELS = {"red": "紅", "yellow": "黃"}
_RULE_RE = re.compile(r"[a-z][a-z0-9_]*")
_LOG = get_logger("alert")

Sender = Callable[[str, dict], None]


class WebhookError(Exception):
    pass


def http_sender(url: str, payload: dict, timeout: float = 5.0) -> None:
    """以 JSON POST 送出；不帶 User-Agent 等可識別身分的標頭。非 2xx 或網址不合法時 raise。"""
    parts = urlsplit(url)
    factory = {"http": http.client.HTTPConnection, "https": http.client.HTTPSConnection}.get(parts.scheme)
    if factory is None or not parts.hostname:
        raise WebhookError("webhook 網址必須是 http(s)")
    conn = factory(parts.hostname, parts.port, timeout=timeout)
    try:
        conn.request(
            "POST",
            (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        response = conn.getresponse()
        response.read()
        if not 200 <= response.status < 300:
            raise WebhookError(f"HTTP {response.status}")
    finally:
        conn.close()


class AlertStore:
    """每次操作自開連線，可由多個執行緒共用同一個實例。webhook 同步送出（最久約 timeout 秒）。"""

    def __init__(
        self,
        path: str | Path,
        *,
        clock: Clock | None = None,
        sender: Sender = http_sender,
        webhook_url: str = "",
        readonly: bool = False,
        settings: Settings | None = None,
    ) -> None:
        self.path = Path(path)
        self.clock = clock
        self.sender = sender
        self.webhook_url = webhook_url
        self.readonly = readonly
        self._masker = Masker.from_settings(settings or default_settings, extra=[webhook_url])

    @classmethod
    def from_settings(cls, settings: Settings | None = None, **kwargs) -> AlertStore:
        settings = settings or default_settings
        kwargs.setdefault("webhook_url", settings.alert_webhook)
        return cls(opsdb.default_path(settings), settings=settings, **kwargs)

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        if self.readonly:
            raise RuntimeError("唯讀的 AlertStore 不能寫入")
        conn = opsdb.connect(self.path)
        try:
            opsdb.migrate(conn, COMPONENT, _MIGRATIONS)
            with opsdb.transaction(conn):
                yield conn
        finally:
            conn.close()

    def _query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        """唯讀查詢；資料庫或資料表還不存在時回空。"""
        try:
            conn = opsdb.connect(self.path, readonly=True)
        except opsdb.OpsDbMissing:
            return []
        try:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'alert'").fetchone():
                return []
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def raise_alert(self, rule: str, key: str, light: str, message: str, run_id: str | None = None) -> bool:
        """回傳是否發出通知（新告警，或黃升紅）。條件持續時只更新 `last_at`、燈號與訊息。"""
        if not _RULE_RE.fullmatch(rule):
            raise ValueError(f"rule 須為 snake_case：{rule!r}")
        if light not in _LABELS:
            raise ValueError(f"light 只能是 yellow 或 red：{light!r}")
        message = self._masker.text(message)
        now = isoformat_ms(now_taipei(self.clock))
        with self._write() as conn:
            row = conn.execute(
                "SELECT id, notified FROM alert WHERE rule = ? AND key = ? AND state = 'open'", (rule, key)
            ).fetchone()
            if row is None:
                notify = True
                conn.execute(
                    "INSERT INTO alert(rule, key, light, notified, state, first_at, last_at, message, run_id) "
                    "VALUES (?, ?, ?, ?, 'open', ?, ?, ?, ?)",
                    (rule, key, light, light, now, now, message, run_id),
                )
            else:
                notify = light == "red" and row["notified"] != "red"
                conn.execute(
                    "UPDATE alert SET light = ?, notified = ?, last_at = ?, message = ?, "
                    "run_id = coalesce(?, run_id) WHERE id = ?",
                    (light, "red" if notify else row["notified"], now, message, run_id, row["id"]),
                )
        if notify:
            log_event(_LOG, "WARNING", "alert_raised", message, rule=rule, alert_key=key, light=light, run_id=run_id)
            self._notify(f"[{_LABELS[light]}] {rule}/{key}: {message}")
        return notify

    def resolve(self, rule: str, key: str, message: str | None = None) -> bool:
        """解除未解告警並送「恢復」；沒有未解告警時回傳 False。"""
        now = isoformat_ms(now_taipei(self.clock))
        with self._write() as conn:
            row = conn.execute(
                "SELECT id, message FROM alert WHERE rule = ? AND key = ? AND state = 'open'", (rule, key)
            ).fetchone()
            if row is None:
                return False
            conn.execute("UPDATE alert SET state = 'resolved', resolved_at = ? WHERE id = ?", (now, row["id"]))
        text = self._masker.text(message or row["message"])
        log_event(_LOG, "INFO", "alert_resolved", text, rule=rule, alert_key=key)
        self._notify(f"[恢復] {rule}/{key}: {text}")
        return True

    def reconcile(self, active: Iterable, rules: Collection[str]) -> None:
        """讓未解告警與目前狀態一致。

        `active` 是有 `rule`／`key`／`light`／`detail` 的物件（如 `health.Reason`）；
        `rules` 是本次判定涵蓋的規則：其中不在 `active` 的未解告警會解除，其他規則不動。
        """
        current = set()
        for item in active:
            current.add((item.rule, item.key))
            self.raise_alert(item.rule, item.key, item.light, item.detail)
        for alert in self.list(open_only=True):
            if alert["rule"] in rules and (alert["rule"], alert["key"]) not in current:
                self.resolve(alert["rule"], alert["key"])

    def list(self, open_only: bool = False, limit: int | None = None) -> list[dict]:
        """新到舊；欄位即 contracts/api/alerts.schema.json 的項目。"""
        where = "WHERE state = 'open'" if open_only else ""
        rows = self._query(
            f"SELECT {_COLUMNS} FROM alert {where} ORDER BY id DESC LIMIT ?", (-1 if limit is None else limit,)
        )
        return [dict(row) for row in rows]

    def open_count(self) -> int:
        rows = self._query("SELECT count(*) FROM alert WHERE state = 'open'")
        return rows[0][0] if rows else 0

    def _notify(self, text: str) -> None:
        if not self.webhook_url:
            return
        text = text[:1900]  # Discord 的 content 上限 2000 字
        try:
            # text：Slack／Telegram；content：Discord
            self.sender(self.webhook_url, {"text": text, "content": text})
        except Exception as exc:  # 送達失敗不得影響主流程
            detail = self._masker.text(f"{type(exc).__name__}: {exc}")
            log_event(_LOG, "WARNING", "webhook_failed", detail, error_type="network")
