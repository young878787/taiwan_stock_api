"""回測報告組裝：分年統計、穩健性檢驗與解讀段落。"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from kstock.backtest.engine import TRADING_DAYS

from qlab.backtest.portfolio import PortfolioResult


def _yearly_stats(daily: pd.Series) -> dict[int, tuple[float, float, float]]:
    """日報酬 → {年份: (年報酬, 年內夏普, 年內 MDD)}。"""
    out: dict[int, tuple[float, float, float]] = {}
    for year, chunk in daily.groupby(daily.index.year):
        chunk = chunk.fillna(0.0)
        ret = float((1.0 + chunk).prod() - 1.0)
        std = chunk.std(ddof=1)
        sharpe = float(chunk.mean() / std * np.sqrt(TRADING_DAYS)) if std else 0.0
        equity = (1.0 + chunk).cumprod()
        mdd = float((1.0 - equity / equity.cummax()).max()) if len(chunk) else 0.0
        out[int(year)] = (ret, sharpe, mdd)
    return out


def _yearly_section(
    portfolios: list[tuple[str, pd.Series]],
    bench_daily: pd.Series | None,
    bench_name: str = "基準",
) -> list[str]:
    """逐年表現區塊：檢視是否單一年度（暴漲/暴跌）貢獻了全部報酬。"""
    bench_stats = _yearly_stats(bench_daily) if bench_daily is not None and len(bench_daily) else {}
    port_stats = {name: _yearly_stats(daily) for name, daily in portfolios}
    years = sorted(set(bench_stats) | {y for stats in port_stats.values() for y in stats})
    lines = [
        "",
        "## 逐年表現（年報酬，含成本淨值；括號內為年內夏普）",
        "",
        "用途：檢查報酬是否集中在單一年度（暴漲/暴跌年），而非逐年穩定",
        "",
        "| 年度 | " + " | ".join(name for name, _ in portfolios) + f" | {bench_name} | 最佳因子超額 |",
        "|---|" + "---|" * (len(portfolios) + 2),
    ]
    for y in years:
        cells = []
        for name, _ in portfolios:
            ret, sharpe, _mdd = port_stats[name].get(y, (float("nan"), float("nan"), float("nan")))
            cells.append(f"{ret:+.1%}（{sharpe:.2f}）")
        b_ret = bench_stats.get(y, (float("nan"),) * 3)[0]
        b_cell = f"{b_ret:+.1%}" if np.isfinite(b_ret) else "-"
        best = max((port_stats[n].get(y, (float("nan"),))[0] for n, _ in portfolios), default=float("nan"))
        lines.append(f"| {y} | " + " | ".join(cells) + f" | {b_cell} | {best - b_ret:+.1%} |")
    lines += [
        "",
        "各年度最大回撤：",
        "",
        "| 年度 | " + " | ".join(name for name, _ in portfolios) + f" | {bench_name} |",
        "|---|" + "---|" * (len(portfolios) + 1),
    ]
    for y in years:
        cells = [f"{port_stats[n].get(y, (0, 0, float('nan')))[2]:.1%}" for n, _ in portfolios]
        b_mdd = bench_stats.get(y, (0, 0, float("nan")))[2]
        b_cell = f"{b_mdd:.1%}" if np.isfinite(b_mdd) else "-"
        lines.append(f"| {y} | " + " | ".join(cells) + f" | {b_cell} |")
    return lines


def _robustness_section(
    results: list[PortfolioResult],
    combined: PortfolioResult,
    gross_results: list[PortfolioResult] | None,
    gross_combined: PortfolioResult | None,
    ic_stability_map: dict[str, tuple[float, float, float]] | None,
) -> list[str]:
    """成本與穩健性對照區塊：免成本年化、成本侵蝕、IS/OOS IC。"""
    gross_map = {r.factor_name: r for r in (gross_results or [])}
    if gross_combined is not None:
        gross_map[combined.factor_name] = gross_combined
    stab = ic_stability_map or {}
    lines = [
        "",
        "## 成本與穩健性對照",
        "",
        "免成本＝同訊號、零成本重跑（僅驗證訊號有無 alpha）；IC 以時間前 70% 為 IS、其餘為 OOS。",
        "",
        "| 投組 | 淨年化 | 免成本年化 | 成本侵蝕 | IS IC | OOS IC（t 值） |",
        "|---|---|---|---|---|---|",
    ]
    for r in [*results, combined]:
        g = gross_map.get(r.factor_name)
        gross_ann = g.annual_return if g is not None else float("nan")
        erosion = (gross_ann - r.annual_return) * 100.0
        s = stab.get(r.factor_name)
        is_ic = f"{s[0]:+.4f}" if s and np.isfinite(s[0]) else "-"
        oos = f"{s[1]:+.4f}（{s[2]:+.2f}）" if s and np.isfinite(s[1]) else "-"
        lines.append(
            f"| `{r.factor_name}` | {r.annual_return:+.1%} | {gross_ann:+.1%} | {erosion:+.1f}pp | {is_ic} | {oos} |"
        )
    return lines


def _interpretation(
    combined: PortfolioResult,
    bench: dict[str, float],
    bench_daily: pd.Series | None,
    gross_results: list[PortfolioResult] | None,
    gross_combined: PortfolioResult | None,
    ic_stability_map: dict[str, tuple[float, float, float]] | None,
) -> list[str]:
    """自動判讀：成本侵蝕、OOS IC 穩定性、報酬集中度、回撤對比。"""
    lines = ["", "## 判讀", ""]
    stab = ic_stability_map or {}
    for name, (is_ic, oos_ic, t) in stab.items():
        if not np.isfinite(oos_ic):
            lines.append(f"- `{name}`：OOS IC 樣本不足，無法評估穩定性")
        elif np.isfinite(is_ic) and (is_ic >= 0) != (oos_ic >= 0):
            lines.append(
                f"- `{name}`：⚠️ OOS IC（{oos_ic:+.4f}）與 IS IC（{is_ic:+.4f}）**變號** → 訊號不穩定，勿交易"
            )
        elif abs(t) < 2:
            lines.append(
                f"- `{name}`：OOS IC 同號但**不顯著**（|t|={abs(t):.2f}<2）→ 樣本外 alpha 證據薄弱，勿以全樣本績效下結論"
            )
        else:
            lines.append(f"- `{name}`：OOS IC 同號且顯著（t={t:+.2f}）→ 有樣本外證據")
    gc = gross_combined
    if gc is not None:
        pp = (gc.annual_return - combined.annual_return) * 100.0
        if pp > 3:
            lines.append(
                f"- 成本侵蝕 {pp:.1f}pp/年（淨 {combined.annual_return:+.1%} vs 免成本 {gc.annual_return:+.1%}）："
                "顯著，優先拉長再平衡間隔或加大緩衝帶"
            )
        elif pp > 0:
            lines.append(f"- 成本侵蝕 {pp:.1f}pp/年：影響有限")
        else:
            lines.append("- 免成本年化未高於淨年化（無成本侵蝕問題）")
    if bench_daily is not None and len(combined.daily) and len(bench_daily):
        port_stats = _yearly_stats(combined.daily)
        bench_stats = _yearly_stats(bench_daily)
        excess = {
            y: v[0] - bench_stats.get(y, (float("nan"),))[0] for y, v in port_stats.items()
        }
        excess = {y: e for y, e in excess.items() if np.isfinite(e)}
        if excess:
            y_best = max(excess, key=lambda y: excess[y])
            lines.append(
                f"- 報酬集中度：超額報酬最集中於 {y_best}（{excess[y_best]:+.1%}）；"
                "若單一年度貢獻過半，需警惕對特定行情的依賴"
            )
    if combined.max_drawdown > bench["max_drawdown"]:
        lines.append(
            f"- 回撤：策略 MDD {combined.max_drawdown:.1%} **高於**基準 {bench['max_drawdown']:.1%}，"
            "風險調整後優勢需審視"
        )
    else:
        lines.append(
            f"- 回撤：策略 MDD {combined.max_drawdown:.1%} 低於基準 {bench['max_drawdown']:.1%}"
        )
    return lines


def build_report(
    results: list[PortfolioResult],
    combined: PortfolioResult,
    bench: dict[str, float],
    direction_used: dict[str, str],
    params: dict[str, str],
    bench_daily: pd.Series | None = None,
    bench_name: str = "基準",
    bench_label: str = "全標的等權、每日再平衡，免成本",
    gross_results: list[PortfolioResult] | None = None,
    gross_combined: PortfolioResult | None = None,
    ic_stability_map: dict[str, tuple[float, float, float]] | None = None,
) -> str:
    """組裝 Markdown 回測報告。

    ``gross_results``／``gross_combined``：同訊號零成本對照（量化成本侵蝕）；
    ``ic_stability_map``：{因子: (IS IC, OOS IC, OOS t 值)}（檢驗 auto 方向的穩健性）。
    """
    adjust_gap = (
        "官方查不到的期間仍可能有復權跳動，見參數「復權來源」"
        if params.get("復權來源", "").startswith("official")
        else "殘留減資/分割復權跳動為已知限制"
    )
    lines = [
        "# fin_factor 台股投組回測報告",
        "",
        f"- 產出時間：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "- **評估準則：一律以含成本（淨）績效為準**；免成本結果僅供訊號有效性驗證",
        "- 成本模型（純現金）：手續費單邊 commission、賣出證交稅 tax、滑價 slippage"
        "（台股預設來回 0.585% = 0.1425%×2 + 0.3%；借貸成本不計）",
        "- 無前視偏差：t 日收盤後訊號，t+1 日才開始計損益（kstock 回測引擎保證）",
        "- 報酬口徑：**復權價**（$close × $factor，向後調整、含股息；除權息不再視為虧損；"
        f"{adjust_gap}）",
    ]
    if any("（auto" in str(v) for v in direction_used.values()):
        lines.append(
            "- ⚠️ 方向=auto 為**全樣本 in-sample 判斷**（前視）：OOS IC 對照見「成本與穩健性對照」，"
            "正式評估請用 `--oos 0.7` 或明確指定 --direction top/bottom"
        )
    n_sym = int(str(params.get("標的數", "0")) or 0)
    if 0 < n_sym <= 20:
        lines.append("- ⚠️ 因子與回測跑在 debug 子集（20 檔），結果僅供管線驗證")
    else:
        lines.append(f"- 標的宇宙：{n_sym} 檔（正式評估口徑）")
    lines += ["## 參數", ""]
    lines += [f"- {k}：{v}" for k, v in params.items()]
    lines += [
        "",
        "## 績效總表",
        "",
        "| 投組 | 方向 | 總報酬 | 年化 | 夏普 | 最大回撤 | 波動 | 換倉比例/次 | 進出場次數 | 持倉日勝率 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in [*results, combined]:
        d = direction_used.get(r.factor_name, r.direction)
        lines.append(
            f"| `{r.factor_name}` | {d} | {r.total_return:+.1%} | {r.annual_return:+.1%} "
            f"| {r.sharpe:.2f} | {r.max_drawdown:.1%} | {r.volatility:.1%} "
            f"| {r.avg_turnover:.0%} | {r.trade_count} | {r.win_rate:.0%} |"
        )
    lines.append(
        f"| 基準：{bench_label} | - | {bench['total_return']:+.1%} | {bench['annual_return']:+.1%} "
        f"| {bench['sharpe']:.2f} | {bench['max_drawdown']:.1%} | {bench['volatility']:.1%} | - | - | - |"
    )
    lines += _robustness_section(results, combined, gross_results, gross_combined, ic_stability_map)
    lines += _yearly_section(
        [(r.factor_name, r.daily) for r in results] + [(combined.factor_name, combined.daily)],
        bench_daily,
        bench_name=bench_name,
    )
    lines += _interpretation(combined, bench, bench_daily, gross_results, gross_combined, ic_stability_map)
    return "\n".join(lines) + "\n"
