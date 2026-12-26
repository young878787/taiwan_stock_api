"""工作名稱 → `JobFunction`。daemon 只認 `kstock.ingest.job` 的型別，實作在各自的 WP。"""

from __future__ import annotations

from kstock.config.settings import Settings
from kstock.db.backup import run_backup
from kstock.ingest.chips import institutional, issued_shares, margin
from kstock.ingest.corporate import corporate
from kstock.ingest.daily_prices import prices, prices_final
from kstock.ingest.job import IngestState, JobContext, JobFunction, JobResult
from kstock.ingest.reconcile import cross_check
from kstock.ingest.revenue import monthly_revenue
from kstock.ingest.trading_calendar import require_trading_day
from kstock.live.settle import intraday_bars
from kstock.obs import QualityGateFailed, get_logger, log_event
from kstock.obs.retention import disk_free_gb, run_retention
from kstock.serving import rebuild
from kstock.universe.weekly_refresh import weekly_refresh

_LOG = get_logger("scheduler", "maintenance")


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


def database_backup(ctx: JobContext) -> JobResult:
    """備份 PostgreSQL：狀態每天、行情每週；檔案位置見 `KSTOCK_BACKUP_DIR`。"""
    result = run_backup(ctx.settings, ctx.clock().date())
    detail = {"files": [str(p) for p in result.created], "removed": len(result.removed), "bytes": result.size}
    log_event(_LOG, "INFO", "database_backup_done", f"備份完成：{'、'.join(p.name for p in result.created)}", **detail)
    return JobResult(rows=len(result.created), detail=detail)


def daily_prices(ctx: JobContext) -> JobResult:
    """`prices` 是每個交易日最早的工作，由它確認日曆；後面的工作讀更新後的日曆即可。"""
    require_trading_day(ctx)
    return prices(ctx)


def serving_rebuild(ctx: JobContext) -> JobResult:
    """重建服務層。檢查全部標的、只重建輸入有變的，所以不需要上游告知改了哪些代碼。

    個別標的失敗時，其餘標的照常更新（失敗者保留舊輸出），但工作要以失敗收場：否則畫面停在
    舊資料卻沒有人知道。
    """
    report = rebuild(
        ctx.store,
        ctx.settings.serve_dir,
        provisional_volume_date=IngestState.load(ctx.settings).provisional_volume_date,
        today=ctx.clock().date(),
    )
    if report.failed:
        listed = "、".join(f"{f.symbol}（{f.code}）" for f in report.failed[:10])
        raise QualityGateFailed(f"{len(report.failed)} 檔建置失敗，保留舊輸出：{listed}")
    return JobResult(
        rows=report.rebuilt,
        detail={"rebuilt": report.rebuilt, "skipped": report.skipped, "excluded": len(report.excluded)},
    )


def default_registry(settings: Settings) -> dict[str, JobFunction]:
    """正式執行用的工作表。"""
    return {
        "weekly_refresh": weekly_refresh,
        "prices": daily_prices,
        "intraday_bars": intraday_bars,
        "prices_final": prices_final,
        "institutional": institutional,
        "monthly_revenue": monthly_revenue,
        "margin": margin,
        "corporate": corporate,
        "cross_check": cross_check,
        "issued_shares": issued_shares,
        "serving_rebuild": serving_rebuild,
        "maintenance": maintenance,
        "database_backup": database_backup,
    }
