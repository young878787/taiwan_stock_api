import numpy as np
import pandas as pd




def test_auto_direction_uses_ic_sign():
    from qlab.backtest.portfolio import auto_direction

    idx = pd.date_range("2024-01-01", periods=30, freq="D")
    cols = ["A", "B", "C", "D", "E", "F"]
    close = pd.DataFrame(100.0, index=idx, columns=cols)
    # 讓 A..C 連續上漲、D..F 連續下跌 → 動能為正（因子大者未來漲）
    close.loc[:, ["A", "B", "C"]] = 100.0 * (1.01 ** np.arange(30))[:, None]
    close.loc[:, ["D", "E", "F"]] = 100.0 * (0.99 ** np.arange(30))[:, None]
    price_df = close.stack().rename("$close").rename_axis(["datetime", "instrument"]).to_frame()
    # 因子相對排序固定：A..C 恆為高值、D..F 恆為低值（與價格路徑方向一致）
    factor = pd.DataFrame(
        {c: (1.0 if c in ("A", "B", "C") else 0.0) for c in cols},
        index=idx,
    )
    direction, ic = auto_direction(factor, price_df, fwd_days=5)
    assert direction == "top"
    assert ic > 0


def test_rerun_factors_on_data(tmp_path):
    """在指定資料集上重跑 factor.py（RD-Agent 約定：讀 daily_pv.h5、寫 result.h5）。"""
    import textwrap

    from qlab.backtest.loading import rerun_factors_on_data

    idx = pd.date_range("2024-01-01", periods=30, freq="D")
    cols = [f"S{i}" for i in range(5)]
    price = pd.DataFrame(
        100.0 * (1.0 + 0.01 * np.sin(np.arange(30)))[:, None].repeat(5, axis=1),
        index=idx,
        columns=cols,
    )
    long = price.stack().rename("$close").rename_axis(["datetime", "instrument"]).to_frame()
    data_h5 = tmp_path / "daily_pv.h5"
    long.to_hdf(data_h5, key="data")

    # 假工作區：一個「LLM 生成」的 factor.py + 既有 result.h5（collect_results 靠它識別因子名）
    ws = tmp_path / "RD-Agent_workspace" / "abc123"
    ws.mkdir(parents=True)
    (ws / "factor.py").write_text(
        textwrap.dedent(
            """
            import pandas as pd

            def run():
                df = pd.read_hdf('daily_pv.h5')
                df['f'] = df.groupby(level='instrument')['$close'].pct_change()
                df[['f']].to_hdf('result.h5', key='data')

            if __name__ == '__main__':
                run()
            """
        ),
        encoding="utf-8",
    )
    prior = long.copy()
    prior["f"] = prior.groupby(level="instrument")["$close"].pct_change()
    prior[["f"]].to_hdf(ws / "result.h5", key="data")

    out = rerun_factors_on_data(
        ("f",), data_h5, tmp_path / "work", workspace=tmp_path / "RD-Agent_workspace"
    )
    assert "f" in out
    wide = out["f"]
    assert wide.shape == (30, 5)
    assert wide.notna().sum().sum() == 145  # 每檔第一日 pct_change 為 NaN（5 檔 × 29）


def test_ic_stability_split_signs():
    """ic_stability：IS/OOS 切分回傳 (IS IC, OOS IC, OOS t)；穩定因子兩段同號。"""
    from qlab.backtest.portfolio import ic_stability

    idx = pd.date_range("2024-01-01", periods=60, freq="D")
    cols = ["A", "B", "C", "D", "E", "F"]
    # 各標的不同成長率（A 最強 → F 最弱），確保前瞻報酬排序穩定
    growth = np.array([1.010, 1.008, 1.006, 0.994, 0.992, 0.990])
    close = pd.DataFrame(
        100.0 * np.cumprod(np.tile(growth, (60, 1)), axis=0), index=idx, columns=cols
    )
    price_df = close.stack().rename("$close").rename_axis(["datetime", "instrument"]).to_frame()
    # 因子 = 排序基底 + 雜訊（IC 逐日變動但均值為正）
    rng = np.random.default_rng(0)
    base = np.array([3.0, 2.0, 1.0, -1.0, -2.0, -3.0])
    factor = pd.DataFrame(
        rng.normal(0, 0.5, (60, 6)) + base, index=idx, columns=cols
    )

    stab = ic_stability({"f": factor}, price_df, fwd_days=5)
    is_ic, oos_ic, t = stab["f"]
    assert is_ic > 0 and oos_ic > 0  # 全期動能方向一致 → 兩段同號
    assert np.isfinite(t)


