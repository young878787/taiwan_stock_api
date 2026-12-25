"""`run_strategy`：價格口徑、成本、基準、交易明細、限制標註與可重現。"""

from __future__ import annotations

import json
import math
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest
from backtest_support import (
    REPO,
    make_settings,
    seed_daily,
    seed_events,
    seed_index,
    seed_instrument,
    spec_of,
    wave,
    weekdays,
)

sys.path.insert(0, str(REPO / "tests" / "server"))
from server_support import schema_errors  # noqa: E402

from kstock import indicators  # noqa: E402
from kstock.backtest import BacktestInputError, run_backtest, run_strategy, spec_hash  # noqa: E402
from kstock.serving.adjust import backward_factors  # noqa: E402

# entry_n=exit_n=1：收盤高於前一根就持有、低於就出場 —— 價格方向即訊號
UPDOWN = {"entry_n": 1, "exit_n": 1}
DAYS = weekdays(date(2024, 1, 2), 300)


def seed(tmp_path, *, close=None, days=DAYS, symbol="2330", industry="半導體業", events=True, index=True, **changes):
    settings = make_settings(tmp_path, **changes)
    seed_daily(settings, symbol, days, close if close is not None else wave(len(days)))
    seed_instrument(settings, symbol, industry)
    if events:
        # 復權事件表的涵蓋起點取全表最早 ex_date：放一筆別檔的事件代表「表有資料」
        seed_events(settings, "9999", [(days[0], 10.0, 9.9), (days[-1], 10.0, 9.9)])
    if index:
        seed_index(settings, {day: 1000.0 + i for i, day in enumerate(days)})
    return settings


def limitation(result: dict, keyword: str) -> list[str]:
    return [line for line in result["limitations"] if keyword in line]


def test_result_matches_contract_and_is_reproducible(tmp_path):
    settings = seed(tmp_path)
    spec = spec_of("ema_cross", {"fast": 3, "slow": 8}, DAYS)
    first, second = run_strategy(spec, settings), run_strategy(spec, settings)
    assert schema_errors("api/backtest_result_v1", first) == []
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["spec_hash"] == spec_hash(spec)
    assert first["period"] == {"start": "2024-01-02", "end": DAYS[-1].isoformat(), "bars": 300}
    assert first["conventions"] == {
        "execution": "signal_t_close_effective_t1",
        "returns": "backward_adjusted_total_return",
        "benchmark": "taiex_total_return",
        "direction": "long_only",
    }
    assert len(first["equity"]["date"]) == len(first["equity"]["net"]) == len(first["equity"]["benchmark"]) == 300
    assert first["equity"]["net"][0] == first["equity"]["gross"][0] == first["equity"]["benchmark"][0] == 1.0
    assert first["metrics"]["net"]["total_return"] < first["metrics"]["gross"]["total_return"]


def test_spec_hash_normalizes_defaults_and_integer_floats():
    base = spec_of("ema_cross", {"fast": 12, "slow": 26}, DAYS)
    same = spec_of(
        "ema_cross",
        {"slow": 26.0, "fast": 12},
        DAYS,
        direction="long_only",
        position_size="all_in",
        cost={"schedule": "cost_schedule.json@1", "category_override": None, "slippage_bps": 0},
        initial_capital_twd=1000000,
    )
    assert spec_hash(base) == spec_hash(same)
    assert spec_hash(base) != spec_hash(spec_of("ema_cross", {"fast": 12, "slow": 27}, DAYS))
    assert spec_hash(base) != spec_hash(spec_of("ema_cross", {"fast": 12, "slow": 26}, DAYS, cost={"slippage_bps": 1}))


