"""因子值與價格資料載入、宇宙解析與 PIT 資格過濾（回測前置資料層）。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from kstock.config.settings import settings as kstock_settings

from qlab.dataset.export_h5 import read_adjust_note
from qlab.factor_report import (
    _find_price_data,
    _normalize_factor_frame,
    collect_results,
)
from qlab.universe import UniverseSpec, legacy_universe_warning

# 逐日資格矩陣過濾（不做靜態切片）的宇宙
_DAILY_MASK_KINDS = ("pit_liquidity", "market_cap")


DEFAULT_FACTORS = ("ma_deviation_20d", "volume_change_5d")


DEFAULT_DATA_H5 = kstock_settings.data_dir / "qlab" / "factor_source_data_tw" / "daily_pv.h5"


def _resolve_universe_spec(top_symbols: int | None, universe_spec: UniverseSpec | None) -> UniverseSpec:
    """解析回測宇宙 spec。

    優先序：顯式 ``universe_spec`` > CLI ``top_symbols``（向後相容別名，
    ``int → code_first_n``）> 預設 ``all``。語意定義見 :mod:`qlab.universe`。
    """
    if universe_spec is not None:
        return universe_spec
    if top_symbols is not None:
        return UniverseSpec.code_first_n(top_symbols)
    return UniverseSpec.all()


def _apply_pit_mask(
    factor_wides: dict[str, pd.DataFrame],
    price_df: pd.DataFrame,
    spec: UniverseSpec,
    rebalance_days: int,
) -> tuple[dict[str, pd.DataFrame], str | None]:
    """逐時點宇宙（pit_liquidity／market_cap）：以資格矩陣過濾因子橫截面。

    因子值在合格標的之外設為 NaN → build_signals 的橫截面排名自動排除；
    停牌/序列結束（下市）自動退場。其餘 spec 原樣回傳。
    回傳 (masked factor wides, 報告用「宇宙檔數」描述字串或 None)。
    """
    if spec.kind not in _DAILY_MASK_KINDS:
        return factor_wides, None
    from qlab import universe

    coverage = ""
    if spec.kind == "market_cap":
        dates = price_df.index.get_level_values("datetime")
        members = universe.load_membership(dates.min().date(), dates.max().date(), spec.n or 0)
        coverage = "；" + universe.market_cap_coverage(price_df, members)
        mask_full, _size = universe.market_cap_eligibility_mask(price_df, members)
    else:
        mask_full, _size = universe.pit_eligibility_mask(
            price_df,
            top_n=spec.n or 0,
            lookback_days=spec.lookback_days,
            min_listed_days=spec.min_listed_days,
        )
    masked: dict[str, pd.DataFrame] = {}
    for name, fw in factor_wides.items():
        m = mask_full.reindex(index=fw.index, columns=fw.columns).fillna(False)
        masked[name] = fw.where(m)
    sizes = mask_full.reindex(index=fw.index).sum(axis=1)
    sizes = sizes.iloc[::rebalance_days]  # 每個再平衡日的合格檔數
    uni_desc = (
        f"再平衡日合格檔數 min {int(sizes.min())} / 中位 {int(sizes.median())} / max {int(sizes.max())}{coverage}"
    )
    return masked, uni_desc


_STATIC_NOTE = (
    "靜態宇宙：以資料集現存標的為準——若資料集未涵蓋期間內下市股，"
    "長期回測績效會系統性高估（倖存者偏差）；本資料集已含下市股者，此標註僅為提醒"
)


def _survivorship_note(spec: UniverseSpec, warnings: tuple[str, ...] = ()) -> str:
    """報告固定的幸存者偏差標註（C4）；``warnings`` 是資料集本身帶來的偏差。"""
    return "；".join([_spec_bias_note(spec), *(f"⚠️ {w}" for w in warnings)])


def _spec_bias_note(spec: UniverseSpec) -> str:
    if spec.kind == "market_cap":
        return (
            "PIT 定義（市值前 N，每月快照）：日期 t 只用嚴格早於 t 的最近快照，名單含下市股"
            "（能否成交取決於價格資料是否涵蓋，缺漏見「宇宙檔數」）；停牌/下市當日退場，"
            "下市前最後價格出場的口徑偏樂觀"
        )
    if spec.kind == "code_first_n":
        return f"舊口徑（代碼序前 {spec.n} 檔，僅供重現舊報告）：{_STATIC_NOTE}"
    if spec.kind == "pit_liquidity":
        return (
            "PIT 定義（滾動流動性前 N、上市滿 N 日、下市退場）：資格逐日以當時資料判定，"
            "含下市股、無未來資訊；下市前最後價格出場的口徑偏樂觀（長期停牌拍賣價更低）"
        )
    return _STATIC_NOTE


def _dataset_warnings(data_path: Path, price_df: pd.DataFrame, spec: UniverseSpec) -> tuple[str, ...]:
    """資料集與宇宙的組合會讓結果失真時的警告（同時印到 stderr、寫進報告標註）。"""
    warnings = []
    instruments = price_df.index.get_level_values("instrument").unique()
    if spec.kind == "code_first_n" and (legacy := legacy_universe_warning(instruments)):
        warnings.append(legacy)
    if spec.kind != "market_cap" and (data_path.parent / "membership.csv").exists():
        warnings.append(
            "資料集是市值名單的期間聯集（含後來才入榜者），未套逐日名單即有前視偏差；請加 --mcap-top-n"
        )
    for warning in warnings:
        print(f"⚠️ {warning}", file=sys.stderr)
    return tuple(warnings)


def _factor_python_bin() -> str:
    """執行 LLM 因子程式碼的 python（可用 env FACTOR_PYTHON_BIN 覆寫）。"""
    return os.environ.get("FACTOR_PYTHON_BIN") or sys.executable


def load_factor_wides(
    factor_names: tuple[str, ...] | None = None,
    workspace: Path | None = None,
) -> dict[str, pd.DataFrame]:
    """從 RD-Agent 工作區載入指定因子的 wide 因子值（依名稱匹配）。"""
    wanted = set(factor_names or DEFAULT_FACTORS)
    out: dict[str, pd.DataFrame] = {}
    for r in collect_results(workspace):
        if r.factor_name in wanted and r.wide is not None:
            out[r.factor_name] = r.wide
    missing = wanted - set(out)
    if missing:
        raise KeyError(f"工作區找不到因子：{', '.join(sorted(missing))}（可先跑 factor-report 查看名稱）")
    return out


def rerun_factors_on_data(
    factor_names: tuple[str, ...] | None,
    data_path: Path,
    workdir: Path,
    python_bin: str | None = None,
    workspace: Path | None = None,
) -> dict[str, pd.DataFrame]:
    """在指定資料集上重跑 LLM 因子程式碼，回傳 {因子名: wide 因子值}。

    每個因子建一個子工作區（factor.py + 指向 ``data_path`` 的 daily_pv.h5 symlink），
    以 ``python factor.py`` 執行（RD-Agent 的 factor.py 約定：讀 daily_pv.h5、寫 result.h5）。
    """
    names = set(factor_names or DEFAULT_FACTORS)
    workspace = workspace or (
        kstock_settings.data_dir / "qlab" / "rdagent_workspace" / "git_ignore_folder" / "RD-Agent_workspace"
    )
    matched: dict[str, Path] = {}
    for r in collect_results(workspace):
        if r.factor_name in names and r.wide is not None:
            matched[r.factor_name] = workspace / r.directory
    missing = names - set(matched)
    if missing:
        raise KeyError(f"工作區找不到因子：{', '.join(sorted(missing))}")

    workdir.mkdir(parents=True, exist_ok=True)
    data_path = Path(data_path)
    if not data_path.exists():
        raise FileNotFoundError(f"資料集不存在：{data_path}")
    py = python_bin or _factor_python_bin()
    out: dict[str, pd.DataFrame] = {}
    for name, factor_dir in sorted(matched.items()):
        dstdir = workdir / name
        dstdir.mkdir(parents=True, exist_ok=True)
        shutil.copy(factor_dir / "factor.py", dstdir / "factor.py")
        link = dstdir / "daily_pv.h5"
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to(data_path.resolve())
        proc = subprocess.run(
            [py, "factor.py"], cwd=dstdir, capture_output=True, text=True, timeout=600
        )
        if proc.returncode != 0:
            raise RuntimeError(f"因子 {name} 重跑失敗：\n{proc.stderr[-2000:]}")
        df = pd.read_hdf(dstdir / "result.h5")
        if isinstance(df, pd.Series):
            df = df.to_frame(name=df.name or name)
        df = _normalize_factor_frame(df)
        if df is None:
            raise RuntimeError(f"因子 {name} 重跑後的 result.h5 index 無法辨識（需 (datetime, instrument)）")
        col = df.columns[0]
        out[name] = df[col].unstack("instrument")
    return out


def _price_wides(price_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """daily_pv 長表 → (復權收盤 wide, 原始收盤 wide)。

    回測與 IC 一律以**復權價**（$close × $factor，向後調整、含股息）計算報酬——
    除息日原始價自然回落不會被誤判為虧損；交易明細的成交價則用原始價（實際金額）。
    兩個 wide 套用**同一個**缺價遮罩（$close ≤ 0 停牌誤植、非有限值），
    保證逐標的壓縮序列完全一致，明細與回測引擎可逐筆對帳。
    """
    raw = price_df["$close"].unstack("instrument")
    if "$factor" in price_df.columns:
        adj = raw * price_df["$factor"].unstack("instrument")
    else:
        adj = raw
    invalid = (raw <= 0.0) | ~np.isfinite(adj) | (adj <= 0.0)
    return adj.mask(invalid), raw.mask(invalid)


def _prepare_universe(
    factor_names: tuple[str, ...] | None,
    data: Path | None,
    top_symbols: int | None,
    workdir: Path | None,
    workspace: Path | None = None,
    universe_spec: UniverseSpec | None = None,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, pd.DataFrame, pd.DataFrame, str]:
    """載入（或重跑）因子值與價格，回傳 (因子 wides, 價格長表, 復權 close wide, 原始 close wide, 資料描述)。

    宇宙由 :class:`qlab.universe.UniverseSpec` 定義：顯式 ``universe_spec`` 優先，
    否則 ``top_symbols``（int）以 ``code_first_n`` 向後相容別名解析，兩者皆無則
    ``all``（資料集全部標的）。

    價格長表的 ``attrs`` 帶 ``adjust_note``（資料集 README 記載的復權來源，舊版匯出為 None）
    與 ``bias_warnings``（寫進報告的偏差標註）。
    """
    spec = _resolve_universe_spec(top_symbols, universe_spec)
    if data is not None or top_symbols is not None or universe_spec is not None:
        data_path = Path(data) if data is not None else DEFAULT_DATA_H5
        price_df = pd.read_hdf(data_path, key="data")
        warnings = _dataset_warnings(data_path, price_df, spec)
        if spec.kind in _DAILY_MASK_KINDS:
            # PIT：不靜態切片（逐日資格矩陣於回測層過濾），因子在全資料集上計算
            desc = f"{data_path}｜宇宙：{spec.describe()}"
        else:
            syms = spec.slice_instruments(
                sorted(price_df.index.get_level_values("instrument").unique())
            )
            if spec.kind == "all":
                desc = str(data_path)
            else:
                price_df = price_df[price_df.index.get_level_values("instrument").isin(syms)]
                desc = f"{data_path}｜宇宙：{spec.describe()}"
        wd = workdir or (kstock_settings.data_dir / "qlab" / "backtest_workdir")
        sub_h5 = wd / "daily_pv.h5"
        sub_h5.parent.mkdir(parents=True, exist_ok=True)
        price_df.to_hdf(sub_h5, key="data")
        factor_wides = rerun_factors_on_data(factor_names, sub_h5, wd, workspace=workspace)
    else:
        factor_wides = load_factor_wides(factor_names, workspace=workspace)
        found = _find_price_data()
        if found is None:
            raise FileNotFoundError("找不到 daily_pv.h5（factor_source_data_tw_debug / tw / 內建 A 股皆無）")
        price_df, data_path = found
        warnings = ()
        desc = "factor_report 候選（debug 20 檔優先）"
    price_df.attrs["adjust_note"] = read_adjust_note(data_path)
    price_df.attrs["bias_warnings"] = warnings
    close_wide, raw_close_wide = _price_wides(price_df)
    return factor_wides, price_df, close_wide, raw_close_wide, desc
