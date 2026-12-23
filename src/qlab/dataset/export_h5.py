"""台股日K → RD-Agent fin_factor 資料格式（daily_pv.h5）轉換。

RD-Agent 的 ``fin_factor`` 情境預設從 qlib 下載**中國 A 股**日K（``daily_pv.h5``），
與本專案 ``data/normalized/daily`` 的台股資料無關。本模組把台股日K轉成
fin_factor 期望的格式，並透過環境變數把 ``FACTOR_CoSTEER_DATA_FOLDER``
指到台股版資料目錄（``rdagent_runner`` 已自動注入），讓因子演化直接跑台股。

目標格式（與 RD-Agent ``factor_data_template`` 一致）：

- HDF5，key=``data``
- MultiIndex ``(datetime, instrument)``，instrument 為 ``{market}{symbol}``（如 ``TSE2330``）
- 欄位 ``$open $close $high $low $volume $factor``（$volume 為股；$factor 為累積復權因子）

復權來源（``--adjust-source``，實際使用的來源寫進資料夾的 README.md）：

- ``official``（預設）：正本 ``adj_event``（官方除權息、減資、面額變更、分割），以
  :func:`kstock.serving.adjust.backward_factors` 向後復權；事件涵蓋不足即報錯，不退回其他來源。
- ``finmind``／``yfinance``：舊來源，須明確指定；抓取失敗超過 1% 即報錯。

用法::

    uv run python -m qlab export-h5            # 正式版 + debug 子集（含復權因子）
    uv run python -m qlab export-h5 --debug-symbols 10
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import polars as pl

from kstock.config.settings import settings as kstock_settings
from kstock.ingest.corporate import coverage_gaps
from kstock.serving.adjust import backward_factors
from kstock.storage.parquet import ParquetStore

from qlab.universe import MARKET_PREFIX, legacy_universe_warning

PRICE_COLUMNS = ["$open", "$close", "$high", "$low", "$volume", "$factor"]
_NOTE_PREFIX = "- 復權來源："
UNRECORDED_NOTE = "來源 h5 未記錄（舊版匯出，可能不含減資／分割復權）；請重跑 export-h5"
_MAX_FAILED_RATIO = 0.01
# 事件表的首末日與日K首末日最多差這麼多天（全市場幾乎每週都有事件）
_COVERAGE_SLACK_DAYS = 90


class AdjustCoverageError(RuntimeError):
    """正本 adj_event 是空的或涵蓋不足，不能當復權來源。"""


@dataclass(frozen=True)
class ExportReport:
    path: Path
    n_rows: int
    n_symbols: int
    start: str
    end: str
    n_adjusted: int = 0  # 期間內 $factor 不為 1 的標的數
    note: str = ""  # 實際使用的復權來源（同 README）
    failed: tuple[str, ...] = ()  # 舊來源抓取失敗、$factor 為 1.0 的標的
    missing: tuple[str, ...] = ()  # 市值名單中、來源資料集沒有的代碼


def with_latest_market(df: pl.DataFrame) -> pl.DataFrame:
    """每個代碼一律用最後一筆的市場別，讓一檔股票只有一個 ``{market}{symbol}`` 鍵。

    官方資料的 ``market`` 是當時的市場；不統一的話，上櫃轉上市的股票會被切成兩個標的。
    """
    return df.with_columns(pl.col("market").sort_by("date").last().over("symbol"))


def _load_daily() -> pl.DataFrame:
    """讀取 data/normalized/daily 全部年分 parquet。"""
    root = kstock_settings.normalized_dir / "daily"
    files = sorted(root.glob("year=*/*.parquet"))
    if not files:
        raise FileNotFoundError(f"找不到台股日K parquet：{root}")
    return with_latest_market(pl.read_parquet(files))


def _fetch_adjust_factors(
    symbols: list[tuple[str, str]], start: str, end: str
) -> tuple[dict[str, pd.Series], list[str]]:
    """用 yfinance 逐標的計算復權因子（Adj Close / Close）。

    回傳 ({instrument: factor_series_by_date}, 抓取失敗的 instrument)。
    例外與空回應都算失敗（yfinance 限流時回空表而不拋例外）。
    """
    from kstock.adapters.yfinance import yf_symbol

    try:
        import yfinance as yf
    except ImportError as exc:
        raise RuntimeError("未安裝 yfinance，無法使用 --adjust-source yfinance") from exc

    out: dict[str, pd.Series] = {}
    failed: list[str] = []
    for market, sym in symbols:
        ysym = yf_symbol(sym, market)
        instrument = f"{market}{sym}"
        try:
            h = yf.Ticker(ysym).history(start=start, end=end, auto_adjust=False)
            if h is None or len(h) == 0 or "Adj Close" not in h.columns:
                failed.append(instrument)
                continue
            factor = (h["Adj Close"] / h["Close"]).dropna()
            if len(factor) == 0:
                failed.append(instrument)
                continue
            factor.index = pd.to_datetime(factor.index).date
            out[instrument] = factor
        except Exception:
            failed.append(instrument)
    return out, failed


def _num(value: Any) -> float:
    """FinMind 欄位 → float（空字串/None/非數字回 0）。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return 0.0
    return f if f == f else 0.0  # NaN 防禦