def test_equals_calling_the_engine_directly(tmp_path):
    close = wave(300)
    settings = seed(tmp_path, close=close)
    seed_events(settings, "2330", [(DAYS[100], 100.0, 96.0), (DAYS[200], 80.0, 78.0)])
    result = run_strategy(spec_of("ema_cross", {"fast": 3, "slow": 8}, DAYS, cost={"slippage_bps": 5}), settings)

    events = pl.DataFrame(
        {"ex_date": [DAYS[100], DAYS[200]], "prev_close": [100.0, 80.0], "ref_price": [96.0, 78.0]}
    )
    adjusted = (pl.Series(close) * backward_factors(DAYS, events)).to_list()
    frame = pl.DataFrame({"close": adjusted})
    fast = indicators.compute("ema", frame, {"n": 3})["value"]
    slow = indicators.compute("ema", frame, {"n": 8})["value"]
    signal = [int(v) for v in (fast > slow).fill_null(False)]
    net = run_backtest(signal, adjusted, fee_rate=0.001425, tax_rate=0.003, slippage_rate=5 / 10_000)
    gross = run_backtest(signal, adjusted, fee_rate=0.0, tax_rate=0.0)

    assert result["equity"]["net"] == net.equity
    assert result["equity"]["gross"] == gross.equity
    metrics = result["metrics"]["net"]
    for name in ("total_return", "annual_return", "sharpe", "max_drawdown", "volatility", "trade_count", "win_rate"):
        assert metrics[name] == getattr(net, name), name
    assert metrics["exposure"] == sum(p != 0 for p in net.positions[1:]) / 299


def test_trades_compound_to_the_net_equity(tmp_path):
    settings = seed(tmp_path)
    result = run_strategy(spec_of("breakout", {"entry_n": 3, "exit_n": 2}, DAYS), settings)
    trades = result["trades"]
    assert len(trades) > 5
    product = math.prod(1.0 + t["return_net"] for t in trades)
    assert product == pytest.approx(result["equity"]["net"][-1], rel=1e-12)


def test_trade_prices_are_raw_and_returns_are_adjusted(tmp_path):
    days = weekdays(date(2024, 1, 2), 6)
    # 第 3 根除息 100→95：原始價下跌但復權報酬為 0；最後兩根出場
    settings = seed(tmp_path, days=days, close=[90.0, 100.0, 95.0, 96.0, 94.0, 94.0], events=False)
    seed_events(settings, "2330", [(days[2], 100.0, 95.0)])
    result = run_strategy(spec_of("breakout", {"entry_n": 1, "exit_n": 1}, days), settings)
    [trade] = result["trades"]
    assert (trade["entry_date"], trade["entry_price_raw"]) == (days[1].isoformat(), 100.0)
    assert (trade["exit_date"], trade["exit_price_raw"], trade["status"]) == (days[4].isoformat(), 94.0, "closed")
    assert trade["holding_days"] == 3
    assert trade["return_gross"] == pytest.approx(94.0 / 95.0 - 1.0)
    assert result["equity"]["gross"][2] == pytest.approx(1.0)


def test_open_position_at_the_end_has_no_exit(tmp_path):
    days = weekdays(date(2024, 1, 2), 4)
    settings = seed(tmp_path, days=days, close=[10.0, 11.0, 12.0, 13.0])
    [trade] = run_strategy(spec_of("breakout", UPDOWN, days), settings)["trades"]
    assert (trade["status"], trade["exit_date"], trade["exit_price_raw"]) == ("open", None, 13.0)
    assert trade["return_gross"] == pytest.approx(13.0 / 11.0 - 1.0)
    # 進場日 (1+r−手續費)，之後只算價差
    assert trade["return_net"] == pytest.approx((12.0 / 11.0 - 0.001425) * (13.0 / 12.0) - 1.0)


def test_exit_signal_on_the_last_bar_is_reported_as_open(tmp_path):
    days = weekdays(date(2024, 1, 2), 4)
    settings = seed(tmp_path, days=days, close=[10.0, 11.0, 12.0, 11.0])
    result = run_strategy(spec_of("breakout", UPDOWN, days), settings)
    [trade] = result["trades"]
    assert trade["status"] == "open"
    assert limitation(result, "最後一根")
    assert math.prod(1.0 + t["return_net"] for t in result["trades"]) == pytest.approx(result["equity"]["net"][-1])


def test_bond_etf_tax_switch_between_2016_and_2017(tmp_path):
    days = [date(2016, 12, d) for d in (27, 28, 29, 30)] + [date(2017, 1, d) for d in (3, 4, 5)]
    # 賣出訊號：2016-12-30（稅 0.1%，記在 2017-01-03 那一根）與 2017-01-04（停徵）
    close = [10.0, 11.0, 12.0, 11.0, 12.0, 11.0, 11.0]
    settings = seed(tmp_path, days=days, close=close, symbol="00679B", industry="上櫃ETF")
    result = run_strategy(spec_of("breakout", UPDOWN, days, symbol="00679B"), settings)
    assert result["category"] == "bond_etf"
    first, second = result["trades"]
    assert (first["exit_date"], second["exit_date"]) == ("2016-12-30", "2017-01-04")
    net = result["equity"]["net"]
    assert net[4] / net[3] - 1.0 == pytest.approx(-0.001425 - 0.001)
    assert net[6] / net[5] - 1.0 == pytest.approx(-0.001425)
    assert [a["sell_tax_rate"] for a in result["costs_applied"]] == [0.001, 0.0]