def test_resolve_directions_auto_and_fixed():
    from qlab.backtest.portfolio import _resolve_directions

    idx = pd.date_range("2024-01-01", periods=30, freq="D")
    cols = ["A", "B", "C", "D", "E", "F"]
    close = pd.DataFrame(100.0, index=idx, columns=cols)
    close.loc[:, ["A", "B", "C"]] = 100.0 * (1.01 ** np.arange(30))[:, None]
    close.loc[:, ["D", "E", "F"]] = 100.0 * (0.99 ** np.arange(30))[:, None]
    price_df = close.stack().rename("$close").rename_axis(["datetime", "instrument"]).to_frame()
    factor = pd.DataFrame({c: (1.0 if c in ("A", "B", "C") else 0.0) for c in cols}, index=idx)

    fixed = _resolve_directions({"f": factor}, None, "bottom", 5)
    assert fixed == {"f": "bottom"}
    auto = _resolve_directions({"f": factor}, price_df, "auto", 5)
    assert auto == {"f": "top"}  # 動能為正 → auto 選 top


def test_build_report_robustness_and_interpretation():
    """報告應含免成本對照、OOS IC 欄位、auto 警告與判讀區塊；基準標籤為每日再平衡。"""
    from qlab.backtest.report import build_report
    from qlab.backtest.portfolio import evaluate_portfolios

    rng = np.random.default_rng(7)
    idx = pd.date_range("2024-01-01", periods=80, freq="D")
    cols = [f"S{i}" for i in range(8)]
    close = pd.DataFrame(
        100.0 * np.cumprod(1.0 + rng.normal(0.001, 0.02, (80, 8)), axis=0), index=idx, columns=cols
    )
    factor = pd.DataFrame(rng.normal(size=(80, 8)), index=idx, columns=cols)

    results, combined, bench, dirs = evaluate_portfolios(
        {"f": factor}, close, top_n=3, rebalance_days=5, direction="bottom"
    )
    gross_results, gross_combined, _gb, _gd = evaluate_portfolios(
        {"f": factor}, close, top_n=3, rebalance_days=5, direction="bottom",
        commission=0.0, tax=0.0,
    )
    stab = {"f": (0.05, -0.02, -0.8)}  # 刻意讓 OOS 與 IS 變號
    params = {"因子": "f", "top_n": "3", "標的數": "8"}

    report = build_report(
        results, combined, bench, dirs, params,
        bench_daily=close.pct_change(fill_method=None).mean(axis=1),
        gross_results=gross_results,
        gross_combined=gross_combined,
        ic_stability_map=stab,
    )
    assert "成本與穩健性對照" in report
    assert "免成本年化" in report and "成本侵蝕" in report
    assert "每日再平衡" in report and "買入持有" not in report
    assert "變號" in report  # OOS IC 與 IS 變號的判讀
    assert "報酬集中度" in report and "判讀" in report

    # auto 方向 → 報告頭部需有 in-sample 警告
    results_a, combined_a, bench_a, dirs_a = evaluate_portfolios(
        {"f": factor}, close, price_df=close.stack().rename("$close").rename_axis(
            ["datetime", "instrument"]).to_frame(),
        top_n=3, rebalance_days=5, direction="auto",
    )
    report_a = build_report(results_a, combined_a, bench_a, dirs_a, params)
    assert "in-sample" in report_a and "auto" in report_a


def _mcap_case(tmp_path):
    """前 6 檔在名單內、因子與未來報酬同序；後 6 檔不在名單、反序（混進來 IC 就不是 1）。"""
    from datetime import date

    idx = pd.date_range("2024-01-02", periods=30, freq="D")
    cols = [f"TSE{1100 + i}" for i in range(12)]
    growth = np.array([0.001 * (i + 1) for i in range(6)] * 2)
    close = pd.DataFrame(100.0 * (1.0 + growth) ** np.arange(30)[:, None], index=idx, columns=cols)
    long = close.stack().rename("$close").rename_axis(["datetime", "instrument"]).to_frame()
    long["$volume"] = 1000.0
    data = tmp_path / "mcap" / "daily_pv.h5"
    data.parent.mkdir()
    long.to_hdf(data, key="data")

    factor = np.concatenate([np.arange(6.0), 100.0 - np.arange(6.0)])
    values = pd.DataFrame(np.tile(factor, (30, 1)), index=idx, columns=cols)
    # 偶數日名單內前兩檔互換（IC=33/35），避免 IC 恆為 1、標準差 0 而被略過
    values.iloc[::2, [0, 1]] = [1.0, 0.0]
    ws = tmp_path / "ws"
    (ws / "abc").mkdir(parents=True)
    frame = values.stack().rename("f").rename_axis(["datetime", "instrument"]).to_frame()
    frame.to_hdf(ws / "abc" / "result.h5", key="data")

    members = "snapshot_date,symbol\n" + "".join(f"{date(2024, 1, 1)},{c[3:]}\n" for c in cols[:6])
    return ws, data, members


