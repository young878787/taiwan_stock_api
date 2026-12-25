"""燈號判定（D11）。狀態頁、`/metrics` 與告警共用；純函式，資料由呼叫端蒐集成快照。

freshness 的截止時間讀 contracts/jobs.json。`lag_trading_days` 是該表最大日期落後
`expected_trading_day`（今天以前最近的交易日，今天是交易日就含今天）幾個交易日。
今天是交易日且未到該表截止時間時，容許落後 1 日；之後（含休市日）落後就是紅燈。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from json import loads
from pathlib import Path

from kstock.obs.clock import isoformat_ms, now_taipei

HEARTBEAT_STALE_S = 300
DISK_YELLOW_GB = 10
DISK_RED_GB = 2
RATE_LIMIT_YELLOW = 3  # 同一工作 1 小時內
HEALTH_RULES = (
    "heartbeat_stale",
    "freshness_lag",
    "quarantine_open",
    "job_failed",
    "quality_mismatch",
    "disk_low",
    "rate_limited",
)


@dataclass(frozen=True)
class TableFreshness:
    table: str
    last_date: date | None
    lag_trading_days: int | None  # None：表裡沒有資料


@dataclass(frozen=True)
class JobStatus:
    job: str
    last_state: str | None
    last_run_id: str | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None


@dataclass(frozen=True)
class HealthSnapshot:
    now: datetime  # 帶時區
    is_trading_day: bool  # 今天
    expected_trading_day: date | None
    heartbeat_age_s: float | None = None  # None：從未收到心跳
    tables: tuple[TableFreshness, ...] = ()
    jobs: tuple[JobStatus, ...] = ()
    quarantine_open: int = 0
    quality_mismatch: int = 0
    disk_free_gb: float | None = None  # None：未量測
    rate_limited_1h: Mapping[str, int] = field(default_factory=dict)  # 工作 → 次數
    data_version: str | None = None
    open_alerts: int = 0
    database_error: str | None = None  # 有值時，心跳、工作與告警都是未知


@dataclass(frozen=True)
class Reason:
    rule: str
    light: str  # yellow／red
    detail: str
    key: str  # 告警去重鍵，與 rule 組成唯一


@dataclass(frozen=True)
class TableLight:
    table: str
    last_date: date | None
    lag_trading_days: int | None
    light: str


@dataclass(frozen=True)
class HealthReport:
    overall: str
    tables: tuple[TableLight, ...]
    reasons: tuple[Reason, ...]
    snapshot: HealthSnapshot

    def to_status(self) -> dict:
        """contracts/api/system_status.schema.json。"""
        snap = self.snapshot

        def stamp(value: datetime | None) -> str | None:
            return None if value is None else isoformat_ms(value)

        return {
            "generated_at": isoformat_ms(snap.now),
            "overall": self.overall,
            "heartbeat_age_s": snap.heartbeat_age_s,
            "data_version": snap.data_version,
            "tables": [
                {
                    "table": t.table,
                    "last_date": None if t.last_date is None else t.last_date.isoformat(),
                    "lag_trading_days": t.lag_trading_days,
                    "light": t.light,
                }
                for t in self.tables
            ],
            "jobs": [
                {
                    "job": j.job,
                    "last_state": j.last_state,
                    "last_run_id": j.last_run_id,
                    "last_success_at": stamp(j.last_success_at),
                    "last_failure_at": stamp(j.last_failure_at),
                }
                for j in snap.jobs
            ],
            "reasons": [{"rule": r.rule, "light": r.light, "detail": r.detail} for r in self.reasons],
            "disk_free_gb": snap.disk_free_gb,
            "open_alerts": snap.open_alerts,
        }


def load_freshness_rules(contracts_dir: str | Path) -> dict[str, time]:
    """contracts/jobs.json 的 freshness → {表名: 紅燈時間}。"""
    doc = loads((Path(contracts_dir) / "jobs.json").read_text(encoding="utf-8"))
    return {
        item["table"]: time.fromisoformat(item["red_after"]) for job in doc["jobs"] for item in job["freshness"]
    }


def _freshness(snap: HealthSnapshot, rules: Mapping[str, time], clock: time) -> list[Reason]:
    by_name = {t.table: t for t in snap.tables}
    reasons = []
    for table, red_after in rules.items():
        entry = by_name.get(table)
        pending = 1 if snap.is_trading_day and clock < red_after else 0
        if entry is None:
            detail = f"{table} 沒有回報最新日期"
        elif entry.lag_trading_days is None:
            detail = f"{table} 沒有任何資料"
        elif entry.lag_trading_days > pending:
            detail = (
                f"{table} 資料至 {entry.last_date}，落後 {entry.lag_trading_days} 個交易日"
                f"（應有 {snap.expected_trading_day}）"
            )
        else:
            continue
        reasons.append(Reason("freshness_lag", "red", detail, key=table))
    return reasons


def evaluate(snapshot: HealthSnapshot, rules: Mapping[str, time]) -> HealthReport:
    """`rules` 來自 `load_freshness_rules`。理由依 `HEALTH_RULES` 順序。

    `database_unavailable` 不在 `HEALTH_RULES`：告警本身存在資料庫，那時記不下來，由 systemd 與 `kstock.ops status` 呈現。
    """
    snap = snapshot
    clock = now_taipei(lambda: snap.now).time()
    reasons: list[Reason] = []

    age = snap.heartbeat_age_s
    if snap.database_error is not None:
        reasons.append(Reason("database_unavailable", "red", snap.database_error, key="database"))
    elif age is None or age > HEARTBEAT_STALE_S:
        detail = "從未收到 collector 心跳" if age is None else f"collector 心跳已 {age:.0f} 秒未更新"
        reasons.append(Reason("heartbeat_stale", "red", detail, key="collector"))
    reasons += _freshness(snap, rules, clock)
    if snap.quarantine_open > 0:
        detail = f"有 {snap.quarantine_open} 批資料被隔離"
        reasons.append(Reason("quarantine_open", "red", detail, key="quarantine"))
    reasons += [
        Reason("job_failed", "red", f"工作 {j.job} 失敗（run_id={j.last_run_id}）", key=j.job)
        for j in snap.jobs
        if j.last_state == "failed"
    ]
    if snap.quality_mismatch > 0:
        detail = f"次日校驗：官方更正 {snap.quality_mismatch} 件"
        reasons.append(Reason("quality_mismatch", "yellow", detail, key="quality"))
    free = snap.disk_free_gb
    if free is not None and free < DISK_YELLOW_GB:
        light = "red" if free < DISK_RED_GB else "yellow"
        reasons.append(Reason("disk_low", light, f"資料磁碟剩 {free:.1f} GB", key="disk"))
    reasons += [
        Reason("rate_limited", "yellow", f"工作 {job} 1 小時內被限流 {count} 次", key=job)
        for job, count in sorted(snap.rate_limited_1h.items())
        if count >= RATE_LIMIT_YELLOW
    ]

    lagging = {r.key for r in reasons if r.rule == "freshness_lag"}
    reported = {t.table for t in snap.tables}
    entries = list(snap.tables) + [TableFreshness(name, None, None) for name in rules if name not in reported]
    tables = tuple(
        TableLight(t.table, t.last_date, t.lag_trading_days, "red" if t.table in lagging else "green")
        for t in entries
    )
    lights = {r.light for r in reasons}
    overall = "red" if "red" in lights else "yellow" if "yellow" in lights else "green"
    return HealthReport(overall, tables, tuple(reasons), snap)