@pytest.mark.parametrize(
    ("symbol", "industry", "category", "tax"),
    [
        ("2330", "半導體業", "stock", 0.003),
        ("0050", "ETF", "etf", 0.001),
        ("2882B", "金融保險", "stock", 0.003),
        ("020000", "ETN", "etn", 0.001),
    ],
)
def test_category_drives_the_tax(tmp_path, symbol, industry, category, tax):
    settings = seed(tmp_path, symbol=symbol, industry=industry)
    result = run_strategy(spec_of("breakout", UPDOWN, DAYS, symbol=symbol), settings)
    assert (result["category"], result["costs_applied"][0]["sell_tax_rate"]) == (category, tax)


def test_category_override_and_unknown_instrument_are_disclosed(tmp_path):
    settings = seed(tmp_path)
    forced = run_strategy(spec_of("breakout", UPDOWN, DAYS, cost={"category_override": "etf"}), settings)
    assert forced["category"] == "etf" and limitation(forced, "成本類別由使用者指定")
    seed_daily(settings, "1234", DAYS, wave(300))
    unknown = run_strategy(spec_of("breakout", UPDOWN, DAYS, symbol="1234"), settings)
    assert unknown["category"] == "stock" and limitation(unknown, "instrument")


def test_pending_segment_is_listed_in_limitations(tmp_path):
    contracts = tmp_path / "contracts"
    shutil.copytree(REPO / "contracts", contracts)
    table = json.loads((contracts / "cost_schedule.json").read_text(encoding="utf-8"))
    stock = next(e for e in table["entries"] if e["category"] == "stock")
    stock["status"] = "pending_legislation"
    (contracts / "cost_schedule.json").write_text(json.dumps(table), encoding="utf-8")
    settings = seed(tmp_path, contracts_dir=contracts)
    result = run_strategy(spec_of("breakout", UPDOWN, DAYS), settings)
    assert result["costs_applied"][0]["status"] == "pending_legislation"
    assert limitation(result, "pending_legislation")

    clean = seed(tmp_path / "enacted")
    assert not limitation(run_strategy(spec_of("breakout", UPDOWN, DAYS), clean), "pending_legislation")


@pytest.mark.parametrize(("first", "flagged"), [(date(2026, 12, 1), True), (date(2024, 1, 2), False)])
def test_active_bond_etf_cost_is_disclosed_from_2027(tmp_path, first, flagged):
    days = weekdays(first, 60)
    settings = seed(tmp_path, days=days, symbol="00980D", industry="ETF")
    result = run_strategy(spec_of("breakout", UPDOWN, days, symbol="00980D"), settings)
    assert result["category"] == "etf"
    assert bool(limitation(result, "主動式債券 ETF")) is flagged


def test_missing_adjust_events_are_never_silent(tmp_path):
    settings = seed(tmp_path, events=False)
    result = run_strategy(spec_of("breakout", UPDOWN, DAYS), settings)
    assert limitation(result, "無復權事件資料，報酬未含息／未處理減資分割")
    # 沒有任何事件資料時，不得同時宣稱價格已依事件表復權
    assert not any("價格依 adj_event 表復權" in item for item in result["limitations"])
    assert result["conventions"]["returns"] == "unadjusted_price_return"
    assert schema_errors("api/backtest_result_v1", result) == []


def test_partial_adjust_event_coverage_is_disclosed(tmp_path):
    settings = seed(tmp_path, events=False)
    seed_events(settings, "9999", [(DAYS[200], 10.0, 9.9)])
    result = run_strategy(spec_of("breakout", UPDOWN, DAYS), settings)
    assert limitation(result, f"僅自 {DAYS[200].isoformat()}")
    assert limitation(result, f"僅至 {DAYS[200].isoformat()}")
    covered = run_strategy(spec_of("breakout", UPDOWN, DAYS), seed(tmp_path / "full"))
    assert not limitation(covered, "復權事件")


