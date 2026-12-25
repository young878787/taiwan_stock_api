"""告警（D11）：寫 `alert` 日誌、寫 `ops.alert`、選配 webhook。

以 `(rule, key)` 去重：未解除前只送一次（黃升紅再送一次）；解除時送「恢復」；解除後再發生是新的一列。
webhook 送達失敗只記日誌，不拋例外、不重送。
"""

from __future__ import annotations

import http.client
import json
import re
from collections.abc import Callable, Collection, Iterable
from urllib.parse import urlsplit

from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings
from kstock.db import Database, open_database
from kstock.obs.clock import Clock, isoformat_ms, now_taipei
from kstock.obs.formatter import Masker
from kstock.obs.logging_setup import get_logger, log_event

_COLUMNS = "id, rule, key, light, state, first_at, last_at, resolved_at, message, run_id"
_TIMES = ("first_at", "last_at", "resolved_at")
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
    """可由多個執行緒共用同一個實例。webhook 同步送出（最久約 timeout 秒），一定在交易結束之後。"""

    def __init__(
        self, settings: Settings | None = None, *, clock: Clock | None = None, sender: Sender = http_sender
    ) -> None:
        self._settings = settings or default_settings
        self.clock = clock
        self.sender = sender
        self.webhook_url = self._settings.alert_webhook
        self._masker = Masker.from_settings(self._settings)

    @property
    def _database(self) -> Database:
        return open_database(self._settings)

    def raise_alert(self, rule: str, key: str, light: str, message: str, run_id: str | None = None) -> bool:
        """回傳是否發出通知（新告警，或黃升紅）。條件持續時只更新 `last_at`、燈號與訊息。"""
        if not _RULE_RE.fullmatch(rule):
            raise ValueError(f"rule 須為 snake_case：{rule!r}")
        if light not in _LABELS:
            raise ValueError(f"light 只能是 yellow 或 red：{light!r}")
        message = self._masker.text(message)
        now = now_taipei(self.clock)
        with self._database.transaction() as conn:
            created = conn.execute(
                "INSERT INTO ops.alert (rule, key, light, notified, state, first_at, last_at, message, run_id) "
                "VALUES (%s, %s, %s, %s, 'open', %s, %s, %s, %s) ON CONFLICT (rule, key) WHERE state = 'open' DO NOTHING",
                (rule, key, light, light, now, now, message, run_id),
            )
            notify = created.rowcount == 1
            if not notify:
                row = conn.execute(
                    "SELECT id, notified FROM ops.alert WHERE rule = %s AND key = %s AND state = 'open' FOR UPDATE", (rule, key)
                ).fetchone()
                if row is None:  # 剛好被解除：下一輪檢查會再開一筆
                    return False
                notify = light == "red" and row["notified"] != "red"
                conn.execute(
                    "UPDATE ops.alert SET light = %s, notified = %s, last_at = %s, message = %s, "
                    "run_id = coalesce(%s, run_id) WHERE id = %s",
                    (light, "red" if notify else row["notified"], now, message, run_id, row["id"]),
                )
        if notify:
            log_event(_LOG, "WARNING", "alert_raised", message, rule=rule, alert_key=key, light=light, run_id=run_id)
            self._notify(f"[{_LABELS[light]}] {rule}/{key}: {message}")
        return notify

    def resolve(self, rule: str, key: str, message: str | None = None) -> bool:
        """解除未解告警並送「恢復」；沒有未解告警時回傳 False。"""
        now = now_taipei(self.clock)
        with self._database.connection() as conn:
            row = conn.execute(
                "UPDATE ops.alert SET state = 'resolved', resolved_at = %s "
                "WHERE rule = %s AND key = %s AND state = 'open' RETURNING message",
                (now, rule, key),
            ).fetchone()
        if row is None:
            return False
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
        with self._database.connection() as conn:
            rows = conn.execute(f"SELECT {_COLUMNS} FROM ops.alert {where} ORDER BY id DESC LIMIT %s", (limit,)).fetchall()
        return [row | {name: isoformat_ms(row[name]) for name in _TIMES if row[name] is not None} for row in rows]

    def open_count(self) -> int:
        with self._database.connection() as conn:
            return conn.execute("SELECT count(*) AS n FROM ops.alert WHERE state = 'open'").fetchone()["n"]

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