def _fetch_dividend_events(
    symbols: list[tuple[str, str]], start: str
) -> tuple[dict[str, list[tuple[Any, float, float]]], list[str]]:
    """用 FinMind ``TaiwanStockDividend`` 抓除權息事件。

    回傳 ({instrument: [(ex_date, cash_per_share, stock_ratio), ...]}, 抓取失敗的 instrument)：
    - ex_date：除權息交易日（現金/股票股利擇一有值即為事件日）
    - cash_per_share：每股現金股利（元）
    - stock_ratio：每股配股率（股）；FinMind 股票股利欄位以面額 10 元記載 → /10
    沒有事件的標的不會出現在 dict（factor=1.0）；抓取失敗另外列出，由呼叫端決定是否中止。
    """
    from kstock.adapters.finmind import FinMindAdapter

    adapter = FinMindAdapter()
    out: dict[str, list[tuple[Any, float, float]]] = {}
    failed: list[str] = []
    for market, sym in symbols:
        instrument = f"{market}{sym}"
        try:
            rows = adapter.fetch_rows("TaiwanStockDividend", data_id=sym, start_date=start)
        except Exception:
            failed.append(instrument)
            continue
        events = []
        for r in rows:
            cash = _num(r.get("CashEarningsDistribution")) + _num(r.get("CashStatutorySurplus"))
            stock = _num(r.get("StockEarningsDistribution")) + _num(r.get("StockStatutorySurplus"))
            ratio = stock / 10.0  # 面額 10 元 → 配股率
            ex = r.get("CashExDividendTradingDate") or r.get("StockExDividendTradingDate")
            if not ex:
                continue
            try:
                ex_date = datetime.strptime(ex, "%Y-%m-%d").date()
            except (TypeError, ValueError):
                continue
            if cash <= 0 and ratio <= 0:
                continue
            events.append((ex_date, cash, ratio))
        if events:
            out[instrument] = sorted(events, key=lambda e: e[0])
        time.sleep(0.1)  # 禮貌性節流（FinMind 有頻率限制）
    return out, failed


def _dividend_factor_column(
    pdf: pd.DataFrame, events_map: dict[str, list[tuple[Any, float, float]]]
) -> pd.Series:
    """由除權息事件計算逐列復權因子（向後調整：最新日期 factor=1）。

    除權息參考價公式：ref = (prev_close - cash) / (1 + stock_ratio)，
    單次調整因子 f = ref / prev_close；所有早於除息日的日期累積乘上 f，
    使 adj = close × factor 在除息日平滑（與 yfinance 的回調語意一致）。
    """
    factor = pd.Series(1.0, index=pdf.index, name="$factor")
    for inst, events in events_map.items():
        mask = pdf["instrument"] == inst
        sub = pdf.loc[mask].sort_values("datetime")
        dates = sub["datetime"].dt.date.to_numpy()
        closes = sub["close"].to_numpy(dtype=float)
        fac = np.ones(len(sub))
        for ex_date, cash, ratio in events:
            idx = int(np.searchsorted(dates, ex_date))
            # 前一個有效收盤（停牌 0 收盤跳過）
            j = idx - 1
            while j >= 0 and not (closes[j] > 0):
                j -= 1
            if j < 0:
                continue
            prev_close = closes[j]
            if prev_close <= cash / 10:  # 極端防禦：參考價不應為負或近零
                continue
            f = (1.0 - cash / prev_close) / (1.0 + ratio)
            f = min(max(f, 0.05), 1.0)  # 除權息只會讓參考價低於前收盤
            fac[:idx] *= f
        factor.loc[sub.index] = fac
    return factor