def test_untradable_rows_are_excluded_and_counted(tmp_path):
    days = weekdays(date(2024, 1, 2), 6)
    close = [10.0, 11.0, None, 0.0, 12.0, 13.0]
    settings = seed(tmp_path, days=days, close=close)
    result = run_strategy(spec_of("breakout", UPDOWN, days), settings)
    assert result["period"]["bars"] == 4
    assert days[2].isoformat() not in result["equity"]["date"]
    assert limitation(result, "2 個交易日沒有成交價")
    assert result["trades"][0]["return_gross"] == pytest.approx(13.0 / 11.0 - 1.0)


def test_long_gap_and_short_sample_are_disclosed(tmp_path):
    days = weekdays(date(2024, 1, 2), 20) + weekdays(date(2024, 6, 3), 20)
    settings = seed(tmp_path, days=days)
    result = run_strategy(spec_of("breakout", UPDOWN, days), settings)
    assert limitation(result, "無成交缺口")
    assert limitation(result, "短於一年")
    assert not limitation(run_strategy(spec_of("breakout", UPDOWN, DAYS), seed(tmp_path / "long")), "短於一年")


def test_fixed_limitations_are_always_present(tmp_path):
    result = run_strategy(spec_of("breakout", UPDOWN, DAYS), seed(tmp_path))
    for keyword in ("漲跌停", "20 元", "零股", "流動性衝擊", "倖存者偏差", "樣本外", "暖機"):
        assert limitation(result, keyword), keyword


def test_benchmark_is_the_total_return_index(tmp_path):
    settings = seed(tmp_path)
    result = run_strategy(spec_of("breakout", UPDOWN, DAYS), settings)
    tri = [1000.0 + i for i in range(300)]
    buy_and_hold = run_backtest([1] * 300, tri, fee_rate=0.0, tax_rate=0.0)
    assert result["equity"]["benchmark"] == buy_and_hold.equity
    bench = result["metrics"]["benchmark"]
    assert bench["total_return"] == buy_and_hold.total_return
    assert bench["annual_return"] == buy_and_hold.annual_return
    assert result["metrics"]["excess_annual_return_net"] == result["metrics"]["net"]["annual_return"] - bench["annual_return"]


@pytest.mark.parametrize(
    ("index_days", "reason"),
    [
        (None, "沒有 TAIEX 報酬指數"),
        (DAYS[5:], "未涵蓋"),
        (DAYS[:-5], "未涵蓋"),
        (DAYS[:100] + DAYS[140:], "缺 40 個"),
    ],
)
def test_benchmark_is_null_rather_than_substituted(tmp_path, index_days, reason):
    settings = seed(tmp_path, index=False)
    # 價格指數（未含息）有資料也不得拿來充數
    seed_index(settings, {day: 500.0 for day in DAYS}, index_id="TAIEX")
    if index_days:
        seed_index(settings, {day: 1000.0 for day in index_days})
    result = run_strategy(spec_of("breakout", UPDOWN, DAYS), settings)
    assert result["metrics"]["benchmark"] is None
    assert result["metrics"]["excess_annual_return_net"] is None
    assert result["equity"]["benchmark"] == [None] * 300
    assert result["conventions"]["benchmark"] == "unavailable"
    assert limitation(result, reason)
    assert schema_errors("api/backtest_result_v1", result) == []


def test_a_few_missing_benchmark_days_are_carried_forward(tmp_path):
    settings = seed(tmp_path, index=False)
    seed_index(settings, {day: 1000.0 + i for i, day in enumerate(DAYS) if i != 150})
    result = run_strategy(spec_of("breakout", UPDOWN, DAYS), settings)
    assert result["equity"]["benchmark"][150] is None
    assert result["metrics"]["benchmark"]["total_return"] == pytest.approx(299 / 1000.0)
    assert limitation(result, "缺 1 個")


def test_history_before_start_warms_up_and_carries_state(tmp_path):
    days = weekdays(date(2024, 1, 2), 8)
    settings = seed(tmp_path, days=days, close=[10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0])
    result = run_strategy(spec_of("ema_cross", {"fast": 2, "slow": 3}, days[4:]), settings)
    assert result["period"]["start"] == days[4].isoformat()
    assert result["trades"][0]["entry_date"] == days[4].isoformat()


