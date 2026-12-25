"""訊號建構、買方方向判斷與投組績效引擎（t 日收盤訊號、t+1 日生效，無前視偏差由 kstock 引擎保證）。"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from kstock.backtest.engine import TRADING_DAYS, run_backtest

from qlab.factor_report import (
    daily_rank_ic,
    forward_returns,
)


@dataclass(frozen=True)
class PortfolioResult:
    """單一因子投組的回測結果。"""

    factor_name: str
    direction: str  # top=買因子最大者、bottom=買因子最小者、short=放空因子最大者
    total_return: float
    annual_return: float
    volatility: float
    sharpe: float
    max_drawdown: float
    trade_count: int
    avg_turnover: float  # 每次再平衡更換 slot 的比例（0~1）
    win_rate: float  # 持倉日中正報酬比例
    daily: pd.Series = field(default=None, repr=False, compare=False)  # type: ignore[assignment]
    equity: pd.Series = field(default=None, repr=False, compare=False)  # type: ignore[assignment]


def auto_direction(
    factor_wide: pd.DataFrame,
    price_df: pd.DataFrame,
    fwd_days: int = 5,
) -> tuple[str, float]:
    """以全樣本 Rank IC 決定買方方向（IC >= 0 買大、否則買小）。

    注意：這是 in-sample 判斷，僅方便快速驗證；嚴謹做法應以樣本外 IC 決定。
    """
    fwd = forward_returns(price_df, days=fwd_days)
    ic = daily_rank_ic(factor_wide, fwd)
    if len(ic) == 0 or np.isnan(ic.mean()):
        return "bottom", float("nan")
    return ("top", float(ic.mean())) if ic.mean() >= 0 else ("bottom", float(ic.mean()))


def ic_stability(
    factor_wides: dict[str, pd.DataFrame],
    price_df: pd.DataFrame,
    fwd_days: int = 5,
    is_ratio: float = 0.7,
) -> dict[str, tuple[float, float, float]]:
    """IC 樣本穩定性：以時間前 ``is_ratio`` 切分 IS/OOS，回傳 {因子: (IS IC, OOS IC, OOS t 值)}。

    因子皆為 trailing 計算，切片不引入前視；OOS IC 與 IS IC 變號或 |t|<2
    代表全樣本 auto 方向的 alpha 證據薄弱。
    """
    dates = price_df.index.get_level_values("datetime").unique().sort_values()
    split = int(len(dates) * is_ratio)
    is_dates, oos_dates = set(dates[:split]), set(dates[split:])
    fwd = forward_returns(price_df, days=fwd_days)
    out: dict[str, tuple[float, float, float]] = {}
    for name, fw in factor_wides.items():
        is_ic = daily_rank_ic(fw[fw.index.isin(is_dates)], fwd)
        oos_ic = daily_rank_ic(fw[fw.index.isin(oos_dates)], fwd)
        if len(oos_ic) < 10 or oos_ic.std() == 0:
            out[name] = (float(is_ic.mean()) if len(is_ic) else float("nan"), float("nan"), float("nan"))
            continue
        t = float(oos_ic.mean() / (oos_ic.std() / np.sqrt(len(oos_ic))))
        out[name] = (float(is_ic.mean()) if len(is_ic) else float("nan"), float(oos_ic.mean()), t)
    return out


def _resolve_directions(
    factor_wides: dict[str, pd.DataFrame],
    price_df: pd.DataFrame | None,
    direction: str | dict[str, str],
    fwd_days: int,
) -> dict[str, str]:
    """把 direction 參數解析成逐因子乾淨方向（top/bottom），供免成本重跑沿用同訊號。"""
    if isinstance(direction, dict):
        return dict(direction)
    if direction == "auto":
        if price_df is None:
            raise ValueError("direction=auto 需要 price_df（daily_pv 長表）以計算 IC")
        return {name: auto_direction(fw, price_df, fwd_days=fwd_days)[0] for name, fw in factor_wides.items()}
    return {name: direction for name in factor_wides}


def build_signals(
    factor_wide: pd.DataFrame,
    top_n: int,
    rebalance_days: int,
    direction: str,
    buffer_n: int | None = None,
) -> tuple[pd.DataFrame, float]:
    """由因子值建立每日持倉訊號（1=持有多方 slot、0=空手）。

    再平衡日 = 因子索引每隔 ``rebalance_days`` 列；訊號在再平衡日收盤後產生，
    由回測引擎延後一天生效，因此此處不需再 shift。

    緩衝帶（``buffer_n`` > ``top_n`` 時）：既有持倉只要排名仍在 buffer_n 內就續抱，
    跌出才賣；空出的 slot 由排名最佳的非持倉補上（同樣限 buffer_n 內）。
    目的：降低換倉比例、壓低台股雙邊交易成本。
    回傳 (訊號表, 平均每次再平衡換倉比例)。

    ``direction`` 僅接受 top/bottom（long-only 訊號）；做空由
    :func:`evaluate_portfolios` 以 direction=short（top 訊號 + 日報酬取負）表達。
    """
    if direction not in ("top", "bottom"):
        raise ValueError(f"direction 必須是 top/bottom，收到 {direction!r}")
    band = buffer_n or top_n
    if band < top_n:
        raise ValueError(f"buffer_n（{band}）不可小於 top_n（{top_n}）")
    ascending = direction == "bottom"  # bottom=買最小者 → rank 1 = 最小
    sig = pd.DataFrame(0.0, index=factor_wide.index, columns=factor_wide.columns)
    turnovers: list[float] = []
    prev_picks: set | None = None
    row_pos = list(range(0, len(factor_wide.index), rebalance_days))
    for k, start in enumerate(row_pos):
        end = row_pos[k + 1] if k + 1 < len(row_pos) else len(factor_wide.index)
        row = factor_wide.iloc[start].dropna()
        if row.empty:
            prev_picks = set()
            continue
        ranks = row.rank(ascending=ascending)
        if prev_picks is None:
            picks = set(ranks.nsmallest(top_n).index)
        else:
            keep = {s for s in prev_picks & set(ranks.index) if ranks[s] <= band}
            need = top_n - len(keep)
            fresh = ranks.drop(index=[s for s in keep if s in ranks.index]).nsmallest(need).index
            picks = keep | set(fresh)
            picks = {s for s in picks if ranks.get(s, np.inf) <= band}
        sig.iloc[start:end, sig.columns.get_indexer(sorted(picks))] = 1.0
        if prev_picks is not None:
            overlap = len(prev_picks & picks)
            turnovers.append(1.0 - overlap / top_n)
        prev_picks = picks
    avg_turnover = float(np.mean(turnovers)) if turnovers else 0.0
    return sig, avg_turnover


def _metrics(daily: pd.Series) -> dict[str, float]:
    """投組日報酬 → 績效指標（沿用引擎的年化/夏普慣例：252 交易日）。"""
    daily = daily.fillna(0.0)
    equity = (1.0 + daily).cumprod()
    n = len(daily)
    total = float(equity.iloc[-1] - 1.0) if n else 0.0
    annual = (1.0 + total) ** (TRADING_DAYS / n) - 1.0 if n > 2 else 0.0
    vol = float(daily.std(ddof=1) * np.sqrt(TRADING_DAYS)) if n > 1 else 0.0
    sharpe = float(daily.mean() / daily.std(ddof=1) * np.sqrt(TRADING_DAYS)) if n > 1 and daily.std(ddof=1) else 0.0
    peak = equity.cummax()
    mdd = float((1.0 - equity / peak).max()) if n else 0.0
    active = daily[daily != 0.0]
    win_rate = float((active > 0).mean()) if len(active) else 0.0
    return {
        "total_return": total,
        "annual_return": annual,
        "volatility": vol,
        "sharpe": sharpe,
        "max_drawdown": mdd,
        "win_rate": win_rate,
    }


def portfolio_daily_returns(
    signals: pd.DataFrame,
    close_wide: pd.DataFrame,
    top_n: int,
    fee_rate: float,
    slippage_rate: float = 0.0,
) -> tuple[pd.Series, int]:
    """逐標的跑 :func:`run_backtest`，等權聚合為投組日報酬。

    每個 slot 資金 1/``top_n``；未滿 ``top_n`` 檔時剩餘 slot 視為現金（報酬 0）。
    停牌等造成的盤中缺口以「壓縮序列」處理（該標的缺日不計損益）。
    回傳 (投組日報酬, 總進出場次數)。
    """
    common_cols = [c for c in signals.columns if c in close_wide.columns]
    rets = pd.DataFrame(0.0, index=close_wide.index, columns=common_cols)
    total_trades = 0
    for sym in common_cols:
        close_s = close_wide[sym].dropna()
        if len(close_s) < 3:
            continue
        sig_s = signals[sym].reindex(close_s.index).fillna(0.0).astype(int)
        res = run_backtest(
            sig_s.tolist(),
            close_s.tolist(),
            fee_rate=fee_rate,
            slippage_rate=slippage_rate,
            tax_rate=0.0,  # qlab 口徑：證交稅已攤半併入 fee_rate（commission + tax/2），引擎不再另扣
        )
        rets.loc[close_s.index, sym] = np.asarray(res.daily_returns, dtype=float)
        total_trades += res.trade_count
    portfolio = rets.sum(axis=1) / top_n
    return portfolio, total_trades


def benchmark_daily_returns(close_wide: pd.DataFrame) -> pd.Series:
    """基準：所有標的等權、**每日再平衡**的組合日報酬（不含成本）。

    注意：這是「每日再平衡等權」，不是靜態買入持有——標籤以此為準，
    兩者的再平衡溢價不同，比較時須知悉。
    """
    return close_wide.pct_change(fill_method=None).mean(axis=1)


def _resolve_benchmark(close_wide: pd.DataFrame) -> tuple[pd.Series, str, str]:
    """基準序列與標籤：**以臺灣大盤（TAIEX）為主**，正本沒有資料才 fallback 全標的等權。

    回傳 (日報酬, 完整標籤, 表格欄位短名)。大盤採含息報酬指數（正本 TAIEX_TRI，
    與策略復權含息口徑對齊）；對齊回測交易日後覆蓋率不足 50% 視為不可用。
    """
    from qlab.backtest.benchmark import load_taiex_daily_returns

    mkt = load_taiex_daily_returns(close_wide.index.min(), close_wide.index.max())
    if mkt is not None:
        daily, label = mkt
        aligned = daily.reindex(close_wide.index).dropna()
        if len(aligned) >= 30 and len(aligned) >= len(close_wide.index) * 0.5:
            return aligned, label, "大盤"
    return benchmark_daily_returns(close_wide), "全標的等權、每日再平衡，免成本", "基準"


def evaluate_portfolios(
    factor_wides: dict[str, pd.DataFrame],
    close_wide: pd.DataFrame,
    price_df: pd.DataFrame | None = None,
    top_n: int = 5,
    rebalance_days: int = 20,
    direction: str | dict[str, str] = "auto",
    buffer_n: int | None = None,
    commission: float = 0.001425,
    tax: float = 0.003,
    slippage_rate: float = 0.0,
    fwd_days: int = 5,
) -> tuple[list[PortfolioResult], PortfolioResult, dict[str, float], dict[str, str]]:
    """對多個因子各跑一組投組回測，另附「因子組合」（等權平均各投組日報酬）。

    績效一律為**含成本淨值**（手續費 + 證交稅 + 滑價；純現金，借貸成本不計）；
    免成本情境請把 commission/tax/slippage 全設 0。
    ``direction`` 支援 top/bottom/short/auto：``short``＝放空因子最大者（做空），
    以「top 訊號、日報酬取負」表達——成本結構與做多對稱（進出各一次手續費、
    賣出側證交稅），借券費依評估規則不計。
    回傳 (各因子結果, 因子組合結果, 基準指標, 各因子實際使用的方向與其 IC)。
    """
    if direction not in ("top", "bottom", "short", "auto") and not isinstance(direction, dict):
        raise ValueError(f"direction 必須是 top/bottom/short/auto，收到 {direction!r}")
    fee_rate = commission + tax / 2.0  # 單邊費率：來回 = 2×commission + tax
    results: list[PortfolioResult] = []
    direction_used: dict[str, str] = {}
    daily_map: dict[str, pd.Series] = {}
    for name, fw in factor_wides.items():
        if isinstance(direction, dict):
            # 逐因子指定方向（樣本外驗證用：方向由 IS 期間決定）
            if name not in direction:
                raise ValueError(f"direction dict 缺少因子 {name!r}")
            used = direction[name]
            direction_used[name] = used
        elif direction == "auto":
            if price_df is None:
                raise ValueError("direction=auto 需要 price_df（daily_pv 長表）以計算 IC")
            used, ic_mean = auto_direction(fw, price_df, fwd_days=fwd_days)
            direction_used[name] = f"{used}（auto，全樣本 IC={ic_mean:.4f}）"
        else:
            used = direction
            direction_used[name] = used
        if used not in ("top", "bottom", "short"):
            raise ValueError(f"direction 必須是 top/bottom/short，收到 {used!r}")
        sig, avg_turnover = build_signals(
            fw,
            top_n=top_n,
            rebalance_days=rebalance_days,
            direction="top" if used == "short" else used,
            buffer_n=buffer_n,
        )
        daily, trades = portfolio_daily_returns(
            sig, close_wide, top_n=top_n, fee_rate=fee_rate, slippage_rate=slippage_rate
        )
        if used == "short":
            daily = -daily
        m = _metrics(daily)
        results.append(
            PortfolioResult(
                factor_name=name,
                direction=used,
                total_return=m["total_return"],
                annual_return=m["annual_return"],
                volatility=m["volatility"],
                sharpe=m["sharpe"],
                max_drawdown=m["max_drawdown"],
                trade_count=trades,
                avg_turnover=avg_turnover,
                win_rate=m["win_rate"],
                daily=daily,
                equity=(1.0 + daily).cumprod(),
            )
        )
        daily_map[name] = daily

    combined_daily = pd.concat(daily_map.values(), axis=1).fillna(0.0).mean(axis=1) if daily_map else pd.Series(dtype=float)
    combined = PortfolioResult(
        factor_name="組合（各因子投組等權平均）",
        direction="mixed" if len(set(r.direction for r in results)) > 1 else (results[0].direction if results else "-"),
        **_metrics(combined_daily),
        trade_count=sum(r.trade_count for r in results),
        avg_turnover=float(np.mean([r.avg_turnover for r in results])) if results else 0.0,
        daily=combined_daily,
        equity=(1.0 + combined_daily).cumprod(),
    )
    bench = _metrics(benchmark_daily_returns(close_wide))
    return results, combined, bench, direction_used
