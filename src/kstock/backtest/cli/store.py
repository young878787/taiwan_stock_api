"""結果存檔：`data/backtests/<日期時間>-<策略>-<雜湊前 8 碼>/`，每次一個資料夾。

先寫進暫存資料夾，全部完成才改名，中斷不會留下半份結果。資料夾裡有 `strategy.py` 與 `config.json`，
所以它本身就是一個可以重跑的策略資料夾。
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kstock.backtest.cli.session import backtests_dir
from kstock.backtest.strategy.errors import StrategyProblem
from kstock.config.settings import Settings
from kstock.obs import now_taipei

LAST = "last"
_ID = re.compile(r"[0-9]{8}-[0-9]{6}-.+-[0-9a-f]{8}(-[0-9]+)?")

EXIT_REASONS = {
    "signal": "反向訊號", "stop_loss": "停損", "take_profit": "停利", "trailing_stop": "移動停損",
    "max_hold": "持有到期", "rank_out": "跌出排名", "delisted": "下市",
    "atr_stop": "ATR 停損", "breakeven": "保本出場", "profit_lock": "鎖利", "atr_trail": "ATR 移動停損", "stale_exit": "久抱保本", "time_exit": "時間停損",
}
# 交易明細：契約欄名 → CSV 標題
TRADE_COLUMNS = {
    "id": "編號", "symbol": "代碼", "name": "名稱", "status": "狀態", "signal_date": "訊號日", "entry_date": "買進日", "entry_price": "買進價",
    "entry_shares": "買進股數", "entry_amount": "買進金額", "entry_cost": "買進手續費", "exit_date": "賣出日", "exit_price": "賣出價",
    "exit_shares": "賣出股數", "exit_amount": "賣出金額", "exit_cost": "賣出手續費與稅", "exit_reason": "賣出原因", "last_price": "最後價格",
    "holding_days": "持有交易日", "net_profit_twd": "淨損益", "net_return": "淨報酬率",
}


@dataclass(frozen=True)
class Saved:
    """一份保存的結果；`meta` 是 run.json。"""

    path: Path
    meta: dict[str, Any]

    @property
    def id(self) -> str:
        return self.path.name

    def result(self) -> dict[str, Any]:
        return json.loads((self.path / "result.json").read_text(encoding="utf-8"))

    def config(self) -> dict[str, Any]:
        return json.loads((self.path / "config.json").read_text(encoding="utf-8"))

    def trades(self) -> list[dict[str, str]]:
        path = self.path / "trades.csv"
        if not path.is_file():
            raise StrategyProblem(f"{self.id} 是最佳化，沒有交易明細；把最佳參數填進設定後用 kbt run 就會有")
        with path.open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))


def git_state(settings: Settings) -> dict[str, Any] | None:
    """程式的版本；不在 git 裡或沒有安裝 git 時為 None。"""

    def ask(*command: str) -> str:
        done = subprocess.run(["git", *command], cwd=settings.project_root, capture_output=True, text=True, check=True, timeout=10)
        return done.stdout.strip()

    try:
        return {"commit": ask("rev-parse", "HEAD"), "dirty": bool(ask("status", "--porcelain"))}
    except (OSError, subprocess.SubprocessError):
        return None


def new_id(strategy: str, spec_hash: str, created: str) -> str:
    stamp = re.sub(r"[-:]", "", created[:19]).replace("T", "-")
    name = re.sub(r"[^\w-]", "_", strategy)
    return f"{stamp}-{name}-{spec_hash[:8]}"


def dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def trades_csv(trades: Mapping[str, list]) -> str:
    """UTF-8 BOM 由寫檔時加上，Excel 才會用正確的編碼開啟。"""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(TRADE_COLUMNS.values())
    says = {"status": {"closed": "已賣出", "open": "持有中"}, "exit_reason": EXIT_REASONS}
    for row in zip(*(trades[name] for name in TRADE_COLUMNS), strict=True):
        writer.writerow(says[n].get(v, v) if n in says else "" if v is None else v for n, v in zip(TRADE_COLUMNS, row, strict=True))
    return out.getvalue()


def save(settings: Settings, run_id: str, files: Mapping[str, str | bytes]) -> Path:
    """回傳結果資料夾；同一秒跑了同樣的設定時，名稱加上流水號。"""
    root = backtests_dir(settings)
    root.mkdir(parents=True, exist_ok=True)
    draft = root / f".tmp-{run_id}-{os.getpid()}"
    try:
        draft.mkdir()
        for name, content in files.items():
            data = content if isinstance(content, bytes) else content.encode("utf-8-sig" if name.endswith(".csv") else "utf-8")
            (draft / name).write_bytes(data)
        final, count = root / run_id, 1
        while final.exists():
            count += 1
            final = root / f"{run_id}-{count}"
        draft.rename(final)
        return final
    finally:
        shutil.rmtree(draft, ignore_errors=True)


def history(settings: Settings, strategy: str | None = None) -> list[Saved]:
    """新到舊。"""
    found = []
    for path in sorted(backtests_dir(settings).glob("*/run.json"), key=lambda p: _order(p.parent.name), reverse=True):
        if _ID.fullmatch(path.parent.name):
            saved = Saved(path.parent, json.loads(path.read_text(encoding="utf-8")))
            if strategy is None or saved.meta["strategy"] == strategy:
                found.append(saved)
    return found


def _order(name: str) -> tuple[str, int]:
    """同一秒的流水號依數字排，-10 在 -9 之後。"""
    tail = re.search(r"-[0-9a-f]{8}-([0-9]+)$", name)
    return name[:15], int(tail[1]) if tail else 1


def find(settings: Settings, given: str) -> Saved:
    """完整編號、開頭幾碼，或 `last`。"""
    runs = history(settings)
    if not runs:
        raise StrategyProblem(f"{backtests_dir(settings)} 還沒有任何結果；先執行 kbt run <策略>")
    if given == LAST:
        return runs[0]
    matched = [run for run in runs if run.id == given] or [run for run in runs if run.id.startswith(given)]
    if not matched:
        raise StrategyProblem(f"沒有編號開頭是「{given}」的結果；用 kbt history 查看全部")
    if len(matched) > 1:
        listed = "、".join(run.id for run in matched[:5])
        raise StrategyProblem(f"「{given}」對到 {len(matched)} 份結果，請多打幾碼：{listed}")
    return matched[0]


def created_now() -> str:
    return now_taipei().isoformat(timespec="seconds")
