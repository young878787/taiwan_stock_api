"""密碼雜湊（標準庫 scrypt）。參數與 salt 一起存檔，日後調高參數不影響舊密碼。

每次計算吃 32 MB、約 0.1～0.3 秒；同時最多算 `MAX_PARALLEL` 個，避免有人連續登入把記憶體吃光。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import threading
from typing import NamedTuple

MIN_LENGTH = 8
MAX_LENGTH = 128
MAX_PARALLEL = 2
WAIT_S = 10.0
_SALT_BYTES = 16
_KEY_BYTES = 32


class Cost(NamedTuple):
    log2_n: int
    r: int
    p: int


COST = Cost(15, 8, 3)
_slots = threading.BoundedSemaphore(MAX_PARALLEL)


class PasswordRejected(ValueError):
    """新密碼不合規定。"""


class HashBusy(RuntimeError):
    """同時登入的人太多，等不到計算名額。"""


def check_new(password: str) -> None:
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise PasswordRejected(f"密碼長度須為 {MIN_LENGTH}～{MAX_LENGTH} 個字元")


def _derive(password: str, salt: bytes, cost: Cost) -> bytes:
    n = 1 << cost.log2_n
    if not _slots.acquire(timeout=WAIT_S):
        raise HashBusy("登入人數過多，請稍後再試")
    try:
        # maxmem 預設 32 MB 剛好不夠：留一倍餘裕
        memory = 256 * n * cost.r * max(cost.p, 1)
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=cost.r, p=cost.p, maxmem=memory, dklen=_KEY_BYTES)
    finally:
        _slots.release()


def _encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def hash_password(password: str) -> str:
    salt, cost = os.urandom(_SALT_BYTES), COST
    return f"scrypt${cost.log2_n},{cost.r},{cost.p}${_encode(salt)}${_encode(_derive(password, salt, cost))}"


def verify_password(password: str, stored: str) -> bool:
    _, cost, salt, expected = stored.split("$")
    actual = _derive(password, base64.b64decode(salt), Cost(*map(int, cost.split(","))))
    return hmac.compare_digest(actual, base64.b64decode(expected))
