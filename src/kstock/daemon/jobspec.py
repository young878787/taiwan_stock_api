"""`contracts/jobs.json` → `JobSpec`（排程、重試、截止、連鎖、逾時）。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import time
from json import loads
from pathlib import Path

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True)
class JobSpec:
    name: str
    trigger: str  # daily／chained／next_trading_day／weekly
    at: time | None
    calendar: str | None  # daily 專用：trading_day／every_day
    weekday: int | None  # weekly 專用：週一 = 0
    upstreams: tuple[str, ...]  # 任一成功就觸發本工作
    downstream: tuple[str, ...]
    interval_min: int | None
    max_attempts: int | None
    deadline_at: time | None
    deadline_after_min: int | None
    timeout_min: int
    owns_dates: bool  # 負責讓某張表逐日齊全（契約有 freshness）：漏掉任何一天都是缺口


def load_jobs(contracts_dir: str | Path) -> dict[str, JobSpec]:
    """依檔案順序回傳 {名稱: JobSpec}。名稱重複或連鎖指向不存在的工作時 raise ValueError。

    連鎖以 `on_success` 與 `chained.after` 的聯集為準（兩種寫法描述同一條邊）。
    """
    doc = loads((Path(contracts_dir) / "jobs.json").read_text(encoding="utf-8"))
    raw = {job["name"]: job for job in doc["jobs"]}
    if len(raw) != len(doc["jobs"]):
        raise ValueError("jobs.json 有重複的工作名稱")

    upstreams: dict[str, list[str]] = {name: list(job["trigger"].get("after", [])) for name, job in raw.items()}
    for name, job in raw.items():
        for child in job["on_success"]:
            if child not in raw:
                raise ValueError(f"{name}.on_success 指向不存在的工作：{child}")
            if name not in upstreams[child]:
                upstreams[child].append(name)

    specs = {}
    for name, job in raw.items():
        if unknown := [u for u in upstreams[name] if u not in raw]:
            raise ValueError(f"{name} 的上游不存在：{unknown}")
        trigger, retry, deadline = job["trigger"], job["retry"], job["deadline"]
        specs[name] = JobSpec(
            name=name,
            trigger=trigger["type"],
            at=_time(trigger.get("at")),
            calendar=trigger.get("calendar"),
            weekday=WEEKDAYS.index(trigger["weekday"]) if "weekday" in trigger else None,
            upstreams=tuple(upstreams[name]),
            downstream=(),
            interval_min=retry.get("interval_min"),
            max_attempts=retry.get("max_attempts"),
            deadline_at=_time(deadline.get("at")),
            deadline_after_min=deadline.get("after_trigger_min"),
            timeout_min=job.get("timeout_min", doc["defaults"]["timeout_min"]),
            owns_dates=bool(job["freshness"]),
        )
    return {
        name: replace(spec, downstream=tuple(child for child, other in specs.items() if name in other.upstreams))
        for name, spec in specs.items()
    }


def _time(value: str | None) -> time | None:
    return None if value is None else time.fromisoformat(value)
