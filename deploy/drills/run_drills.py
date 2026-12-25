"""R-G 演練（可重複執行）：

    .venv/bin/python deploy/drills/run_drills.py --workdir <空資料夾> [typhoon quarantine kill watchdog catchup database schema dead backtest]

需要使用者層級的 systemd；不需要 sudo、不連外網、不讀寫真實資料。全部約 15 分鐘。
每一步的時間戳附加在 `<workdir>/drills.log`；結束（含失敗）時移除所有 kstock-drill-* unit。
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import signal
import time
from datetime import datetime
from pathlib import Path

import drill_harness as harness
import polars as pl
from drill_harness import API, BACKTEST, COLLECTOR, Drill, journal, show, wait_until


def _pid(unit: str = COLLECTOR) -> int:
    return int(show(unit, "MainPID")["MainPID"])


def _seccomp(drill: Drill, unit: str = COLLECTOR) -> None:
    status = Path(f"/proc/{_pid(unit)}/status").read_text(encoding="utf-8")
    picked = [line.replace("\t", " ") for line in status.splitlines() if line.startswith(("NoNewPrivs", "Seccomp:"))]
    drill.log(f"{unit} 行程：{picked}；{show(unit, 'MemoryMax', 'WatchdogUSec', 'Restart', 'NotifyAccess')}")


def _new_daemon(drill: Drill, old: int, since_events: int, timeout: float) -> int:
    """等到新行程送出 READY 並寫下 daemon_started。"""
    wait_until(lambda: _pid() not in (0, old), timeout, 0.2, "systemd 拉起新行程")
    wait_until(lambda: len(drill.events("daemon_started")) > since_events, timeout, 0.2, "daemon_started")
    return _pid()


def kill(drill: Drill) -> None:
    """kill -9 執行中的 collector：S7 要求 30 秒內拉起，中斷的工作要補跑。"""
    (drill.flags / "slow-prices").write_text("120", encoding="utf-8")
    drill.start(virtual_now="2026-12-21T14:29:50")
    wait_until(lambda: [r for r in drill.runs() if r["job"] == "prices" and r["state"] == "running"], 60, 1, "prices 執行中")
    _seccomp(drill)
    (drill.flags / "slow-prices").unlink()
    old, started = _pid(), len(drill.events("daemon_started"))
    killed = time.time()
    harness.systemctl("kill", "--signal=SIGKILL", "--kill-whom=main", COLLECTOR)
    drill.log(f"kill -9 pid {old}（prices 執行中）")
    new = _new_daemon(drill, old, started, 60)
    drill.log(f"新行程 pid {new}，READY＋daemon_started 距 kill {time.time() - killed:.1f} 秒")
    wait_until(drill.idle, 120, 1, "補跑完成")
    drill.log(f"補跑完成距 kill {time.time() - killed:.1f} 秒")
    for r in reversed(drill.runs()):
        if r["job"] == "prices" and r["trade_date"] == "2026-12-21":
            drill.log(f"  prices {r['run_id']} {r['trigger']} → {r['state']} {r['message'] or ''}")
    drill.log("journal：\n" + journal(COLLECTOR, killed))
    drill.stop()


def watchdog(drill: Drill) -> None:
    """主迴圈卡住：WatchdogSec=120（範本原值）到期後 systemd 砍掉重啟。"""
    drill.start(virtual_now="2026-12-21T10:00:00")
    wait_until(lambda: drill.events("daemon_started"), 60, 1, "啟動")
    time.sleep(35)  # 至少送過一次週期心跳
    old, started = _pid(), len(drill.events("daemon_started"))
    blocked = time.time()
    (drill.flags / "block-loop").touch()
    drill.log(f"注入主迴圈阻塞（pid {old}）")
    new = _new_daemon(drill, old, started, 200)
    drill.log(f"新行程 pid {new}，距注入 {time.time() - blocked:.1f} 秒；{show(COLLECTOR, 'NRestarts')}")
    log = journal(COLLECTOR, blocked)
    kept = [line for line in log.splitlines() if any(k in line for k in ("Watchdog", "Fatal Python", "drill_entry", "Scheduled restart", "Started", "Failed"))]
    drill.log("journal（節錄）：\n" + "\n".join(kept[:20]))
    drill.stop()


def catchup(drill: Drill) -> None:
    """停機跨 12/21、12/22 兩個交易日，12/23 重啟後依日期補齊（沙箱開啟：只有資料目錄可寫）。"""
    drill.seed(landlock=True)
    restarted = time.time()
    drill.start(virtual_now="2026-12-23T09:00:00", jobs="real", landlock=True)
    wait_until(lambda: len(drill.events("daemon_started")) >= 2, 60, 1, "重啟")

    def caught_up() -> bool:
        done = [r for r in drill.runs() if r["job"] == "serving_rebuild" and r["trade_date"] == "2026-12-22"]
        return bool(done) and drill.idle()

    wait_until(caught_up, 300, 2, "補跑完成")
    drill.log(f"補跑完成距重啟 {time.time() - restarted:.1f} 秒")
    _seccomp(drill)
    drill.log("\n".join(line for line in journal(COLLECTOR, restarted).splitlines() if "沙箱" in line))
    for e in [e for e in drill.events("job_started") if e["ts"] >= "2026-12-23"]:
        drill.log(f"  開始順序：{e['trade_date']} {e['job']}（{e['msg']}）")
    for r in reversed(drill.runs()):
        if r["trade_date"] >= "2026-12-21":
            drill.log(f"  {r['trade_date']} {r['job']:<15} {r['trigger']:<8} {r['state']:<8} rows={r['rows']} {r['message'] or ''}")
    for table in ("daily", "institutional", "margin"):
        frame = pl.read_parquet(drill.data / "normalized" / table / "**" / "*.parquet", hive_partitioning=False)
        counts = frame.group_by("date").len().sort("date").rows()
        drill.log(f"  正本 {table} 各日列數：{[(str(d), n) for d, n in counts]}")
    meta = json.loads((drill.data / "serve" / "meta" / "2330.json").read_text(encoding="utf-8"))
    drill.log(f"  服務層 2330 meta last_date={meta.get('last_date')} 分塊數={len(meta['chunks'])}")
    drill.stop()


def backtest(drill: Drill) -> None:
    """回測服務：沙箱下算得完；超過記憶體上限時工作標為失敗、看盤不受影響、服務自己恢復。"""
    drill.seed()
    drill.start(virtual_now="2026-12-23T09:00:00", jobs="real")  # 補跑兩天，回測至少要兩個交易日
    wait_until(lambda: drill.idle() and any(r["trade_date"] == "2026-12-22" for r in drill.runs()), 120, 1, "補跑完成")
    drill.stop()
    drill.start(API, jobs="real", landlock=True)
    drill.start(BACKTEST, landlock=True, overrides=("MemoryMax=1G",))
    wait_until(drill.status, 60, 0.5, "API 啟動")
    _seccomp(drill, BACKTEST)
    job = drill.backtest()
    drill.log(f"回測：state={job['state']} error={job['error']}")
    assert job["state"] == "done", job

    old, api_pid = _pid(BACKTEST), _pid(API)
    (drill.flags / "hog-memory").touch()
    began, answered = time.time(), []
    spec = {**harness.SPEC, "capital_twd": 2_000_000}
    job = drill.client.post("/api/v2/backtests", json=spec).raise_for_status().json()

    def failed() -> dict | None:
        asked = time.time()
        state = drill.client.get(f"/api/v2/backtests/{job['job_id']}").raise_for_status().json()
        drill.client.get("/api/v2/symbols/2330/meta").raise_for_status()
        answered.append(time.time() - asked)
        return state if state["state"] in ("done", "failed") else None

    state = wait_until(failed, 60, 0.05, "超過記憶體上限的工作結案")
    drill.log(
        f"超過記憶體上限：{time.time() - began:.1f} 秒後 state={state['state']} error={state['error']}；"
        f"期間 API 回應 {len(answered)} 次、最慢 {max(answered) * 1000:.0f} ms"
    )
    assert state["error"]["error_type"] == "out_of_memory", state
    assert _pid(API) == api_pid, "看盤服務不得受影響"
    wait_until(lambda: _pid(BACKTEST) not in (0, old), 60, 0.5, "回測服務重啟")
    job = drill.backtest({**harness.SPEC, "capital_twd": 3_000_000})
    drill.log(f"重啟後的下一件：state={job['state']}；{show(BACKTEST, 'NRestarts')}")
    assert job["state"] == "done", job
    drill.stop(BACKTEST)
    drill.stop(API)


def database(drill: Drill) -> None:
    """PostgreSQL 停掉再啟動：collector 與 API 自行恢復，停掉期間該跑的工作補跑。"""
    drill.seed()
    drill.start(API, jobs="real")
    drill.start(virtual_now="2026-12-21T14:29:40", jobs="real")
    wait_until(lambda: (s := drill.status()) and s["overall"] == "green", 60, 1, "綠燈")
    stopped = time.time()
    drill.cluster.stop()
    drill.log("停掉 PostgreSQL（14:30 的 prices 觸發前）")
    wait_until(lambda: drill.status() is None, 30, 0.5, "API 回 503")
    page, me = drill.client.get("/"), drill.client.get("/api/v2/auth/me")
    drill.log(f"停掉期間：GET / → {page.status_code}、GET /api/v2/auth/me → {me.status_code} {me.text}；API pid {_pid(API)}")
    assert me.status_code == 503
    drill.log("ops status：\n" + drill.ops("status"))
    time.sleep(45)  # 跨過 14:30，collector 期間持續重啟
    drill.log(f"collector：{show(COLLECTOR, 'ActiveState', 'SubState', 'NRestarts')}")
    drill.cluster.resume()
    resumed = time.time()
    drill.log(f"PostgreSQL 恢復（停了 {resumed - stopped:.0f} 秒）")
    wait_until(drill.status, 30, 0.5, "API 恢復")
    drill.log(f"API 恢復距資料庫啟動 {time.time() - resumed:.1f} 秒，不必重新登入")

    def caught_up() -> bool:
        done = [r for r in drill.runs() if r["job"] == "serving_rebuild" and r["trade_date"] == "2026-12-21"]
        return bool(done) and drill.idle()

    wait_until(caught_up, 180, 2, "工作補跑完成")
    drill.log(f"補跑完成距資料庫啟動 {time.time() - resumed:.1f} 秒")
    for r in reversed(drill.runs()):
        if r["trade_date"] == "2026-12-21":
            drill.log(f"  {r['trade_date']} {r['job']:<15} {r['trigger']:<8} {r['state']:<8} rows={r['rows']} {r['message'] or ''}")
    wait_until(lambda: (s := drill.status()) and s["overall"] == "green", 120, 2, "回到綠燈")
    drill.stop()
    drill.stop(API)


def schema(drill: Drill) -> None:
    """上游改欄名：跑真實 prices 工作，依 SOP 由燈號查到 payload，修好後重跑回到綠燈。"""
    drill.seed()
    drill.start(virtual_now="2026-12-21T14:29:30", jobs="real")
    drill.start(API, jobs="real")
    green = wait_until(lambda: (s := drill.status()) and s["overall"] == "green" and s, 60, 1, "綠燈")
    drill.log(f"故障前燈號 green（{green['generated_at']}）")
    (drill.flags / "rename-close").touch()
    drill.log("上游改欄名生效（收盤價 → 收盤價(元)），等 14:30 的 prices")

    def red():
        s = drill.status()
        return s if s and any(r["rule"] == "job_failed" for r in s["reasons"]) else None

    status = wait_until(red, 120, 0.5, "紅燈")
    seen = time.time()
    failed = next(r for r in drill.runs() if r["job"] == "prices" and r["state"] == "failed")
    virtual_seen = seen + drill.offset
    from_trigger = virtual_seen - _epoch(f"{failed['trade_date']}T14:30:00")
    from_failure = virtual_seen - _epoch(failed["finished_at"])
    drill.log(f"紅燈（API）：觸發後 {from_trigger:.1f} 秒、工作失敗後 {from_failure:.1f} 秒")
    drill.log(f"告警 webhook：{[(harness.stamp(t), text[:90]) for t, text in drill.sink.received]}")

    drill.log("SOP 1 燈號（GET /api/v2/system/status）：" + json.dumps({k: status[k] for k in ("overall", "reasons", "open_alerts")}, ensure_ascii=False))
    drill.log("SOP 2 ops status：\n" + drill.ops("status"))
    drill.log("SOP 3 ops jobs --since 1d --state failed：\n" + drill.ops("jobs", "--since", "1d", "--state", "failed"))
    run_id = failed["run_id"]
    drill.log(f"SOP 4 ops logs --run {run_id}：\n" + drill.ops("logs", "--run", run_id))
    drill.log(f"SOP 5 ops payload {run_id}：\n" + drill.ops("payload", run_id))
    payload = next((drill.data / "logs" / "payloads" / run_id).glob("*.json.gz"))
    body = json.loads(gzip.decompress(payload.read_bytes()))
    fields = next(t["fields"] for t in body["tables"] if t.get("fields", [""])[0] == "證券代號")
    drill.log(f"SOP 6 看現場的欄名：{fields}")
    fixture = drill.dir / "new-fixture.json"
    fixture.write_bytes(gzip.decompress(payload.read_bytes()))
    drill.log(f"SOP 7 現場轉成回歸樣本（演練寫到 {fixture.name}，實務上放 tests/fixtures/http/…）：{fixture.stat().st_size} bytes")
    drill.log(f"SOP 完成距紅燈 {time.time() - seen:.1f} 秒")

    (drill.flags / "rename-close").unlink()
    drill.stop()  # 部署修正＝重啟 collector
    drill.start(jobs="real")
    drill.log("修正後 ops rerun prices --date 2026-12-21：\n" + drill.ops("rerun", "prices", "--date", "2026-12-21"))
    rerun_done = time.time()
    fixed = wait_until(lambda: (s := drill.status()) and s["overall"] == "green" and s, 180, 2, "回到綠燈")
    drill.log(f"回到 green（{fixed['generated_at']}，open_alerts={fixed['open_alerts']}）")
    wait_until(lambda: drill.status()["open_alerts"] == 0, 120, 2, "告警解除")
    drill.log(f"告警解除距 rerun 成功 {time.time() - rerun_done:.1f} 秒；最後一則通知：{drill.sink.received[-1][1][:60]}")
    drill.log("ops alerts：\n" + drill.ops("alerts"))
    drill.stop()
    drill.stop(API)
    api_log = "".join(p.read_text(encoding="utf-8") for p in sorted((drill.data / "logs" / "api").glob("*.jsonl")))
    drill.log(f"API 日誌有 server_stopped（lifespan 有收尾）：{'server_stopped' in api_log}")


def _epoch(iso: str) -> float:
    moment = datetime.fromisoformat(iso)
    return (moment if moment.tzinfo else datetime.fromisoformat(f"{iso}+08:00")).timestamp()


def dead(drill: Drill) -> None:
    """collector 死掉且不重啟：API 燈號多久轉紅、有沒有人發告警。"""
    drill.seed()
    # 只有這個演練關掉重啟，模擬「死了起不來」
    drill.start(virtual_now="2026-12-21T10:00:00", jobs="fake", overrides=("Restart=no",))
    drill.start(API, jobs="fake")
    wait_until(lambda: (s := drill.status()) and s["overall"] == "green", 60, 1, "綠燈")
    time.sleep(35)
    before = len(drill.sink.received)
    killed = time.time()
    harness.systemctl("kill", "--signal=SIGKILL", "--kill-whom=main", COLLECTOR)
    drill.log("kill -9 collector（Restart=no）")
    status = wait_until(lambda: (s := drill.status()) and s["overall"] == "red" and s, 420, 2, "紅燈")
    drill.log(f"API 紅燈距 kill {time.time() - killed:.1f} 秒：{status['reasons']}")
    time.sleep(60)
    drill.log(
        f"kill 之後收到的告警 webhook：{drill.sink.received[before:]}；open_alerts={drill.status()['open_alerts']}；"
        f"{show(COLLECTOR, 'ActiveState', 'Result')}"
    )
    drill.stop(API)


def typhoon(drill: Drill) -> None:
    """臨時停市：工作等到 16:00 失敗轉紅，改日曆後重跑得到休市、燈號回綠。"""
    drill.seed()
    (drill.flags / "closed-20261221").touch()
    drill.start(virtual_now="2026-12-21T15:59:30", jobs="real")
    drill.start(API, jobs="real")

    def red():
        s = drill.status()
        return s if s and any(r["rule"] == "job_failed" for r in s["reasons"]) else None

    status = wait_until(red, 120, 0.5, "紅燈")
    drill.log(f"停市日 16:00 後燈號：{json.dumps(status['reasons'], ensure_ascii=False)}")
    drill.log("ops jobs --since 1d --state failed：\n" + drill.ops("jobs", "--since", "1d", "--state", "failed"))
    drill.log("collector 還在跑就改日曆：\n" + _mark_closed(drill))
    drill.stop()
    drill.log("停掉 collector 後改日曆：\n" + _mark_closed(drill))
    drill.start(jobs="real")
    drill.log("ops rerun prices --date 2026-12-21：\n" + drill.ops("rerun", "prices", "--date", "2026-12-21"))
    fixed = wait_until(lambda: (s := drill.status()) and s["overall"] == "green" and s["open_alerts"] == 0 and s, 180, 2, "綠燈")
    drill.log(f"回到 green（{fixed['generated_at']}）：daily {fixed['tables'][0]}")
    drill.stop()
    drill.stop(API)


def _mark_closed(drill: Drill) -> str:
    env = {**os.environ, **drill.environment(None, "real", False)}
    command = (str(harness.PYTHON), str(harness.DEPLOY / "mark_closed.py"), "2026-12-21", "--note", "颱風停市")
    done = harness.run(*command, env=env, check=False, timeout=120)
    return done.stdout + done.stderr


def quarantine(drill: Drill) -> None:
    """閘門隔離：列數不足整批隔離轉紅，查批次、上游恢復後重跑、移走批次回到綠燈。"""
    drill.seed()
    (drill.flags / "truncate").touch()
    drill.start(virtual_now="2026-12-21T14:29:30", jobs="real")
    drill.start(API, jobs="real")

    def red():
        s = drill.status()
        return s if s and any(r["rule"] == "quarantine_open" for r in s["reasons"]) else None

    status = wait_until(red, 120, 0.5, "紅燈")
    drill.log(f"燈號：{json.dumps(status['reasons'], ensure_ascii=False)}")
    drill.log("ops jobs --since 1d --state quarantined：\n" + drill.ops("jobs", "--since", "1d", "--state", "quarantined"))
    batch = next((drill.data / "quarantine").glob("*/*.parquet"))
    drill.log(f"ops logs --run {batch.stem} --level ERROR：\n" + drill.ops("logs", "--run", batch.stem, "--level", "ERROR"))
    query = "import sys, polars as pl; df = pl.read_parquet(sys.argv[1]); print(df.height, '列'); print(df.head(3))"
    drill.log("查批次：\n" + harness.run(str(harness.PYTHON), "-c", query, str(batch), timeout=60).stdout)

    (drill.flags / "truncate").unlink()
    drill.log("上游恢復後 ops rerun prices --date 2026-12-21：\n" + drill.ops("rerun", "prices", "--date", "2026-12-21"))
    drill.log(f"重跑成功但批次還在：{json.dumps(drill.status()['reasons'], ensure_ascii=False)}")
    archive = drill.data / "quarantine_resolved" / batch.parent.name
    archive.mkdir(parents=True, exist_ok=True)
    batch.rename(archive / batch.name)
    fixed = wait_until(lambda: (s := drill.status()) and s["overall"] == "green" and s["open_alerts"] == 0 and s, 180, 2, "綠燈")
    drill.log(f"移走批次後 green（{fixed['generated_at']}）")
    drill.stop()
    drill.stop(API)


DRILLS = {"backtest": backtest, "quarantine": quarantine, "typhoon": typhoon, "kill": kill, "watchdog": watchdog, "catchup": catchup, "database": database, "schema": schema, "dead": dead}


def main() -> int:
    parser = argparse.ArgumentParser(description="kstock 部署演練（R-G）")
    parser.add_argument("--workdir", type=Path, required=True, help="演練資料與紀錄（會覆寫其中的子資料夾）")
    parser.add_argument("drills", nargs="*", metavar="|".join(DRILLS), help="省略 = 全部")
    args = parser.parse_args()
    if unknown := [d for d in args.drills if d not in DRILLS]:
        parser.error(f"未知的演練：{unknown}")
    workdir = args.workdir.resolve()
    if workdir.is_relative_to(harness.ROOT):
        parser.error("--workdir 不得放在 repo 裡")
    workdir.mkdir(parents=True, exist_ok=True)
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # 被中止時也要清掉 unit
    failed = []
    for name in args.drills or DRILLS:
        print(harness.cleanup())
        drill = Drill(workdir, name)
        drill.log(f"===== 開始 {name}：{DRILLS[name].__doc__.splitlines()[0]}")
        try:
            DRILLS[name](drill)
            drill.log(f"===== 通過 {name}")
        except Exception as exc:
            failed.append(name)
            drill.log(f"===== 失敗 {name}：{type(exc).__name__}: {exc}")
            for unit in (COLLECTOR, API, BACKTEST):
                drill.log(journal(unit, drill.started)[-3000:])
        finally:
            drill.close()
            drill.log("清理後 systemctl --user list-units 'kstock-drill-*' --all：\n" + harness.cleanup())
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