def official_factor_column(symbols: pd.Series, dates: pd.Series, events: pl.DataFrame) -> pd.Series:
    """逐列的官方向後復權因子（最早價＝真實價）；沒有事件的代碼為 1.0。

    ``symbols``／``dates`` 同一組 index；``events`` 是正本 ``adj_event``。公式在
    :mod:`kstock.serving.adjust`，這裡只做逐代碼套用。
    """
    factor = pd.Series(1.0, index=symbols.index, name="$factor")
    by_symbol = {key[0]: frame for key, frame in events.partition_by("symbol", as_dict=True).items()}
    for symbol, rows in symbols.groupby(symbols, sort=False):
        if (own := by_symbol.get(symbol)) is not None:
            factor.loc[rows.index] = backward_factors(dates.loc[rows.index].tolist(), own).to_numpy()
    return factor


def _require_event_coverage(events: pl.DataFrame, start: date, end: date) -> None:
    """事件表要蓋住日K期間；缺的部分會靜默變成 factor=1.0，所以直接報錯。"""
    hint = (
        f"請停 daemon 後回補：`uv run python -m kstock.backfill --official --tables adj_event --start {start}`；"
        "要改用舊來源須明確指定 --adjust-source finmind|yfinance"
    )
    if events.is_empty():
        raise AdjustCoverageError(f"正本 adj_event 是空的，無法以官方事件復權。{hint}")
    first, last = events["ex_date"].min(), events["ex_date"].max()
    slack = timedelta(days=_COVERAGE_SLACK_DAYS)
    if first > start + slack:
        problem = f"起點不足：事件最早 {first}，日K自 {start} 起"
    elif last < end - slack:
        problem = f"迄點不足：事件最晚 {last}，日K到 {end}"
    else:
        have = set(events["ex_date"].dt.year().to_list())
        gap = [str(year) for year in range(start.year + 1, end.year) if year not in have]
        if not gap:
            return
        problem = f"中間缺 {'、'.join(gap)} 年（全市場不會整年沒有事件）"
    raise AdjustCoverageError(f"正本 adj_event 涵蓋{problem}。{hint}")


def _official_adjustment(pdf: pd.DataFrame) -> tuple[pd.Series, str]:
    start, end = pdf["datetime"].min().date(), pdf["datetime"].max().date()
    events = ParquetStore(settings_=kstock_settings).read_normalized("adj_event")
    _require_event_coverage(events, start, end)
    note = (
        f"official（正本 adj_event，事件 {events['ex_date'].min()} ～ {events['ex_date'].max()}；"
        "向後復權：現金股利、股票股利、現金增資、減資、分割、面額變更）"
    )
    if gaps := coverage_gaps(start, end):
        note += "；官方查不到的期間視為無事件：" + "；".join(gaps)
    return official_factor_column(pdf["symbol"], pdf["datetime"].dt.date, events), note


def _require_few_failures(source: str, failed: list[str], total: int) -> str:
    """失敗超過 1% 就中止；否則回傳要附在復權來源後的失敗清單。"""
    if not failed:
        return ""
    listed = "、".join(failed[:20]) + ("…" if len(failed) > 20 else "")
    if len(failed) > total * _MAX_FAILED_RATIO:
        raise RuntimeError(
            f"{source} 復權資料抓取失敗 {len(failed)}/{total} 檔（超過 {_MAX_FAILED_RATIO:.0%}），"
            f"不寫出資料集（失敗標的的 $factor 會是 1.0）：{listed}"
        )
    return f"；抓取失敗（$factor=1.0）{len(failed)} 檔：{listed}"


def _finmind_adjustment(pdf: pd.DataFrame) -> tuple[pd.Series, str, list[str]]:
    sym_list = list(pdf[["market", "symbol"]].drop_duplicates().itertuples(index=False, name=None))
    events, failed = _fetch_dividend_events(sym_list, pdf["datetime"].min().strftime("%Y-%m-%d"))
    tail = _require_few_failures("finmind", failed, len(sym_list))
    note = "finmind（TaiwanStockDividend 除權息；不含減資、面額變更、分割、現金增資）" + tail
    return _dividend_factor_column(pdf, events), note, failed


