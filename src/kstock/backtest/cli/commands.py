"""會讀行情計算的指令：`run`、`check`。"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from typing import Any

from kstock.backtest.blocks.check import RULES_VERSION
from kstock.backtest.cli import config, report, store
from kstock.backtest.cli.session import Ready, Session, open_session
from kstock.backtest.cli.text import Say, clear_progress, to_markdown, to_text
from kstock.backtest.worker.engine import Finished
from kstock.config.settings import Settings


def request(args: argparse.Namespace, settings: Settings) -> config.Request:
    overrides = {
        "symbols": args.symbols, "start": args.start, "end": args.end, "capital_twd": args.capital, "slippage_bps": args.slippage_bps,
        "price_limits": None if args.price_limits is None else args.price_limits == "on", "max_weight": args.max_weight,
    }
    return config.build(args.strategy, settings, config=args.config, overrides=overrides, assignments=args.set or ())


def meta(kind: str, session: Session, ready: Ready, finished: Finished, command: str, headline: Mapping[str, Any]) -> dict[str, Any]:
    """run.json：重現這次結果需要知道的事，以及清單要顯示的數字。"""
    asked, result = session.request, finished.result
    return {
        "schema_version": 1,
        "kind": kind,
        "state": "partial" if finished.partial else "done",
        "strategy": asked.folder.name,
        "title": asked.definition.title,
        "timeframe": asked.definition.cls.timeframe,
        "universe": ready.spec["universe"],
        "universe_label": session.universe_label(),
        "period": ready.spec["period"],
        "created_at": store.created_now(),
        "command": command,
        "git": store.git_state(session.settings),
        "strategy_sha256": asked.definition.sha256,
        "data_version": finished.data_version,
        "rules_version": RULES_VERSION,
        "spec_hash": result["spec_hash"],
        "fields": session.converted.fields(),
        "notes": ready.notes,
        "headline": dict(headline),
    }


def deliver(
    args: argparse.Namespace, session: Session, record: dict[str, Any], completed: Mapping[str, Any], result: Mapping[str, Any],
    sections: list, trades: Mapping[str, list] | None,
) -> None:
    """保存並輸出；`--json` 時標準輸出只有 JSON。"""
    path = None
    if not args.no_save:
        files: dict[str, str | bytes] = {
            "strategy.py": session.request.definition.source,
            "config.json": store.dump(completed),
            "result.json": store.dump(result),
            "report.md": to_markdown(f"{record['strategy']} {'回測' if record['kind'] == 'backtest' else '參數最佳化'}結果", sections),
        }
        if trades is not None:
            files["trades.csv"] = store.trades_csv(trades)
        run_id = store.new_id(record["strategy"], record["spec_hash"], record["created_at"])
        path = store.save(session.settings, run_id, files | {"run.json": store.dump(record)})  # 編號就是資料夾名稱
    clear_progress()
    if args.json:
        print(json.dumps({"id": path.name if path else None, "path": str(path) if path else None, "run": record, "config": completed, "result": result}, ensure_ascii=False))
        return
    print(to_text(sections), end="")
    print(f"\n已保存：{path}\n重看：kbt show {store.LAST}" if path else "\n沒有保存（--no-save）")


def run(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    asked = request(args, settings)
    with open_session(settings, asked, say) as session:
        ready, finished = session.backtest()
        completed = asked.complete(ready.spec)
        record = meta("backtest", session, ready, finished, command, report.headline(finished.result))
        deliver(args, session, record, completed, finished.result, report.sections(record, completed, finished.result), finished.trades)
    return 0


def check(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    asked = request(args, settings)
    with open_session(settings, asked, say) as session:
        ready = session.ready()
        fields = session.converted.fields()
    spec = ready.spec
    clear_progress()
    print(f"✓ {asked.folder.name}（{asked.definition.title}）通過檢查{'（策略、設定與資料都沒變，沿用先前的結果）' if ready.reused else ''}")
    print(f"  參數：{report.params_text(asked.values)}")
    print(f"  出場設定：{report.exits_text(asked.exits)}")
    print(f"  每檔金額：{report.sizing_text(asked.config, fields)}")
    for method, names in fields.items():
        print(f"  {method} 用到的欄位：{'、'.join(names) or '無'}")
    print(f"  期間：{spec['period']['start']}～{spec['period']['end']}；成交：{report.execution_text(spec['execution'])}")
    print("  輸出格式、可得時點與截斷重算都通過；截斷重算能抓到多數偷看未來的錯誤，不能證明絕對沒有")
    for note in ready.notes:
        print(f"  注意：{note}")
    return 0