def test_factor_report_applies_daily_membership(tmp_path):
    from qlab.factor_report import export_report

    ws, data, members = _mcap_case(tmp_path)
    plain = export_report(workspace=ws, output=tmp_path / "plain.md", data=data).read_text(encoding="utf-8")
    assert "逐日名單" not in plain and "| `f`" in plain
    assert "mean=0.970" not in plain

    (data.parent / "membership.csv").write_text(members, encoding="utf-8")
    masked = export_report(workspace=ws, output=tmp_path / "masked.md", data=data).read_text(encoding="utf-8")
    assert "逐日名單" in masked
    assert "mean=0.9703" in masked


def test_backtest_with_market_cap_universe(tmp_path, monkeypatch):
    """--mcap-top-n 全流程：只買名單內標的，報告寫明宇宙、偏差標註與復權來源。"""
    from datetime import date

    import polars as pl

    from qlab import universe
    from qlab.backtest import benchmark
    from qlab.backtest.runners import run_backtest_report, run_execution_timing_report, run_oos_report

    idx = pd.date_range("2024-01-01", periods=200, freq="B")
    cols = [f"TSE{1100 + i}" for i in range(8)]
    close = pd.DataFrame(100.0 * (1.001 ** np.arange(200))[:, None].repeat(8, axis=1), index=idx, columns=cols)
    long = close.stack().rename("$close").rename_axis(["datetime", "instrument"]).to_frame()
    long["$open"], long["$volume"], long["$factor"] = long["$close"], 1000.0, 1.0
    data = tmp_path / "d" / "daily_pv.h5"
    data.parent.mkdir()
    long.to_hdf(data, key="data")
    (data.parent / "README.md").write_text("- 復權來源：official（測試來源）\n", encoding="utf-8")
    ws = tmp_path / "ws"
    (ws / "abc").mkdir(parents=True)
    # 因子＝代碼序號：top 方向會買 1107、1106，名單只放 1100～1103
    (ws / "abc" / "factor.py").write_text(
        "import pandas as pd\n"
        "df = pd.read_hdf('daily_pv.h5')\n"
        "df['f'] = [float(i[3:]) for i in df.index.get_level_values('instrument')]\n"
        "df[['f']].to_hdf('result.h5', key='data')\n",
        encoding="utf-8",
    )
    long[["$close"]].rename(columns={"$close": "f"}).to_hdf(ws / "abc" / "result.h5", key="data")
    members = pl.DataFrame({"snapshot_date": [date(2023, 12, 29)] * 4, "symbol": ["1100", "1101", "1102", "1103"]})
    monkeypatch.setattr(universe, "load_membership", lambda start, end, top_n: members)
    monkeypatch.setattr(benchmark, "load_taiex_daily_returns", lambda start, end: None)
    common = dict(
        factor_names=("f",), top_n=2, data=data, workspace=ws, workdir=tmp_path / "wd",
        universe_spec=universe.UniverseSpec.market_cap(4),
    )

    out = run_backtest_report(direction="top", output=tmp_path / "bt.md", trades=True, **common)
    report = out.read_text(encoding="utf-8")
    assert "- 宇宙：market_cap(top_n=4)" in report
    assert "含下市股" in report and "每月快照" in report
    assert "- 復權來源：official（測試來源）" in report
    assert "殘留減資/分割復權跳動為已知限制" not in report
    trades = pd.read_csv(tmp_path / "trades_f.csv")
    traded = {v for c in trades.columns for v in trades[c].astype(str) if v.startswith("TSE")}
    assert traded == {"TSE1102", "TSE1103"}

    timing = run_execution_timing_report(direction="top", output=tmp_path / "et.md", **common)
    assert "- 復權來源：official（測試來源）" in timing.read_text(encoding="utf-8")

    monkeypatch.setattr("qlab.backtest.runners._prepare_universe", _with_workspace(ws))
    oos = run_oos_report(output=tmp_path / "oos.md", **{k: v for k, v in common.items() if k != "workspace"})
    text = oos.read_text(encoding="utf-8")
    assert "- 宇宙：market_cap(top_n=4)" in text and "- 復權來源：official（測試來源）" in text


def _with_workspace(ws):
    """run_oos_report 沒有 workspace 參數：測試時補給 `_prepare_universe`。"""
    from qlab.backtest.loading import _prepare_universe

    def prepare(*args, **kwargs):
        return _prepare_universe(*args, workspace=ws, **kwargs)

    return prepare
