"""fin_factor 因子 → 台股橫截面投組回測（result.h5 → 訊號 → kstock 回測引擎）。

流程：

1. 從 RD-Agent 工作區收集 ``result.h5``（沿用 ``qlab.factor_report`` 的載入邏輯）。
2. 每隔 ``rebalance_days`` 個交易日，依因子值橫截面排名選出前/後 ``top_n`` 檔
   （IC < 0 的反轉因子用「買因子最小者」），建立每日持倉訊號。
3. 逐標的呼叫 :func:`kstock.backtest.engine.run_backtest`（訊號 t 日產生、t+1 日
   開始計損益，引擎本身已處理無前視偏差），再以 1/N slot 等權聚合為投組日報酬。
4. 台股成本（純現金）：買入手續費 0.1425% + 賣出手續費 0.1425% + 證交稅 0.3%（借貸成本不計）；
   引擎單邊 fee_rate 取 ``commission + tax/2``，來回恰好 = 2×commission + tax。
5. 產出 Markdown 報告到 ``<data>/qlab/backtest_report.md``。

**評估準則：一律以含成本（淨）績效判斷策略可否交易**；免成本（所有成本設 0）
結果僅用於驗證訊號本身有無 alpha。

用法::

    uv run python -m qlab backtest                                   # 預設兩因子、20 日再平衡、含成本
    uv run python -m qlab backtest --factors momentum_5d --top-n 3
    uv run python -m qlab backtest --factors ma_deviation_20d,volume_change_5d --direction bottom
    uv run python -m qlab backtest --gross                           # 免成本（僅訊號驗證）

注意：目前因子跑在 20 檔 debug 子集上，回測結果僅供管線驗證；
正式評估需以全市場資料重跑因子。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from kstock.config.settings import settings as kstock_settings

from qlab.factor_report import (
    daily_rank_ic,
    forward_returns,
)
from qlab.universe import UniverseSpec
from qlab.backtest.ledger import _ledger_summary_section, export_trade_ledgers
from qlab.backtest.loading import _apply_pit_mask, _prepare_universe, _resolve_universe_spec, _survivorship_note
from qlab.backtest.portfolio import PortfolioResult, _metrics, _resolve_benchmark, _resolve_directions, auto_direction, evaluate_portfolios, ic_stability
from qlab.backtest.report import build_report
from qlab.backtest.timing import execution_timing_variants


BACKTEST_REPORT_FILENAME = "backtest_report.md"


def run_backtest_report(
    factor_names: tuple[str, ...] | None = None,
    top_n: int = 5,
    rebalance_days: int = 20,
    direction: str = "auto",
    buffer_n: int | None = None,
    commission: float = 0.001425,
    tax: float = 0.003,
    slippage_rate: float = 0.0,
    fwd_days: int = 5,
    output: Path | None = None,
    workspace: Path | None = None,
    data: Path | None = None,
    top_symbols: int | None = None,
    workdir: Path | None = None,
    trades: bool = False,
    universe_spec: UniverseSpec | None = None,
) -> Path:
    """執行回測並寫出報告，回傳報告路徑。

    ``data``／``top_symbols``：指定價格資料集（或在資料集內取前 N 檔子集）時，
    因子值會在**同一宇宙**上重跑（result.h5 的既有因子值僅涵蓋 debug 20 檔）。
    ``universe_spec``：宣告式宇宙定義（:class:`qlab.universe.UniverseSpec`），
    優先於 ``top_symbols``；報告 params 會記錄 ``宇宙`` 鍵以利重現。
    ``trades``：額外輸出實際進出倉明細 CSV（``trades_<因子>.csv``，與報告同目錄），
    並在報告尾端附摘要；方向沿用回測解析結果（auto 亦同），確保明細與淨值曲線一致。
    """
    spec = _resolve_universe_spec(top_symbols, universe_spec)
    output = output or (kstock_settings.data_dir / BACKTEST_REPORT_FILENAME)
    factor_wides, price_df, close_wide, raw_close_wide, data_desc = _prepare_universe(
        factor_names, data, top_symbols, workdir, workspace=workspace, universe_spec=universe_spec
    )
    factor_wides, uni_desc = _apply_pit_mask(factor_wides, price_df, spec, rebalance_days)
    results, combined, bench, direction_used = evaluate_portfolios(
        factor_wides,
        close_wide,
        price_df=price_df,
        top_n=top_n,
        rebalance_days=rebalance_days,
        direction=direction,
        buffer_n=buffer_n,
        commission=commission,
        tax=tax,
        slippage_rate=slippage_rate,
        fwd_days=fwd_days,
    )
    # 免成本對照（同訊號、零成本）：量化成本侵蝕；方向沿用淨值版以確保訊號一致
    gross_dirs = _resolve_directions(factor_wides, price_df, direction, fwd_days)
    gross_results, gross_combined, _gross_bench, _ = evaluate_portfolios(
        factor_wides,
        close_wide,
        top_n=top_n,
        rebalance_days=rebalance_days,
        direction=gross_dirs,
        buffer_n=buffer_n,
        commission=0.0,
        tax=0.0,
        slippage_rate=0.0,
        fwd_days=fwd_days,
    )
    stab = ic_stability(factor_wides, price_df, fwd_days=fwd_days)
    bench_daily, bench_label, bench_name = _resolve_benchmark(close_wide)
    bench = _metrics(bench_daily)  # 基準以臺灣大盤為主（fallback 等權）
    params = {
        "因子": "、".join(r.factor_name for r in results),
        "top_n": str(top_n),
        "再平衡間隔": f"{rebalance_days} 個交易日",
        "方向": direction,
        "緩衝帶": f"{buffer_n} 名（跌出才換）" if buffer_n else "無",
        "資料來源": data_desc,
        "宇宙": spec.describe(),
        "偏差標註": _survivorship_note(spec, price_df.attrs["bias_warnings"]),
        "基準": bench_label,
        "價格口徑": "復權收盤（$close × $factor，含股息）；交易明細成交價為原始價",
        "手續費（單邊）": f"{commission:.4%}",
        "證交稅（賣出）": f"{tax:.4%}",
        "滑價（單邊）": f"{slippage_rate:.4%}",
        "IC 前瞻天數": str(fwd_days),
        "標的數": str(close_wide.shape[1]),
        "期間": f"{close_wide.index.min()} ~ {close_wide.index.max()}",
    }
    if uni_desc:
        params["宇宙檔數（每期）"] = uni_desc
    if note := price_df.attrs["adjust_note"]:
        params["復權來源"] = note
    report = build_report(
        results,
        combined,
        bench,
        direction_used,
        params,
        bench_daily=bench_daily,
        bench_name=bench_name,
        bench_label=bench_label,
        gross_results=gross_results,
        gross_combined=gross_combined,
        ic_stability_map=stab,
    )
    if trades:
        dirs_clean = _resolve_directions(factor_wides, price_df, direction, fwd_days)
        ledgers, tpaths = export_trade_ledgers(
            factor_wides,
            raw_close_wide,
            dirs_clean,
            top_n=top_n,
            rebalance_days=rebalance_days,
            buffer_n=buffer_n,
            commission=commission,
            tax=tax,
            slippage_rate=slippage_rate,
            output_dir=output.parent,
            adj_close_wide=close_wide,
        )
        report += "\n".join(_ledger_summary_section(ledgers, tpaths)) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8")
    return output


def run_oos_report(
    factor_names: tuple[str, ...] | None = None,
    top_n: int = 5,
    rebalance_days: int = 20,
    buffer_n: int | None = None,
    commission: float = 0.001425,
    tax: float = 0.003,
    slippage_rate: float = 0.0,
    fwd_days: int = 5,
    is_ratio: float = 0.7,
    data: Path | None = None,
    top_symbols: int | None = None,
    workdir: Path | None = None,
    output: Path | None = None,
    trades: bool = False,
    universe_spec: UniverseSpec | None = None,
) -> Path:
    """樣本外驗證：方向只用 IS 期間 IC 決定，OOS 期間以固定方向回測。

    切分：交易日序列前 ``is_ratio`` 為 IS、其餘為 OOS。因子皆為 trailing 計算，
    全期一次算完再切片不會引入前視；唯一 in-sample 元素（方向選擇）被隔離在 IS。
    ``universe_spec``：宣告式宇宙定義（:class:`qlab.universe.UniverseSpec`），
    優先於 ``top_symbols``；報告頭會記錄 ``宇宙`` 以利重現。
    ``trades``：額外輸出 **OOS 期間**的交易明細 CSV（``oos_trades_<因子>.csv``）。
    回傳報告路徑。
    """
    spec = _resolve_universe_spec(top_symbols, universe_spec)
    factor_wides, price_df, close_wide, raw_close_wide, data_desc = _prepare_universe(
        factor_names, data, top_symbols, workdir, universe_spec=universe_spec
    )
    factor_wides, uni_desc = _apply_pit_mask(factor_wides, price_df, spec, rebalance_days)
    bench_daily, bench_label, bench_name = _resolve_benchmark(close_wide)
    dates = close_wide.index
    split = int(len(dates) * is_ratio)
    is_dates, oos_dates = dates[:split], dates[split:]
    if len(is_dates) < 60 or len(oos_dates) < 60:
        raise ValueError(f"樣本太短無法切分（IS={len(is_dates)}、OOS={len(oos_dates)} 日）")

    def _slice_df(df: pd.DataFrame, dts) -> pd.DataFrame:
        return df[df.index.get_level_values("datetime").isin(dts)]

    # 1) 方向只由 IS 決定
    directions: dict[str, str] = {}
    is_ic: dict[str, float] = {}
    for name, fw in factor_wides.items():
        used, ic_mean = auto_direction(fw.loc[is_dates], _slice_df(price_df, is_dates), fwd_days=fwd_days)
        directions[name] = used
        is_ic[name] = ic_mean

    # 2) IS / OOS 各回測一次（同方向）；免成本版另跑 OOS
    def _run(fws: dict[str, pd.DataFrame], cw: pd.DataFrame) -> tuple[list, PortfolioResult, dict[str, float]]:
        res, comb, _bench, _dirs = evaluate_portfolios(
            fws,
            cw,
            top_n=top_n,
            rebalance_days=rebalance_days,
            direction=directions,
            buffer_n=buffer_n,
            commission=commission,
            tax=tax,
            slippage_rate=slippage_rate,
        )
        return res, comb, _bench

    is_fws = {n: fw.loc[is_dates] for n, fw in factor_wides.items()}
    oos_fws = {n: fw.loc[oos_dates] for n, fw in factor_wides.items()}
    is_res, is_comb, is_bench = _run(is_fws, close_wide.loc[is_dates])
    oos_res, oos_comb, _oos_ew_bench = _run(oos_fws, close_wide.loc[oos_dates])
    oos_bench = _metrics(bench_daily.loc[oos_dates])  # 基準以臺灣大盤為主（fallback 等權）
    # 免成本 OOS（訊號有效性對照）
    if commission or tax or slippage_rate:
        gross_res, gross_comb, _, _ = evaluate_portfolios(
            oos_fws,
            close_wide.loc[oos_dates],
            top_n=top_n,
            rebalance_days=rebalance_days,
            direction=directions,
            buffer_n=buffer_n,
            commission=0.0,
            tax=0.0,
            slippage_rate=0.0,
        )
    else:
        gross_res, gross_comb = oos_res, oos_comb

    # 3) OOS IC（診斷訊號是否還活著）
    oos_ic: dict[str, tuple[float, float]] = {}
    fwd = forward_returns(_slice_df(price_df, oos_dates), days=fwd_days)
    for name, fw in oos_fws.items():
        s = daily_rank_ic(fw, fwd)
        if len(s) > 10 and s.std() > 0:
            oos_ic[name] = (float(s.mean()), float(s.mean() / (s.std() / np.sqrt(len(s)))))

    is_by = {r.factor_name: r for r in is_res}
    gross_by = {r.factor_name: r for r in gross_res}

    lines = [
        "# fin_factor 樣本外（OOS）驗證報告",
        "",
        f"- 產出時間：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 資料：{data_desc}",
        f"- 宇宙：{spec.describe()}",
        f"- 偏差標註：{_survivorship_note(spec, price_df.attrs['bias_warnings'])}",
    ] + ([f"- 宇宙檔數（每期）：{uni_desc}"] if uni_desc else []) + (
        [f"- 復權來源：{price_df.attrs['adjust_note']}"] if price_df.attrs["adjust_note"] else []
    ) + [
        f"- 切分：IS {is_dates.min().date()} ~ {is_dates.max().date()}（{len(is_dates)} 日，{is_ratio:.0%}）"
        f" / OOS {oos_dates.min().date()} ~ {oos_dates.max().date()}（{len(oos_dates)} 日）",
        "- 方向只由 IS 期間 IC 決定，OOS 期間固定方向執行；因子皆為 trailing 計算，無前視",
        f"- 成本：來回 {2 * commission + tax:.3%}（手續費 {commission:.4%}×2 + 證交稅 {tax:.1%}）"
        "；報酬以**復權價**計（$close × $factor，含股息）"
        + (f"；緩衝帶 {buffer_n} 名" if buffer_n else "")
        + ("；**評估以 OOS 淨績效為準**" if (commission or tax) else "；⚠️ 免成本模式"),
        f"- 基準：{bench_label}",
        "",
        "| 投組 | 方向 | OOS 淨年化 | OOS 夏普 | OOS 回撤 | OOS 免成本年化 | IS 淨年化 | OOS 基準年化 | OOS 超額(淨) | OOS IC(t) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in oos_res:
        name = r.factor_name
        g = gross_by.get(name)
        i = is_by.get(name)
        ic_t = f"{oos_ic[name][0]:.4f}（{oos_ic[name][1]:.2f}）" if name in oos_ic else "—"
        lines.append(
            f"| `{name}` | {directions[name]} | {r.annual_return:+.1%} | {r.sharpe:.2f} "
            f"| {r.max_drawdown:.1%} | {(g.annual_return if g else float('nan')):+.1%} "
            f"| {(i.annual_return if i else float('nan')):+.1%} | {oos_bench['annual_return']:+.1%} "
            f"| {r.annual_return - oos_bench['annual_return']:+.1%} | {ic_t} |"
        )
    gc, ic_, g = oos_comb, is_comb, gross_comb
    lines.append(
        f"| 組合 | mixed | {gc.annual_return:+.1%} | {gc.sharpe:.2f} | {gc.max_drawdown:.1%} "
        f"| {g.annual_return:+.1%} | {ic_.annual_return:+.1%} | {oos_bench['annual_return']:+.1%} "
        f"| {gc.annual_return - oos_bench['annual_return']:+.1%} | - |"
    )
    lines.append(
        f"| 基準：{bench_label} | - | - | {oos_bench['sharpe']:.2f} | {oos_bench['max_drawdown']:.1%} | - | - | - | - | - |"
    )
    lines += [
        "",
        "- IS 期間各因子 IC（方向依據）："
        + "、".join(f"`{n}`={v:.4f}" for n, v in is_ic.items()),
        "",
        "判讀：OOS 淨年化 > OOS 基準且 OOS IC 同號顯著 → 訊號有樣本外價值；",
        "若只有免成本為正而淨值轉負 → 成本侵蝕；若 OOS IC 變號 → 訊號不穩定，勿交易。",
    ]
    out_path = output or (kstock_settings.data_dir / "qlab" / "oos_backtest_report.md")
    if trades:
        ledgers, tpaths = export_trade_ledgers(
            oos_fws,
            raw_close_wide.loc[oos_dates],
            directions,
            top_n=top_n,
            rebalance_days=rebalance_days,
            buffer_n=buffer_n,
            commission=commission,
            tax=tax,
            slippage_rate=slippage_rate,
            output_dir=out_path.parent,
            prefix="oos_",
            adj_close_wide=close_wide.loc[oos_dates],
        )
        lines += _ledger_summary_section(ledgers, tpaths)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def run_execution_timing_report(
    factor_names: tuple[str, ...] | None = None,
    top_n: int = 5,
    rebalance_days: int = 20,
    direction: str = "auto",
    buffer_n: int | None = None,
    commission: float = 0.001425,
    tax: float = 0.003,
    slippage_rate: float = 0.0,
    fwd_days: int = 5,
    output: Path | None = None,
    workspace: Path | None = None,
    data: Path | None = None,
    top_symbols: int | None = None,
    workdir: Path | None = None,
    universe_spec: UniverseSpec | None = None,
) -> Path:
    """執行時點對照報告：同一訊號以 t 收盤／t+1 開盤／t+1 收盤三種成交價回測。

    診斷回測隱含的「t 日收盤價成交」（台股盤後定價口徑）退化到次日用什麼價成交時，
    edge 還剩多少——若 alpha 集中在 t→t+1 隔夜/開盤反應段，策略對「收盤後消息、價已先動」
    最脆弱，實務執行必須靠盤後定價或開盤卡位。``universe_spec``：宣告式宇宙定義
    （:class:`qlab.universe.UniverseSpec`），優先於 ``top_symbols``。回傳報告路徑。
    """
    spec = _resolve_universe_spec(top_symbols, universe_spec)
    factor_wides, price_df, close_wide, raw_close_wide, data_desc = _prepare_universe(
        factor_names, data, top_symbols, workdir, workspace=workspace, universe_spec=universe_spec
    )
    factor_wides, uni_desc = _apply_pit_mask(factor_wides, price_df, spec, rebalance_days)
    dirs_clean = _resolve_directions(factor_wides, price_df, direction, fwd_days)
    if any(v == "short" for v in dirs_clean.values()):
        raise ValueError(
            "exec-timing 不支援 direction=short（做空與執行時點對照為獨立診斷；請用 top/bottom/auto）"
        )
    raw_open_wide = price_df["$open"].unstack("instrument")
    if "$factor" in price_df.columns:
        adj_open_wide = raw_open_wide * price_df["$factor"].unstack("instrument")
    else:
        adj_open_wide = raw_open_wide

    rows: list[dict] = []
    for name, fw in factor_wides.items():
        for r in execution_timing_variants(
            fw,
            close_wide,
            raw_close_wide,
            adj_open_wide,
            raw_open_wide,
            direction=dirs_clean[name],
            top_n=top_n,
            rebalance_days=rebalance_days,
            buffer_n=buffer_n,
            commission=commission,
            tax=tax,
            slippage_rate=slippage_rate,
        ):
            r["因子"] = name
            rows.append(r)

    out_path = output or (kstock_settings.data_dir / "qlab" / "exec_timing_report.md")
    params = {
        "因子": "、".join(factor_wides),
        "top_n": str(top_n),
        "再平衡間隔": f"{rebalance_days} 個交易日",
        "方向（auto 為 in-sample）": "、".join(f"{k}={v}" for k, v in dirs_clean.items()),
        "緩衝帶": f"{buffer_n} 名（跌出才換）" if buffer_n else "無",
        "資料來源": data_desc,
        "宇宙": spec.describe(),
        "偏差標註": _survivorship_note(spec, price_df.attrs["bias_warnings"]),
        "手續費（單邊）": f"{commission:.4%}",
        "證交稅（賣出）": f"{tax:.1%}",
        "滑價（單邊）": f"{slippage_rate:.4%}",
        "標的數": str(close_wide.shape[1]),
        "期間": f"{close_wide.index.min()} ~ {close_wide.index.max()}",
    }
    if uni_desc:
        params["宇宙檔數（每期）"] = uni_desc
    if note := price_df.attrs["adjust_note"]:
        params["復權來源"] = note
    lines = [
        "# 執行時點對照報告",
        "",
        f"- 產出時間：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "- **目的**：回測隱含「t 日收盤價成交」（台股盤後定價口徑：14:30 以當日收盤價撮合，量能因子需收盤後才確定）。"
        "以**同一份訊號**比較三種成交時點，檢驗 alpha 是否集中在 t→t+1 的隔夜/開盤反應段——"
        "愈依賴隔夜段，對「收盤後消息、價已先動」愈脆弱",
        "- 成本：來回 "
        f"{2 * commission + tax:.3%}（手續費 {commission:.4%}×2 + 證交稅 {tax:.1%}）；"
        "報酬以**復權價**計（含股息）；三者的訊號、再平衡、緩衝帶、成本完全相同",
        "- ⚠️ 方向若為 auto 屬 in-sample 判斷；本報告為**執行風險診斷**，非正式績效評估",
        "",
        "## 參數",
        "",
    ]
    lines += [f"- {k}：{v}" for k, v in params.items()]
    lines += [
        "",
        "## 對照總表（含成本淨值）",
        "",
        "| 因子 | 執行時點 | 進場價 | 出場價 | 淨年化 | 夏普 | 最大回撤 | 進出場次數 | 單筆淨報酬平均 | 勝率 | 平均持有日 |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| `{r['因子']}` | {r['執行時點']} | {r['進場價']} | {r['出場價']} "
            f"| {r['淨年化']:+.1%} | {r['夏普']:.2f} | {r['最大回撤']:.1%} | {r['進出場次數']} "
            f"| {r['單筆淨報酬平均']:+.2%} | {r['勝率']:.0%} | {r['平均持有日']:.1f} |"
        )
    # 隔夜段／日內段貢獻拆解與判讀
    seen: dict[str, dict[str, dict]] = {}
    for r in rows:
        seen.setdefault(r["因子"], {})[r["執行時點"]] = r
    lines += ["", "## 判讀", ""]
    for name, v in seen.items():
        v0 = v.get("t 收盤（盤後定價，回測假設）")
        v1 = v.get("t+1 開盤")
        v2 = v.get("t+1 收盤")
        if not (v0 and v1 and v2):
            continue
        overnight = (v0["淨年化"] - v1["淨年化"]) * 100.0
        intraday = (v1["淨年化"] - v2["淨年化"]) * 100.0
        lines.append(
            f"- `{name}`：**隔夜段**（t收盤 − t+1開盤）貢獻 {overnight:+.1f}pp/年、"
            f"**日內段**（t+1開盤 − t+1收盤）貢獻 {intraday:+.1f}pp/年"
        )
        share = v2["淨年化"] / v0["淨年化"] if v0["淨年化"] > 0 else float("nan")
        share_s = f"{share:.0%}" if np.isfinite(share) else "-"
        if np.isfinite(share) and share < 0.5:
            lines.append(
                f"  - ⚠️ t+1 收盤年化僅剩 {v2['淨年化']:+.1%}（保住 {share_s}）——"
                "alpha 高度依賴 t→t+1 段，實務必須靠盤後定價或開盤執行，且對收盤後消息脆弱，"
                "建議搭配事件排除驗證"
            )
        else:
            lines.append(
                f"  - t+1 收盤仍保有 {v2['淨年化']:+.1%}（保住 {share_s}）——執行時點風險有限"
            )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path
