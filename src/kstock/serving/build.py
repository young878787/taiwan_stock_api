"""服務層建置：讀一次 daily → 逐檔組分塊與 meta → 只寫指紋有變的標的。

單一標的失敗（價格非分、日期重複、除權息事件不合規、寫檔錯誤）只記錄並保留它的舊輸出，
不影響其他標的。
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from math import isfinite
from pathlib import Path

import polars as pl

from kstock.models.schema import ADJ_KINDS
from kstock.obs import get_logger, log_event, now_taipei
from kstock.serving import layout
from kstock.serving.catalog import SymbolInfo, load_catalog
from kstock.serving.kbr import COLUMNS, KbrError, pack, prepare
from kstock.storage.parquet import ParquetStore

_LARGEST = 10

_log = get_logger("serving", "build")


@dataclass(frozen=True)
class SymbolFailure:
    symbol: str
    error_type: str  # quality_gate（資料不合規）或 bug
    code: str  # KbrError 代碼、"adj_event" 或例外類別名
    message: str


@dataclass(frozen=True)
class RebuildReport:
    rebuilt: int = 0  # 換了分塊或 meta 內容的檔數
    skipped: int = 0  # 輸入沒變
    meta_refreshed: int = 0  # 略過的檔裡只更新 data_version 的 meta 數
    chunks_written: int = 0
    removed_chunks: int = 0  # 超過保留期而刪除
    duration_seconds: float = 0.0
    data_version: str | None = None
    largest_chunks: tuple[tuple[str, int], ...] = ()  # 現行分塊中 br 最大者 (檔名, bytes)
    failed: tuple[SymbolFailure, ...] = ()
    excluded: tuple[str, ...] = ()  # 代碼或市場不符契約


class _BadAdjustEvent(ValueError):
    pass


@dataclass(frozen=True)
class _Plan:
    symbol: str
    meta: dict
    chunks: tuple[tuple[str, bytes], ...]  # (檔名, 內容)
    fingerprint: str


def _adjust_events(rows: list[dict], last_date: date) -> list[dict]:
    """ex_date 晚於最後一根 K 棒的事件還沒生效，放進去會讓前復權的最新價不等於真實價。"""
    events = []
    for row in sorted(rows, key=lambda r: r["ex_date"]):
        if row["ex_date"] > last_date:
            break
        prices = (row["prev_close"], row["ref_price"])
        if row["kind"] not in ADJ_KINDS or not all(p is not None and isfinite(p) and p > 0 for p in prices):
            raise _BadAdjustEvent(f"{row['ex_date']} 除權息事件不合規：kind={row['kind']!r}、價格={prices}")
        events.append(
            {
                "ex_date": row["ex_date"].isoformat(),
                "prev_close": row["prev_close"],
                "ref_price": row["ref_price"],
                "kind": row["kind"],
            }
        )
    return events


def _plan(
    info: SymbolInfo,
    prepared: pl.DataFrame,
    days: pl.Series,
    span: dict,
    events: list[dict],
    provisional: date | None,
    data_version: str,
) -> _Plan:
    offset, rows, hist = span["offset"], span["rows"], span["hist_rows"]
    chunks, described = [], []
    for part, start, length in (("tail", offset + hist, rows - hist), ("hist", offset, hist)):
        if not length:
            continue
        content = pack(prepared, start, length)
        digest = hashlib.sha256(content).hexdigest()
        name = f"{info.symbol}.{part}.{digest[:16]}.kbr"
        chunks.append((name, content))
        described.append(
            {
                "part": part,
                "url": layout.chunk_url(name),
                "rows": length,
                "first_date": days[start].isoformat(),
                "last_date": days[start + length - 1].isoformat(),
                "sha256": digest,
                "bytes": len(content),
            }
        )
    last_date = span["last_date"]
    meta = {
        "schema_version": 1,
        **{k: v for k, v in info.listing().items() if k != "status"},
        "tick_rule": info.tick_rule,
        "last_date": last_date.isoformat(),
        "provisional_volume_date": last_date.isoformat() if provisional == last_date else None,
        "data_version": data_version,
        "chunks": described,
        "adjust_events": _adjust_events(events, last_date),
    }
    stable = {k: v for k, v in meta.items() if k != "data_version"}
    return _Plan(info.symbol, meta, tuple(chunks), hashlib.sha256(layout.dumps(stable)).hexdigest())


def _up_to_date(serve_dir: Path, entry: dict | None, plan: _Plan) -> bool:
    return (
        entry is not None
        and entry["fingerprint"] == plan.fingerprint
        and layout.meta_path(serve_dir, plan.symbol).is_file()
        and all(path.is_file() for name, _ in plan.chunks for path in layout.chunk_files(serve_dir, name))
    )


def _commit(serve_dir: Path, plan: _Plan) -> tuple[dict, int]:
    """分塊全部寫好才換 meta；回傳（manifest 紀錄, 寫出的分塊數）。"""
    files, written = {}, 0
    for name, content in plan.chunks:
        files[name], wrote = layout.ensure_chunk(serve_dir, name, content)
        written += wrote
    layout.write_if_changed(layout.meta_path(serve_dir, plan.symbol), layout.dumps(plan.meta))
    return {"fingerprint": plan.fingerprint, "files": files}, written


def _failure(symbol: str, exc: Exception) -> SymbolFailure:
    if isinstance(exc, (KbrError, _BadAdjustEvent)):
        error_type, code, exc_info = "quality_gate", getattr(exc, "code", "adj_event"), None
    else:
        error_type, code, exc_info = "bug", type(exc).__name__, exc
    log_event(
        _log,
        "ERROR",
        "symbol_failed",
        f"{symbol} 建置失敗，保留舊輸出：{exc}",
        symbol=symbol,
        error_type=error_type,
        code=code,
        exc_info=exc_info,
    )
    return SymbolFailure(symbol, error_type, code, str(exc))


def rebuild(
    store: ParquetStore,
    serve_dir: Path,
    *,
    provisional_volume_date: date | None,
    symbols: Collection[str] | None = None,
    today: date | None = None,
    workers: int | None = None,
) -> RebuildReport:
    """依正本更新 `serve_dir`；同一時間只能有一個寫入者。

    - `symbols=None` 檢查全部標的，否則只檢查指定者；兩者都只重建輸入有變的，`symbols.json` 一律更新。
      manifest 遺失或損壞時改做全量檢查。
    - `provisional_volume_date`：該日成交量仍是暫值；只標在最後一根就是該日的標的。
    - `today` 決定 tail（去年 1/1 起）與 hist 的切點，預設台北今天。
    - `workers`：壓縮與寫檔的執行緒數，預設 CPU 數的一半。
    """
    started = time.perf_counter()
    serve_dir = Path(serve_dir)
    today = today or now_taipei().date()
    workers = workers or max(1, (os.cpu_count() or 2) // 2)

    daily = store.read_normalized("daily")
    if daily.is_empty():
        # 多半是資料目錄設錯，不得因此清掉既有輸出
        log_event(_log, "WARNING", "rebuild_skipped", "daily 沒有資料，服務層維持原狀", error_type="quality_gate")
        return RebuildReport(duration_seconds=time.perf_counter() - started)
    data_version = store.data_version()
    daily = daily.select("symbol", "market", *COLUMNS).sort("symbol", "date")
    tail_start = date(today.year - 1, 1, 1)
    summary = daily.group_by("symbol", maintain_order=True).agg(
        pl.len().alias("rows"),
        (pl.col("date") < tail_start).sum().alias("hist_rows"),
        pl.col("date").last().alias("last_date"),
        pl.col("market").last(),
    ).with_columns((pl.col("rows").cum_sum() - pl.col("rows")).alias("offset"))
    catalog, excluded = load_catalog(store, summary)
    if excluded:
        log_event(
            _log,
            "WARNING",
            "symbols_excluded",
            f"{len(excluded)} 檔代碼或市場不符契約，未建置",
            excluded=excluded,
        )

    manifest = layout.Manifest.load(serve_dir)
    if manifest is None:
        manifest, symbols = layout.Manifest(), None
    requested = set(manifest.symbols) | set(catalog) if symbols is None else set(symbols)
    for symbol in requested & set(manifest.symbols) - set(catalog):
        layout.meta_path(serve_dir, symbol).unlink(missing_ok=True)
        del manifest.symbols[symbol]

    events: dict[str, list[dict]] = {}
    for row in store.read_normalized("adj_event").to_dicts():
        events.setdefault(row["symbol"], []).append(row)
    spans = {row["symbol"]: row for row in summary.to_dicts()}
    prepared, days = prepare(daily), daily["date"]

    pending: list[_Plan] = []
    failed: list[SymbolFailure] = []
    skipped = meta_refreshed = chunks_written = rebuilt = 0
    for symbol in sorted(requested & set(catalog)):
        try:
            plan = _plan(
                catalog[symbol],
                prepared,
                days,
                spans[symbol],
                events.get(symbol, []),
                provisional_volume_date,
                data_version,
            )
            if _up_to_date(serve_dir, manifest.symbols.get(symbol), plan):
                skipped += 1
                meta_refreshed += layout.write_if_changed(
                    layout.meta_path(serve_dir, symbol), layout.dumps(plan.meta)
                )
            else:
                pending.append(plan)
        except Exception as exc:  # 隔離單一標的，分類後記錄
            failed.append(_failure(symbol, exc))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [(plan.symbol, pool.submit(_commit, serve_dir, plan)) for plan in pending]
        for symbol, future in futures:
            try:
                manifest.symbols[symbol], written = future.result()
                chunks_written += written
                rebuilt += 1
            except Exception as exc:  # 同上；在主執行緒記錄以保留 run_id 脈絡
                failed.append(_failure(symbol, exc))

    listing = {
        "schema_version": 1,
        "data_version": data_version,
        "symbols": [catalog[s].listing() for s in sorted(catalog)],
    }
    layout.write_if_changed(layout.symbols_path(serve_dir), layout.dumps(listing))
    removed = manifest.sweep(serve_dir)
    manifest.save(serve_dir)

    sizes = (item for entry in manifest.symbols.values() for item in entry["files"].items())
    report = RebuildReport(
        rebuilt=rebuilt,
        skipped=skipped,
        meta_refreshed=meta_refreshed,
        chunks_written=chunks_written,
        removed_chunks=removed,
        duration_seconds=time.perf_counter() - started,
        data_version=data_version,
        largest_chunks=tuple(sorted(sizes, key=lambda item: (-item[1], item[0]))[:_LARGEST]),
        failed=tuple(failed),
        excluded=tuple(excluded),
    )
    log_event(
        _log,
        "INFO",
        "rebuild_done",
        f"服務層建置完成：重建 {rebuilt}、略過 {skipped}、失敗 {len(failed)}",
        rows=daily.height,
        duration_ms=round(report.duration_seconds * 1000, 1),
        rebuilt=rebuilt,
        skipped=skipped,
        failed=len(failed),
        chunks_written=chunks_written,
    )
    return report
