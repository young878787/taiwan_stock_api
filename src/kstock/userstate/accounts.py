"""帳號與登入狀態（`app.users`、`app.sessions`）。

- 帳號只能由 `python -m kstock.ops user …` 建立，不開放註冊。
- 登入後給瀏覽器一個隨機 token；資料庫只存它的 SHA-256，外洩也不能拿來登入。
- `IDLE` 天沒使用就到期。登出、停用、改密碼即刪除登入紀錄，下一個請求就失效。
"""

from __future__ import annotations

import hashlib
import secrets
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from typing import Literal

from psycopg.errors import UniqueViolation

from kstock.config.settings import Settings
from kstock.db import Database, open_database
from kstock.userstate import passwords

Role = Literal["admin", "member"]
IDLE = timedelta(days=30)
_REFRESH = timedelta(hours=1)  # 每次請求都更新到期時間太頻繁：隔一小時才寫一次
MAX_USERNAME = 32


class AccountError(ValueError):
    """帳號名稱不合規、重複或不存在。"""


@dataclass(frozen=True)
class User:
    id: str
    username: str
    role: Role

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


@dataclass(frozen=True)
class Account:
    user: User
    created_at: datetime
    disabled_at: datetime | None
    last_used_at: datetime | None


def username_key(username: str) -> str:
    """比對用的名稱：不分大小寫、全半形。"""
    return unicodedata.normalize("NFKC", username).casefold()


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


@cache
def _dummy_hash(cost: passwords.Cost) -> str:
    return passwords.hash_password(secrets.token_hex(16))


class Accounts:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def _database(self) -> Database:
        return open_database(self._settings)

    # ── 管理（CLI）──

    def create(self, username: str, password: str, role: Role = "member") -> User:
        name = username.strip()
        if not name or len(name) > MAX_USERNAME or not name.isprintable() or any(c.isspace() for c in name):
            raise AccountError(f"帳號名稱須為 1～{MAX_USERNAME} 個字元，不得含空白")
        passwords.check_new(password)
        hashed = passwords.hash_password(password)
        try:
            with self._database.connection() as conn:
                row = conn.execute(
                    "INSERT INTO app.users (username, username_key, password_hash, role) VALUES (%s, %s, %s, %s) RETURNING id",
                    (name, username_key(name), hashed, role),
                ).fetchone()
        except UniqueViolation:
            raise AccountError(f"帳號 {name} 已存在") from None
        return User(str(row["id"]), name, role)

    def list(self) -> list[Account]:
        """依建立順序。"""
        with self._database.connection() as conn:
            rows = conn.execute(
                "SELECT u.id, u.username, u.role, u.created_at, u.disabled_at, max(s.last_used_at) AS last_used_at "
                "FROM app.users u LEFT JOIN app.sessions s ON s.user_id = u.id GROUP BY u.id ORDER BY u.seq"
            ).fetchall()
        return [
            Account(User(str(r["id"]), r["username"], r["role"]), r["created_at"], r["disabled_at"], r["last_used_at"])
            for r in rows
        ]

    def find(self, username: str) -> User:
        with self._database.connection() as conn:
            row = conn.execute(
                "SELECT id, username, role FROM app.users WHERE username_key = %s", (username_key(username.strip()),)
            ).fetchone()
        if row is None:
            raise AccountError(f"沒有帳號 {username}")
        return User(str(row["id"]), row["username"], row["role"])

    def set_disabled(self, user_id: str, disabled: bool) -> None:
        """停用會同時登出所有裝置；資料保留。"""
        with self._database.transaction() as conn:
            conn.execute(
                "UPDATE app.users SET disabled_at = CASE WHEN %s THEN coalesce(disabled_at, now()) END, updated_at = now() "
                "WHERE id = %s",
                (disabled, user_id),
            )
            if disabled:
                conn.execute("DELETE FROM app.sessions WHERE user_id = %s", (user_id,))

    def set_password(self, user_id: str, password: str) -> None:
        """換密碼並登出所有裝置。"""
        passwords.check_new(password)
        hashed = passwords.hash_password(password)
        with self._database.transaction() as conn:
            conn.execute("UPDATE app.users SET password_hash = %s, updated_at = now() WHERE id = %s", (hashed, user_id))
            conn.execute("DELETE FROM app.sessions WHERE user_id = %s", (user_id,))

    # ── 登入 ──

    def verify(self, username: str, password: str) -> User | None:
        """帳號不存在、已停用或密碼錯誤都回 None，而且都算一次雜湊，花的時間相同。"""
        key = username_key(username.strip())
        with self._database.connection() as conn:
            row = conn.execute(
                "SELECT id, username, role, password_hash, disabled_at FROM app.users WHERE username_key = %s",
                (key if key.isprintable() else "",),  # 控制字元（NUL 會讓查詢出錯）不可能是既有帳號
            ).fetchone()
        dummy = _dummy_hash(passwords.COST)
        matched = passwords.verify_password(password, row["password_hash"] if row else dummy)
        if row is None or not matched or row["disabled_at"] is not None:
            return None
        return User(str(row["id"]), row["username"], row["role"])

    def open_session(self, user_id: str) -> str | None:
        """建立登入狀態並回傳 token（只有這一次看得到原文）；帳號在驗證之後被停用時回 None。"""
        token = secrets.token_urlsafe(32)
        with self._database.transaction() as conn:
            conn.execute("DELETE FROM app.sessions WHERE expires_at <= now()")
            created = conn.execute(
                "INSERT INTO app.sessions (token_hash, user_id, expires_at) "
                "SELECT %s, id, now() + %s FROM app.users WHERE id = %s AND disabled_at IS NULL",
                (token_hash(token), IDLE, user_id),
            )
        return token if created.rowcount else None

    def session_user(self, token: str) -> User | None:
        """token 對應的使用者；同時延長到期時間。每個請求都查資料庫，停用才會立即生效。"""
        digest = token_hash(token)
        with self._database.connection() as conn:
            row = conn.execute(
                "SELECT u.id, u.username, u.role, s.last_used_at < now() - %s AS stale "
                "FROM app.sessions s JOIN app.users u ON u.id = s.user_id "
                "WHERE s.token_hash = %s AND s.expires_at > now() AND u.disabled_at IS NULL",
                (_REFRESH, digest),
            ).fetchone()
            if row is None:
                return None
            if row["stale"]:
                conn.execute(
                    "UPDATE app.sessions SET last_used_at = now(), expires_at = now() + %s WHERE token_hash = %s", (IDLE, digest)
                )
        return User(str(row["id"]), row["username"], row["role"])

    def close_session(self, token: str) -> None:
        with self._database.connection() as conn:
            conn.execute("DELETE FROM app.sessions WHERE token_hash = %s", (token_hash(token),))

    def live_sessions(self, digests: Collection[bytes]) -> set[bytes]:
        """其中仍有效的登入狀態（給長時間開著的連線定期確認）。"""
        with self._database.connection() as conn:
            rows = conn.execute(
                "SELECT s.token_hash FROM app.sessions s JOIN app.users u ON u.id = s.user_id "
                "WHERE s.token_hash = ANY(%s) AND s.expires_at > now() AND u.disabled_at IS NULL",
                (list(digests),),
            ).fetchall()
        return {bytes(row["token_hash"]) for row in rows}
