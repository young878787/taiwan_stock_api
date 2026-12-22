"""以 Landlock 模擬 unit 的 `ProtectSystem=strict`＋`ReadWritePaths`（只用標準庫，x86_64 Linux ≥ 6.2）。

使用者 systemd 不能建立掛載命名空間，這兩個選項在演練用的暫時 unit 裡會被靜默忽略；
Landlock 不需要權限，能讓「只有指定路徑可寫」在核心層真的生效。必須在建立任何執行緒之前呼叫。
"""

from __future__ import annotations

import ctypes
import os
import struct
from pathlib import Path

_CREATE, _ADD_RULE, _RESTRICT = 444, 445, 446
_PR_SET_NO_NEW_PRIVS = 38
_WRITE_FILE, _TRUNCATE = 1 << 1, 1 << 14
# WRITE_FILE、REMOVE_*、MAKE_*、REFER、TRUNCATE；讀取與執行不設限
_DIR_WRITES = _WRITE_FILE | sum(1 << bit for bit in range(4, 15))


def restrict_writes(paths: list[str]) -> None:
    """之後本行程（含子行程、新執行緒）只能在 `paths` 之下建立、修改、刪除檔案。"""
    libc = ctypes.CDLL(None, use_errno=True)

    def check(result: int, what: str) -> int:
        if result < 0:
            raise OSError(ctypes.get_errno(), f"Landlock {what} 失敗")
        return result

    attr = struct.pack("=Q", _DIR_WRITES)
    ruleset = check(libc.syscall(_CREATE, attr, len(attr), 0), "create_ruleset")
    for path in paths:
        if not Path(path).exists():
            raise FileNotFoundError(f"可寫路徑不存在：{path}")
        access = _DIR_WRITES if Path(path).is_dir() else _WRITE_FILE | _TRUNCATE
        parent = os.open(path, os.O_PATH)
        rule = struct.pack("=Qi", access, parent)
        check(libc.syscall(_ADD_RULE, ruleset, 1, rule, 0), f"add_rule {path}")
        os.close(parent)
    check(libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), "no_new_privs")
    check(libc.syscall(_RESTRICT, ruleset, 0), "restrict_self")
    os.close(ruleset)
