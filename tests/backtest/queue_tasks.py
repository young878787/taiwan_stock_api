"""test_jobs 用的假工作：要能被 spawn 子程序匯入，故放在獨立模組。"""

from __future__ import annotations

import os
import time


def sleep_task(spec_doc: dict, settings) -> dict:
    """睡 `initial_capital_twd` 秒後回報失敗（不需要合法結果就能走完流程）。"""
    time.sleep(spec_doc["initial_capital_twd"])
    return {"ok": False, "error_type": "no_data", "message": "睡醒了", "traceback": None}


def crash_task(spec_doc: dict, settings) -> dict:
    os._exit(1)


def raise_task(spec_doc: dict, settings) -> dict:
    raise RuntimeError("secret internal detail")


def pid_task(spec_doc: dict, settings) -> dict:
    return {"ok": False, "error_type": "no_data", "message": str(os.getpid()), "traceback": None}
