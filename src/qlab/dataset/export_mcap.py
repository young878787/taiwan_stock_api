"""`export-mcap100`：從正式版 daily_pv.h5 切出「期間內曾入選市值前 N」的聯集。

聯集只限定**資料範圍**：裡面有後來才入榜的股票，評估時必須再套逐日名單
（``backtest --mcap-top-n``、``factor-report --data``），否則有前視偏差。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import polars as pl

from kstock.config.settings import settings as kstock_settings

from qlab.dataset.export_h5 import UNRECORDED_NOTE, ExportReport, read_adjust_note, readme_text
from qlab.universe import MARKET_PREFIX, effective_members, load_membership


def slice_market_cap(
    src: Path | None = None,
    top_n: int = 100,
    output_dir: Path | None = None,
    members: pl.DataFrame | None = None,
) -> ExportReport:
    """切出聯集子集，寫 ``daily_pv.h5``、``membership.csv``、``README.md``（不重抓、不重算因子）。

    ``members`` 未給時由 ``kstock.universe.market_cap`` 讀取。
    """
    src = src or kstock_settings.data_dir / "qlab" / "factor_source_data_tw" / "daily_pv.h5"
    if not src.exists():
        raise FileNotFoundError(f"來源 h5 不存在：{src}（先跑 `uv run python -m qlab export-h5`）")
    df = pd.read_hdf(src, key="data")
    dates = df.index.get_level_values("datetime").unique().sort_values()
    if members is None:
        members = load_membership(dates[0].date(), dates[-1].date(), top_n)
    used = effective_members(members, dates.values)
    if used.is_empty():
        raise ValueError(f"{dates[0].date()} ～ {dates[-1].date()} 沒有任何可用的市值快照（需早於交易日）")

    wanted = set(used["symbol"])
    symbols = df.index.get_level_values("instrument").str.replace(MARKET_PREFIX, "", regex=True)
    out = df[symbols.isin(wanted)].sort_index()
    if out.empty:
        raise ValueError(f"名單中的代碼在來源 h5 都找不到：{src}")
    missing = tuple(sorted(wanted - set(symbols)))
    n_symbols = out.index.get_level_values("instrument").nunique()
    note = read_adjust_note(src) or UNRECORDED_NOTE

    target = output_dir or kstock_settings.data_dir / "qlab" / f"factor_source_data_mcap{top_n}"
    target.mkdir(parents=True, exist_ok=True)
    out.to_hdf(target / "daily_pv.h5", key="data")
    used.sort("snapshot_date", "rank").write_csv(target / "membership.csv")
    universe = (
        f"- 宇宙：期間內曾入選市值前 {top_n} 名的標的聯集（{n_symbols} 檔）。\n"
        "- ⚠️ 聯集只是資料範圍，不是任何一天的宇宙：評估時仍要套逐日名單（`membership.csv`："
        "日期 t 只能用 snapshot_date 嚴格早於 t 的最近一期），否則有前視偏差。\n"
    )
    if missing:
        universe += f"- ⚠️ 名單中 {len(missing)} 檔在來源資料找不到（倖存者偏差風險）：{'、'.join(missing)}\n"
    (target / "README.md").write_text(readme_text(note) + universe, encoding="utf-8")

    out_dates = out.index.get_level_values("datetime")
    n_adjusted = int((out["$factor"] != 1.0).groupby(out.index.get_level_values("instrument")).any().sum())
    return ExportReport(
        path=target / "daily_pv.h5",
        n_rows=len(out),
        n_symbols=n_symbols,
        start=str(out_dates.min().date()),
        end=str(out_dates.max().date()),
        n_adjusted=n_adjusted,
        note=note,
        missing=missing,
    )