def _yfinance_adjustment(pdf: pd.DataFrame) -> tuple[pd.Series, str, list[str]]:
    sym_list = list(pdf[["market", "symbol"]].drop_duplicates().itertuples(index=False, name=None))
    start = pdf["datetime"].min().strftime("%Y-%m-%d")
    end = (pdf["datetime"].max() + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    adj_map, failed = _fetch_adjust_factors(sym_list, start, end)
    tail = _require_few_failures("yfinance", failed, len(sym_list))
    factor = pd.Series(1.0, index=pdf.index, name="$factor")
    for mkt, sym in sym_list:
        inst = f"{mkt}{sym}"
        fs = adj_map.get(inst)
        if fs is not None:
            mask = pdf["instrument"] == inst
            dates = pdf.loc[mask, "datetime"].dt.date
            # yfinance 缺日（兩地假期不同步等）用前後已知因子帶入；
            # 直接 fillna(1.0) 會在復權序列製造單日跳洞（factor≈0.34 的標的突然回 1.0）
            mapped = dates.map(fs).ffill().bfill()
            factor.loc[mask] = mapped.fillna(1.0).values
    return factor, "yfinance（Adj Close / Close）" + tail, failed


def _build_daily_pv(
    df: pl.DataFrame, adjust: bool, adjust_source: str
) -> tuple[pd.DataFrame, str, list[str]]:
    """(daily_pv 長表, 復權來源說明, 抓取失敗標的)。"""
    pdf = df.to_pandas()
    instrument = pdf["market"].str.cat(pdf["symbol"], sep="")
    pdf = pdf.assign(
        **{
            "$open": pdf["open"],
            "$close": pdf["close"],
            "$high": pdf["high"],
            "$low": pdf["low"],
            "$volume": pdf["volume_shares"].astype("float64"),
            "datetime": pd.to_datetime(pdf["date"]),
            "instrument": instrument,
        }
    )
    failed: list[str] = []
    if not adjust:
        factor, note = pd.Series(1.0, index=pdf.index), "未復權（--no-adjust，$factor=1.0）"
    elif adjust_source == "official":
        factor, note = _official_adjustment(pdf)
    elif adjust_source == "finmind":
        factor, note, failed = _finmind_adjustment(pdf)
    elif adjust_source == "yfinance":
        factor, note, failed = _yfinance_adjustment(pdf)
    else:
        raise ValueError(f"未知的復權來源：{adjust_source}")
    pdf["$factor"] = factor
    out = pdf.set_index(["datetime", "instrument"])[PRICE_COLUMNS].sort_index()
    return out, note, failed


def to_daily_pv(
    df: pl.DataFrame,
    max_symbols: int | None = None,
    adjust: bool = True,
    adjust_source: str = "official",
) -> pd.DataFrame:
    """台股日K Polars DataFrame → fin_factor 期望的 pandas 格式（含復權因子）。"""
    if max_symbols is not None:
        keep = df["symbol"].unique().sort()[:max_symbols]
        df = df.filter(pl.col("symbol").is_in(keep))
    return _build_daily_pv(df, adjust, adjust_source)[0]


def readme_text(note: str) -> str:
    """資料夾的 README.md（RD-Agent 會把它放進提示詞）；``note`` 是實際使用的復權來源。"""
    return f"{_README_TW}{_NOTE_PREFIX}{note}\n"


def read_adjust_note(h5_path: Path) -> str | None:
    """讀 h5 同資料夾 README.md 記載的復權來源；舊版匯出沒有這一行 → None。"""
    readme = Path(h5_path).parent / "README.md"
    if not readme.exists():
        return None
    for line in readme.read_text(encoding="utf-8").splitlines():
        if line.startswith(_NOTE_PREFIX):
            return line.removeprefix(_NOTE_PREFIX)
    return None


def slice_top_symbols(
    src: Path | None = None,
    n: int = 100,
    output_dir: Path | None = None,
) -> ExportReport:
    """從既有正式版 daily_pv.h5 切出前 N 檔子集（固定 code 序；**舊口徑**，供重現舊報告）。

    切片規則：``sorted(instruments)[:n]``（代碼序，OTC < TSE），與
    :class:`qlab.universe.UniverseSpec` 的 ``code_first_n`` 口徑一致，也是回測
    ``--top-symbols`` 的同一宇宙語意。直接切片不重抓、不做任何計算
    → 與正式版逐列零誤差（含 $factor）。

    註：turnover（成交金額排名）口徑已於 2026-08-31 對照實驗證實失效
    （volume_change_5d 訊號在流動性前 100 失效，結論保留在 AGENTS.md），
    已移除該分支，不做功能回退。
    """
    src = src or kstock_settings.data_dir / "qlab" / "factor_source_data_tw" / "daily_pv.h5"
    if not src.exists():
        raise FileNotFoundError(f"來源 h5 不存在：{src}（先跑 `uv run python -m qlab export-h5`）")
    df = pd.read_hdf(src, key="data")
    instruments = df.index.get_level_values("instrument").unique()
    warning = legacy_universe_warning(instruments)
    if warning:
        print(f"⚠️ {warning}", file=sys.stderr)
    syms = sorted(instruments)[:n]
    out = df[df.index.get_level_values("instrument").isin(syms)].sort_index()
    target = output_dir or kstock_settings.data_dir / "qlab" / f"factor_source_data_tw{n}"
    target.mkdir(parents=True, exist_ok=True)
    out.to_hdf(target / "daily_pv.h5", key="data")
    source_note = read_adjust_note(src) or UNRECORDED_NOTE
    universe = (
        f"- 宇宙：依 instrument 代碼排序的前 {len(syms)} 檔（**舊口徑**，供重現舊報告；"
        f"與 `qlab backtest --top-symbols {n}` 相同口徑）。\n"
    )
    if warning:
        universe += f"- ⚠️ {warning}\n"
    (target / "README.md").write_text(readme_text(source_note) + universe, encoding="utf-8")
    dts = out.index.get_level_values("datetime")
    return ExportReport(
        path=target / "daily_pv.h5",
        n_rows=len(out),
        n_symbols=out.index.get_level_values("instrument").nunique(),
        start=str(dts.min().date()),
        end=str(dts.max().date()),
        note=source_note,
    )


def export_daily_pv(
    output_dir: Path | None = None,
    debug_dir: Path | None = None,
    debug_symbols: int = 20,
    adjust: bool = True,
    adjust_source: str = "official",
) -> tuple[ExportReport, ExportReport]:
    """產出台股版 daily_pv.h5（正式版 + debug 子集）與資料說明 README.md。

    ``adjust_source``：official（預設，正本 ``adj_event``）、finmind 或 yfinance（舊來源）。
    因子只算一次，debug 版是正式版的子集；復權資料不足時在寫任何檔案前就報錯。
    """
    df = _load_daily()
    base = output_dir or kstock_settings.data_dir / "qlab" / "factor_source_data_tw"
    dbg = debug_dir or kstock_settings.data_dir / "qlab" / "factor_source_data_tw_debug"

    pv, note, failed = _build_daily_pv(df, adjust, adjust_source)
    keep = df["symbol"].unique().sort()[:debug_symbols].to_list()
    debug_pv = pv[pv.index.get_level_values("instrument").str.replace(MARKET_PREFIX, "", regex=True).isin(keep)]

    reports: list[ExportReport] = []
    for target, frame in ((base, pv), (dbg, debug_pv)):
        target.mkdir(parents=True, exist_ok=True)
        frame.to_hdf(target / "daily_pv.h5", key="data")
        (target / "README.md").write_text(readme_text(note), encoding="utf-8")
        dts = frame.index.get_level_values("datetime")
        n_adj = int((frame["$factor"] != 1.0).groupby(frame.index.get_level_values("instrument")).any().sum())
        reports.append(
            ExportReport(
                path=target / "daily_pv.h5",
                n_rows=len(frame),
                n_symbols=frame.index.get_level_values("instrument").nunique(),
                start=str(dts.min().date()),
                end=str(dts.max().date()),
                n_adjusted=n_adj,
                note=note,
                failed=tuple(failed),
            )
        )
    return reports[0], reports[1]


_README_TW = """# 台股日K資料（daily_pv.h5）

由 kstock `data/normalized/daily`（證交所／櫃買中心與 FinMind）轉換而來，取代 RD-Agent 預設的 qlib 中國 A 股資料。

- index：`(datetime, instrument)`；instrument 為 `{market}{symbol}`（TSE=上市、OTC=上櫃），例如 `TSE2330`。
- `$open/$close/$high/$low`：新台幣元，**未復權原始價**。
- `$factor`：累積復權因子，復權價 = 原始價 × $factor。跨除權息日計算報酬時請用 `$close × $factor`。
- `$volume`：成交股數。
"""
