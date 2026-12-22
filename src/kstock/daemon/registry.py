"""工作名稱 → `JobFunction`。daemon 只認 `kstock.ingest.job` 的型別，實作在各自的 WP。"""

from __future__ import annotations

from kstock.config.settings import Settings
from kstock.ingest.job import JobContext, JobFunction, JobResult
from kstock.obs import get_logger, log_event
from kstock.obs.retention import disk_free_gb, run_retention

_LOG = get_logger("scheduler", "maintenance")
_PENDING = (
    "prices",
    "prices_final",
    "institutional",
    "margin",
    "corporate",
    "serving_rebuild",
    "cross_check",
    "weekly_refresh",
)


def maintenance(ctx: JobContext) -> JobResult:
    """日誌壓縮與保留期、磁碟可用空間。

    時鐘偏移（設計文件 R10）沒有檢查：標準庫無法量測偏移，要向外部 NTP 主機送封包；
    主機時間同步交給 systemd-timesyncd。磁碟燈號由健康檢查迴圈判定。
    """
    result = run_retention(ctx.settings.log_dir, now=ctx.clock())
    free = disk_free_gb(ctx.settings.data_dir)
    detail = {"compressed": len(result.compressed), "deleted": len(result.deleted), "disk_free_gb": round(free, 1)}
    log_event(_LOG, "INFO", "maintenance_done", "維護完成", **detail)
    return JobResult(rows=len(result.compressed) + len(result.deleted), detail=detail)


def _pending(name: str) -> JobFunction:
    def job(ctx: JobContext) -> JobResult:
        raise NotImplementedError(f"工作 {name} 尚未接上實作（由主控整合）")

    job.__doc__ = f"佔位：`{name}` 的實作由主控在整合 A2／A3／B 時接上。"
    return job


def default_registry(settings: Settings) -> dict[str, JobFunction]:
    """正式執行用的工作表。

    除 `maintenance` 外都是佔位（執行會 raise NotImplementedError，記為 failed 並告警），
    由主控整合時換成 ingest／serving 的真實入口；`settings` 留給那些入口建構依賴。
    """
    return {**{name: _pending(name) for name in _PENDING}, "maintenance": maintenance}
