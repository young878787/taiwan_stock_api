"""`python -m kstock.coverage`：正本的覆蓋率報告（唯讀；Markdown＋JSON）。

回答「官方全市場資料補到哪裡、還缺哪幾天、哪些 FinMind 列官方沒有」。
「交易日」＝正本 daily 出現過的日期 ∪ 日曆表的交易日；兩者都沒有的日子看不出缺漏，
回補時抓不到的單位另見 checkpoint 一節。說明見 docs/guides/backfill.md。
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import polars as pl

from kstock.backfill_state import Checkpoint, checkpoint_path, latest_backup
from kstock.backfill_units import AVAILABLE_FROM, DAILY_TABLES, DEFAULT_START, MARKETS
from kstock.config.settings import Settings, settings
from kstock.ingest.corporate import coverage_gaps as build_gaps
from kstock.obs import now_taipei
from kstock.storage.parquet import ParquetStore

_INDEX_MARKET = {"TAIEX": "TSE", "TAIEX_TRI": "TSE", "TPEX": "OTC"}
_SAMPLE_DATES = 10
_UNLISTED = {
    "never": "官方從未列出（興櫃或入庫宇宙外代碼）",
    "reuse": "代碼重用（推定：期間有終止上市櫃事件）",
    "before": "興櫃期間（推定：早於官方第一筆）",
    "after": "官方最後一筆之後",
    "margin": "停牌（推定：融資券表仍列出）",
    "zero": "停牌（推定：零成交）",
    "other": "其他",
}


def _lazy(files: list[Path], columns: list[str]) -> pl.LazyFrame:
    frames = [pl.scan_parquet(f, hive_partitioning=False).select(columns) for f in files]
    return pl.concat(frames, how="vertical_relaxed")


def _scan(store: ParquetStore, table: str, columns: list[str]) -> pl.LazyFrame | None:
    files = store.normalized_files(table)
    return _lazy(files, columns) if files else None


def _by_year(store: ParquetStore, table: str) -> dict[str, list[Path]]:
    groups: dict[str, list[Path]] = {}
    for path in store.normalized_files(table):
        groups.setdefault(path.parent.name, []).append(path)
    return groups


def _kind() -> pl.Expr:
    source = pl.col("source").fill_null("")
    official = source.str.starts_with("twse") | source.str.starts_with("tpex")
    return pl.when(official).then(pl.lit("official")).when(source == "finmind").then(pl.lit("finmind")).otherwise(
        pl.lit("other")
    )


def _official_market() -> pl.Expr:
    source = pl.col("source").fill_null("")
    return pl.when(source.str.starts_with("twse")).then(pl.lit("TSE")).when(source.str.starts_with("tpex")).then(
        pl.lit("OTC")
    )


def _daily_counts(store: ParquetStore, start: date, end: date) -> pl.DataFrame:
    """(table, market, date, kind, rows)。非官方列的市場取自 daily（法人、融資券沒有 market 欄）。

    逐年分割彙總：一次 join 全部年份要吃掉數 GB 記憶體。
    """
    within = pl.col("date").is_between(start, end)
    daily = _by_year(store, "daily")
    schema = {"table": pl.Utf8, "market": pl.Utf8, "date": pl.Date, "kind": pl.Utf8, "rows": pl.UInt32}
    results = [pl.DataFrame(schema=schema)]

    def add(table: str, lazy: pl.LazyFrame) -> None:
        results.append(lazy.with_columns(pl.lit(table).alias("table")).select(list(schema)).cast(schema).collect())

    for table in DAILY_TABLES:
        for year, files in _by_year(store, table).items():
            market_files = daily.get(year)
            if table == "daily":
                lazy = _lazy(files, ["symbol", "market", "date", "source"]).filter(within)
            else:
                lazy = _lazy(files, ["symbol", "date", "source"]).filter(within)
                if market_files:
                    lookup = _lazy(market_files, ["symbol", "date", "market"])
                    lazy = lazy.join(lookup, on=["symbol", "date"], how="left")
                else:
                    lazy = lazy.with_columns(pl.lit(None, pl.Utf8).alias("market"))
            market = pl.coalesce(_official_market(), pl.col("market"), pl.lit("未知")).alias("market")
            add(table, lazy.with_columns(market).group_by("market", "date", _kind().alias("kind")).len("rows"))
    index = _scan(store, "index_daily", ["index_id", "date", "source"])
    if index is not None:
        grouped = index.filter(within).group_by(pl.col("index_id").alias("market"), "date", _kind().alias("kind"))
        add("index_daily", grouped.len("rows"))
    return pl.concat(results)


def _trading_days(store: ParquetStore, start: date, end: date) -> list[date]:
    days: set[date] = set()
    daily = _scan(store, "daily", ["date"])
    if daily is not None:
        days |= set(daily.unique().collect()["date"])
    calendar = store.read_normalized("calendar").filter((pl.col("market") == "TSE") & pl.col("is_trading_day"))
    days |= set(calendar["date"])
    return sorted(d for d in days if start <= d <= end)


def _manifests(data_dir: Path, pattern: str) -> list[pl.DataFrame]:
    return [
        pl.read_csv(path, infer_schema_length=0)
        for path in sorted((data_dir / "universe" / "manifests").glob(pattern))
    ]


def _seen_per_day(data_dir: Path, days: list[date]) -> dict[date, int]:
    """上市每日應有檔數的推估：存在區間 manifest（MI_INDEX 月抽樣）涵蓋該日的代碼數。"""
    files = [p for p in _manifests(data_dir, "tw_seen_*.csv") if "first_seen" in p.columns]
    if not files:
        return {}
    seen = files[-1].select(
        pl.col("first_seen").str.to_date("%Y-%m-%d"), pl.col("last_seen").str.to_date("%Y-%m-%d")
    )
    return {d: seen.filter((pl.col("first_seen") <= d) & (pl.col("last_seen") >= d)).height for d in days}


def _delists(data_dir: Path) -> pl.DataFrame:
    frames = [
        f.select("symbol", pl.col("delist_date").str.to_date("%Y-%m-%d", strict=False))
        for f in _manifests(data_dir, "delisted*.csv")
    ]
    if not frames:
        return pl.DataFrame(schema={"symbol": pl.Utf8, "delist_date": pl.Date})
    return pl.concat(frames).drop_nulls().unique().sort("symbol", "delist_date")


# ---------------------------------------------------------------- 各節


def _coverage(counts: pl.DataFrame, days: list[date], seen: dict[date, int]) -> tuple[list[dict], dict]:
    # 預先列出所有（表, 市場）：整串沒資料也要出現在報告裡
    expected = [(table, market) for table in DAILY_TABLES for market in MARKETS]
    expected += [("index_daily", index_id) for index_id in _INDEX_MARKET]
    cells: dict[tuple[str, str], dict[date, Counter]] = {key: {} for key in expected} if days else {}
    for table, market, day, kind, rows in counts.iter_rows():
        cells.setdefault((table, market), {}).setdefault(day, Counter())[kind] += rows
    result, missing = [], {}
    for (table, market), by_day in sorted(cells.items()):
        lookup = (("index", _INDEX_MARKET.get(market, "TSE")) if table == "index_daily" else (table, market))
        since = AVAILABLE_FROM.get(lookup, days[0] if days else DEFAULT_START)
        for year in sorted({d.year for d in days}):
            in_year = [d for d in days if d.year == year]
            # 官方有提供的期間要有官方列；官方沒有的期間（上櫃法人 2014-12 前）有任何列即可
            absent = [
                d for d in in_year
                if (by_day.get(d, {}).get("official", 0) == 0 if d >= since else not by_day.get(d))
            ]
            total = sum((by_day.get(d, Counter()) for d in in_year), Counter())
            estimated = None
            if market == "TSE" and table in DAILY_TABLES and seen:
                estimated = sum(seen.get(d, 0) for d in absent)
            result.append(
                {
                    "table": table, "market": market, "year": year, "trading_days": len(in_year),
                    "official_days": sum(1 for d in in_year if by_day.get(d, {}).get("official", 0)),
                    "missing_days": len(absent),
                    "expected_rows": total["official"],  # 應有＝官方日的官方名單；缺日另列推估值
                    "estimated_rows": estimated,
                    "actual_rows": sum(total.values()),
                    "sources": {kind: total[kind] for kind in ("official", "finmind", "other")},
                }
            )
            missing.setdefault(f"{table}/{market}", []).extend(d.isoformat() for d in absent)
    return result, missing


def _events(store: ParquetStore) -> list[dict]:
    events = store.read_normalized("adj_event")
    if events.is_empty():
        return []
    grouped = events.group_by(pl.col("ex_date").dt.year().alias("year"), "source").len("rows")
    return grouped.sort("year", "source").to_dicts()


def _overridden(log_dir: Path) -> dict[str, int]:
    """audit 日誌中各表被高優先序來源覆寫的列數（官方覆寫 FinMind）。"""
    totals: Counter = Counter()
    for path in sorted((log_dir / "audit").glob("audit-*.jsonl*")):
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"normalized_written"' not in line:
                    continue
                try:
                    extra = json.loads(line).get("extra") or {}
                    totals[extra["table"]] += int(extra["overridden"])
                except (ValueError, KeyError, TypeError):
                    continue
    return {table: n for table, n in sorted(totals.items()) if n}


def _unlisted(store: ParquetStore, delists: pl.DataFrame, start: date, end: date) -> dict:
    """兩市場都已有官方資料的日子裡，仍是 FinMind 的 daily 列＝官方當日沒列出的（代碼, 日期）。"""
    empty = {"uncovered_dates": 0, "summary": {}, "symbols": []}
    daily = _scan(store, "daily", ["symbol", "date", "volume_shares", "source"])
    if daily is None:
        return empty
    daily = daily.filter(pl.col("date").is_between(start, end))
    official = daily.filter(_kind() == "official")
    covered = (
        official.group_by("date").agg(_official_market().n_unique().alias("markets"))
        .filter(pl.col("markets") == 2).select("date").collect()
    )
    finmind = daily.filter(_kind() == "finmind").collect()
    rows = finmind.join(covered, on="date", how="semi")
    empty["uncovered_dates"] = finmind.join(covered, on="date", how="anti")["date"].n_unique()
    if rows.is_empty():
        return empty
    span = official.group_by("symbol").agg(first=pl.col("date").min(), last=pl.col("date").max()).collect()
    rows = rows.join(span, on="symbol", how="left")
    margin = _scan(store, "margin", ["symbol", "date", "source"])
    listed = (
        margin.filter(_kind() == "official").select("symbol", "date", on_margin=pl.lit(True)).collect()
        if margin is not None
        else pl.DataFrame(schema={"symbol": pl.Utf8, "date": pl.Date, "on_margin": pl.Boolean})
    )
    rows = rows.join(listed, on=["symbol", "date"], how="left")
    # 終止事件落在本列與官方第一筆之間（之前），或官方第一筆與本列之間（之中）
    events = (
        rows.select("symbol", "date", "first").join(delists, on="symbol")
        .group_by("symbol", "date")
        .agg(
            reuse_before=((pl.col("delist_date") >= pl.col("date")) & (pl.col("delist_date") < pl.col("first"))).any(),
            reuse_within=((pl.col("delist_date") >= pl.col("first")) & (pl.col("delist_date") < pl.col("date"))).any(),
        )
    )
    rows = rows.join(events, on=["symbol", "date"], how="left")
    early, late = pl.col("date") < pl.col("first"), pl.col("date") > pl.col("last")
    kind = (
        pl.when(pl.col("first").is_null()).then(pl.lit("never"))
        .when(early & pl.col("reuse_before")).then(pl.lit("reuse"))
        .when(early).then(pl.lit("before"))
        .when(late).then(pl.lit("after"))
        .when(pl.col("on_margin")).then(pl.lit("margin"))
        .when(pl.col("reuse_within")).then(pl.lit("reuse"))
        .when(pl.col("volume_shares") == 0).then(pl.lit("zero"))
        .otherwise(pl.lit("other"))
    )
    grouped = (
        rows.group_by("symbol", kind.alias("class"))
        .agg(rows=pl.len(), first=pl.col("date").min(), last=pl.col("date").max())
        .sort("class", "symbol")
    )
    symbols = [
        {**r, "class": _UNLISTED[r["class"]], "first": r["first"].isoformat(), "last": r["last"].isoformat()}
        for r in grouped.to_dicts()
    ]
    summary: dict[str, dict] = {}
    for r in symbols:
        cell = summary.setdefault(r["class"], {"rows": 0, "symbols": 0})
        cell["rows"] += r["rows"]
        cell["symbols"] += 1
    return {**empty, "summary": summary, "symbols": symbols}


def _delisted(store: ParquetStore, delists: pl.DataFrame, start: date, end: date) -> dict:
    """期間內終止上市櫃的代碼，正本在終止日（含）以前有沒有行情。"""
    target = delists.filter(pl.col("delist_date").is_between(start, end))
    daily = _scan(store, "daily", ["symbol", "date"])
    present: set[str] = set()
    if daily is not None and target.height:
        joined = daily.join(target.lazy(), on="symbol").filter(pl.col("date") <= pl.col("delist_date"))
        present = set(joined.select("symbol").unique().collect()["symbol"])
    codes = set(target["symbol"])
    return {"listed": len(codes), "present": len(present), "absent": sorted(codes - present)}


def _compare(store: ParquetStore, backup: Path | None) -> dict:
    """S3：抽樣 10 日，回補前備份的 FinMind 列 vs 現在的官方列。"""
    result = {"backup": str(backup) if backup else None, "rows": [], "examples": []}
    if backup is None:
        return result
    columns = ["symbol", "date", "close", "volume_shares", "source"]
    files = sorted((backup / "normalized" / "daily").glob("year=*/*.parquet"))
    current = _scan(store, "daily", columns)
    if not files or current is None:
        return result
    old = pl.concat([pl.scan_parquet(f, hive_partitioning=False).select(columns) for f in files]).filter(
        _kind() == "finmind"
    )
    new = current.filter(_kind() == "official")
    shared = old.select("date").unique().join(new.select("date").unique(), on="date").collect()["date"].sort()
    if not len(shared):
        return result
    step = max(1, len(shared) // _SAMPLE_DATES)
    dates = shared.gather_every(step, offset=step // 2).head(_SAMPLE_DATES).to_list()
    before = old.filter(pl.col("date").is_in(dates)).collect()
    after = new.filter(pl.col("date").is_in(dates)).collect()
    joined = before.join(after, on=["symbol", "date"], suffix="_official")
    close_diff = (pl.col("close") - pl.col("close_official")).abs() > 1e-6
    volume_diff = pl.col("volume_shares") != pl.col("volume_shares_official")
    stats = joined.group_by("date").agg(
        compared=pl.len(), close_diff=close_diff.sum(), volume_diff=volume_diff.sum()
    )
    only = before.join(after, on=["symbol", "date"], how="anti").group_by("date").len("only_finmind")
    table = pl.DataFrame({"date": dates}).join(stats, on="date", how="left").join(only, on="date", how="left")
    result["rows"] = [
        {k: (v.isoformat() if k == "date" else v or 0) for k, v in row.items()}
        for row in table.sort("date").to_dicts()
    ]
    examples = joined.filter(close_diff | volume_diff).sort(
        (pl.col("close") - pl.col("close_official")).abs(), descending=True, nulls_last=True
    )
    result["examples"] = [
        {
            "symbol": r["symbol"], "date": r["date"].isoformat(), "finmind_close": r["close"],
            "official_close": r["close_official"], "finmind_volume": r["volume_shares"],
            "official_volume": r["volume_shares_official"],
        }
        for r in examples.head(10).to_dicts()
    ]
    return result


def _checkpoint(settings_: Settings) -> tuple[dict, list[dict]]:
    counts: dict[str, Counter] = {}
    bad = []
    for (table, market, period), row in sorted(Checkpoint(checkpoint_path(settings_)).all().items()):
        counts.setdefault(f"{table}/{market}", Counter())[row.status] += 1
        if row.status in ("failed", "quarantined"):
            bad.append({"table": table, "market": market, "period": period, "status": row.status,
                        "message": row.message[:200]})
    return {key: dict(value) for key, value in counts.items()}, bad


def build_report(settings_: Settings | None = None, start: date = DEFAULT_START, end: date | None = None) -> dict:
    """讀正本、manifest、audit 日誌與 checkpoint，回傳可 JSON 序列化的報告。不寫任何檔案。"""
    settings_ = settings_ or settings
    now = now_taipei()
    end = end or now.date() - timedelta(days=1)
    store, data_dir = ParquetStore(settings_=settings_), Path(settings_.data_dir)
    days = _trading_days(store, start, end)
    coverage, missing = _coverage(_daily_counts(store, start, end), days, _seen_per_day(data_dir, days))
    delists = _delists(data_dir)
    checkpoint, bad = _checkpoint(settings_)
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "data_dir": str(data_dir),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "trading_days": len(days),
        "coverage": coverage,
        "missing": missing,
        "adj_events": _events(store),
        "overridden": _overridden(Path(settings_.log_dir)),
        "delisted": _delisted(store, delists, start, end),
        "endpoint_gaps": build_gaps(start, end),
        "compare": _compare(store, latest_backup(settings_)),
        "unlisted_finmind": _unlisted(store, delists, start, end),
        "checkpoint": checkpoint,
        "bad_units": bad,
    }


def summarize(report: dict) -> dict:
    """給排程寫 `quality/coverage.json` 的精簡版（不含逐日、逐代碼清單）。"""
    totals: dict[str, dict] = {}
    for row in report["coverage"]:
        cell = totals.setdefault(
            f"{row['table']}/{row['market']}",
            {"trading_days": 0, "official_days": 0, "missing_days": 0, "actual_rows": 0,
             "sources": {"official": 0, "finmind": 0, "other": 0}},
        )
        for key in ("trading_days", "official_days", "missing_days", "actual_rows"):
            cell[key] += row[key]
        for kind, n in row["sources"].items():
            cell["sources"][kind] += n
    for key, cell in totals.items():
        cell["recent_missing"] = report["missing"].get(key, [])[-10:]
    unlisted = report["unlisted_finmind"]
    return {
        **{key: report[key] for key in ("generated_at", "start", "end", "trading_days", "overridden",
                                        "endpoint_gaps", "checkpoint")},
        "totals": totals,
        "bad_units": len(report["bad_units"]),
        "unlisted_finmind": {"summary": unlisted["summary"], "uncovered_dates": unlisted["uncovered_dates"]},
    }


# ---------------------------------------------------------------- Markdown


def _ranges(dates: list[str], limit: int = 30) -> str:
    """日期清單壓成區段；相隔 7 天內（週末、短假）視為同一段。"""
    spans: list[list] = []
    for text in dates:
        day = date.fromisoformat(text)
        if spans and (day - spans[-1][1]).days <= 7:
            spans[-1][1:] = [day, spans[-1][2] + 1]
        else:
            spans.append([day, day, 1])
    parts = [f"{a}" if n == 1 else f"{a}～{b}（{n} 日）" for a, b, n in spans[:limit]]
    if len(spans) > limit:
        parts.append(f"…其餘 {len(spans) - limit} 段見 JSON")
    return "、".join(parts)


def _table(header: list[str], rows: list[list]) -> list[str]:
    def cell(value) -> str:
        if value is None:
            return "—"
        return f"{value:,}" if isinstance(value, int) else str(value)

    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(cell(v) if i else str(v) for i, v in enumerate(r)) + " |" for r in rows]
    return lines


def render_markdown(report: dict) -> str:
    compare, unlisted, delisted = report["compare"], report["unlisted_finmind"], report["delisted"]
    lines = [
        "# 覆蓋率報告",
        "",
        f"產出：{report['generated_at']}；資料：`{report['data_dir']}`；區間 {report['start']} ～ {report['end']}"
        f"（交易日 {report['trading_days']:,}）",
        "",
        "## 各表 × 市場 × 年",
        "",
        "應有列＝有官方資料之日的官方名單；缺日推估列只有上市能推（存在區間 manifest，MI_INDEX 月抽樣）。"
        "缺日＝官方有提供的期間沒有官方列（上櫃法人 2014-12 以前官方沒有，有任何列即不算缺）。",
        "",
    ]
    lines += _table(
        ["表", "市場", "年", "交易日", "官方日", "缺日", "應有列", "缺日推估列", "實有列", "官方", "FinMind", "其他"],
        [
            [r["table"], r["market"], str(r["year"]), r["trading_days"], r["official_days"], r["missing_days"],
             r["expected_rows"], r["estimated_rows"], r["actual_rows"], r["sources"]["official"],
             r["sources"]["finmind"], r["sources"]["other"]]
            for r in report["coverage"]
        ],
    )
    lines += ["", "## 缺日清單", ""]
    lines += [f"- {key}（{len(v):,} 日）：{_ranges(v)}" for key, v in report["missing"].items() if v] or ["- 無"]
    lines += ["", "## 除權息與復權事件", ""]
    lines += _table(["年", "來源", "筆數"], [[str(r["year"]), r["source"], r["rows"]] for r in report["adj_events"]])
    lines += ["", "端點起點限制（這些期間的事件查不到）："]
    lines += [f"- {line}" for line in report["endpoint_gaps"]] or ["- 無"]
    lines += ["", "## 官方覆寫列數（audit 日誌累計）", ""]
    lines += [f"- {table}：{n:,}" for table, n in report["overridden"].items()] or ["- 無紀錄"]
    lines += ["", "## 終止上市櫃代碼", "",
              f"期間內 {delisted['listed']} 檔，正本有行情 {delisted['present']} 檔，沒有 {len(delisted['absent'])} 檔："
              f"{'、'.join(delisted['absent'][:60]) or '無'}{'…' if len(delisted['absent']) > 60 else ''}"]
    lines += ["", "## 回補前 FinMind vs 官方（抽樣 10 日）", ""]
    if not compare["rows"]:
        lines.append("沒有回補前備份，或備份與官方資料沒有共同日期。")
    else:
        lines += [f"備份：`{compare['backup']}`", ""]
        lines += _table(
            ["日期", "比對檔數", "收盤不同", "股數不同", "僅 FinMind"],
            [[r["date"], r["compared"], r["close_diff"], r["volume_diff"], r["only_finmind"]] for r in compare["rows"]],
        )
        if compare["examples"]:
            lines += ["", "差異最大的列：", ""]
            lines += _table(
                ["代碼", "日期", "FinMind 收盤", "官方收盤", "FinMind 股數", "官方股數"],
                [list(r.values()) for r in compare["examples"]],
            )
    lines += [
        "", "## 官方當日未列出的 FinMind 列（只分類，未刪除、未改 market）", "",
        f"只看上市、上櫃兩邊都有官方資料的日子；另有 {unlisted['uncovered_dates']:,} 個日期尚未完整覆蓋、未分類。", "",
    ]
    lines += _table(["分類", "列數", "代碼數"], [[k, v["rows"], v["symbols"]] for k, v in unlisted["summary"].items()])
    lines += ["", "逐代碼明細（最多 100 筆，完整清單見 JSON）：", ""]
    lines += _table(
        ["代碼", "分類", "列數", "起", "迄"],
        [[r["symbol"], r["class"], r["rows"], r["first"], r["last"]] for r in unlisted["symbols"][:100]],
    )
    lines += ["", "## 回補 checkpoint", ""]
    lines += [f"- {k}：{v}" for k, v in report["checkpoint"].items()] or ["- 尚無 checkpoint"]
    lines += [f"  - {b['status']} {b['table']} {b['market']} {b['period']}：{b['message']}" for b in
              report["bad_units"][:40]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kstock.coverage", description="正本覆蓋率報告（唯讀）")
    parser.add_argument("--out", default=None, help="Markdown 輸出路徑（同名 .json 一併寫出）；省略就印到 stdout")
    parser.add_argument("--start", default=DEFAULT_START.isoformat(), help=f"起日（預設 {DEFAULT_START}）")
    parser.add_argument("--end", default=None, help="迄日（預設昨天）")
    ns = parser.parse_args(argv)
    end = date.fromisoformat(ns.end) if ns.end else None
    report = build_report(settings, date.fromisoformat(ns.start), end)
    text = render_markdown(report)
    if ns.out is None:
        sys.stdout.write(text)
        return 0
    out = Path(ns.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已寫出 {out} 與 {out.with_suffix('.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