def test_data_after_the_end_date_is_not_used(tmp_path):
    close = wave(300)
    spec = spec_of("rsi_band", {"n": 4, "buy_below": 40, "sell_above": 60}, DAYS[:200])
    original = run_strategy(spec, seed(tmp_path / "a", close=close))
    altered = close[:200] + [c * 3 for c in close[200:]]
    changed = run_strategy(spec, seed(tmp_path / "b", close=altered))
    assert original["equity"] == changed["equity"]
    assert original["trades"] == changed["trades"]
    assert original["data_version"] != changed["data_version"]


def test_changing_prices_after_t_keeps_earlier_positions(tmp_path):
    close = wave(300)
    spec = spec_of("ema_cross", {"fast": 3, "slow": 8}, DAYS)
    original = run_strategy(spec, seed(tmp_path / "a", close=close))
    altered = close[:150] + [c * 0.5 for c in close[150:]]
    changed = run_strategy(spec, seed(tmp_path / "b", close=altered))
    assert original["equity"]["net"][:150] == changed["equity"]["net"][:150]
    assert original["equity"]["net"] != changed["equity"]["net"]


@pytest.mark.parametrize(
    ("symbol", "start", "end", "message"),
    [
        ("9999", "2024-01-02", "2024-12-31", "沒有"),
        ("2330", "2030-01-02", "2030-12-31", "有成交價"),
        ("2330", "2024-01-02", "2024-01-02", "有成交價"),
        ("2330", "2007-01-02", "2024-12-31", "2008-01-01"),
    ],
)
def test_input_problems_have_readable_messages(tmp_path, symbol, start, end, message):
    settings = seed(tmp_path)
    spec = spec_of("breakout", UPDOWN, DAYS, symbol=symbol).model_copy(update={"start": start, "end": end})
    with pytest.raises(BacktestInputError, match=message):
        run_strategy(spec, settings)


def test_data_changing_during_the_read_is_detected(tmp_path, monkeypatch):
    settings = seed(tmp_path)
    from kstock.storage.parquet import ParquetStore

    versions = iter(f"2026-01-01+{i:08x}" for i in range(100))
    monkeypatch.setattr(ParquetStore, "data_version", lambda self: next(versions))
    with pytest.raises(BacktestInputError, match="更新中"):
        run_strategy(spec_of("breakout", UPDOWN, DAYS), settings)


def test_result_has_no_wall_clock_values(tmp_path):
    settings = seed(tmp_path)
    text = json.dumps(run_strategy(spec_of("breakout", UPDOWN, DAYS), settings), ensure_ascii=False)
    assert date.today().isoformat() not in text
    assert (date.today() - timedelta(days=1)).isoformat() not in text
    assert Path(settings.data_dir).as_posix() not in text


def test_unexplained_jump_and_pre_listing_rows_are_listed(tmp_path):
    """B8、B10：興櫃列不進序列；查無事件的跳動報酬為 0，兩者都寫在限制事項。"""
    days = weekdays(date(2024, 1, 2), 8)
    settings = make_settings(tmp_path)
    seed_daily(settings, "2330", days[3:], [50.4, 50.4, 240.5, 240.5, 252.525])
    seed_daily(settings, "2330", days[:3], [10.0, 30.0, 50.0], source="finmind")
    seed_index(settings, {day: 100.0 for day in weekdays(date(2023, 12, 1), 40)})
    # 2024-01-05 起是新上市，前 5 日不判定；用 ETF 以外的代碼且早已掛牌才會檢查
    seed_daily(settings, "1101", weekdays(date(2023, 12, 1), 40), [20.0] * 30 + [30.0] * 10)
    seed_instrument(settings, "2330", "電腦及週邊設備業")

    fresh = run_strategy(spec_of("breakout", {"entry_n": 1, "exit_n": 1}, days), settings)
    assert fresh["period"]["start"] == days[3].isoformat()
    assert any("已排除 3 列" in note for note in fresh["limitations"])
    assert not any("以 0 計。" in note for note in fresh["limitations"])

    listed = weekdays(date(2023, 12, 1), 40)
    result = run_strategy(spec_of("breakout", {"entry_n": 1, "exit_n": 1}, listed, symbol="1101"), settings)
    assert result["metrics"]["buy_and_hold"]["total_return"] == pytest.approx(-0.001425, abs=1e-12)
    assert [n for n in result["limitations"] if listed[30].isoformat() in n and "+50.0%" in n]
