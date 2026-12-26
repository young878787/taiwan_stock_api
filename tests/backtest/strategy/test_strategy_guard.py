"""轉成積木與回測前的檢查：V5 偷看未來、V5b 名單。"""

from __future__ import annotations

import json
import threading
from dataclasses import replace

import numpy as np
import pytest
from strategy_support import ALL, CONTRACTS, DAYS, TWINS, entry_only, inspected, loaded, make_settings, seed_everything, seed_market, sessions

from kstock.backtest.blocks.base import REGISTRY
from kstock.backtest.blocks.evaluate import Evaluator, compute
from kstock.backtest.panel import View, load_panel
from kstock.backtest.strategy import ta
from kstock.backtest.strategy.convert import Converted
from kstock.backtest.strategy.errors import StrategyProblem
from kstock.backtest.strategy.guard import truncated
from kstock.storage.parquet import ParquetStore
from kstock.universe.market_cap import membership

COSTS = json.loads((CONTRACTS / "cost_schedule.json").read_text(encoding="utf-8"))["entries"]
TOP = {"block": "mcap_top", "params": {"n": 5}}
_BUILT: dict[str, object] = {}  # 資料庫每個測試一個，所以只建一次，之後共用面板


@pytest.fixture
def evaluator(tmp_path_factory):
    if "one" not in _BUILT:
        settings = make_settings(tmp_path_factory.mktemp("market"))
        seed_everything(settings)
        _BUILT.update(one=Evaluator(load_panel(settings), COSTS), store=ParquetStore(settings_=settings))
    return _BUILT["one"]


def within(seconds: float, work):
    """在期限內做完；卡住（死結）就失敗，不會讓整個測試停在這裡。"""
    box: dict = {}

    def run():
        try:
            box["value"] = work()
        except Exception as exc:  # noqa: BLE001  帶回主執行緒
            box["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), "超過期限，可能是死結"
    if "error" in box:
        raise box["error"]
    return box["value"]


# ---------------------------------------------------------------- 轉成積木


@pytest.mark.parametrize("name", list(TWINS))
def test_signals_equal_the_built_in_block(evaluator, tmp_path, name):
    definition = loaded(tmp_path, TWINS[name][0])
    converted, _ = inspected(definition, evaluator)
    values = {key: param.default for key, param in definition.params.items()}
    mine = compute(converted.block("entry"), View(evaluator.panel), values)
    np.testing.assert_array_equal(mine, compute(REGISTRY[name], View(evaluator.panel), values))
    assert mine.any()


def test_registration_is_undone(evaluator, tmp_path):
    before = set(REGISTRY)
    converted = Converted(loaded(tmp_path, TWINS["always"][0]), ALL)
    converted.register()
    assert set(REGISTRY) - before == {converted.block_id("entry")}
    converted.unregister()
    assert set(REGISTRY) == before


@pytest.mark.parametrize(
    ("body", "word"),
    [
        (entry_only("data['price'] > 1"), "第 9 行（entry）：沒有「price」這個欄位"),
        (entry_only("data['close'] > undefined"), "第 9 行（entry）：NameError"),
        (entry_only("data['close']"), "要回傳布林矩陣"),
        (entry_only("(data['close'] > 1)[1:]"), "形狀是"),
        (entry_only("None"), "收到 NoneType"),
        (entry_only("ta.lag(data['close'], -1) > 1"), "第 9 行（entry）：ValueError: 天數必須是 1 以上"),
        (entry_only("ta.mean(5, 3) > 1"), "日期 × 股票"),
        (entry_only("setattr(self, 'x', 1)"), "不能在 self 上存資料"),
        (entry_only("data['close'].fill(1)"), "read-only"),
        (entry_only("data['close'] > 1") + "\n    def rank(self, data):\n        return data['close'] > 1\n", "數字矩陣"),
    ],
)
def test_bad_code_is_reported_at_its_own_line(evaluator, tmp_path, body, word):
    with pytest.raises(StrategyProblem, match="strategy.py") as caught:
        inspected(loaded(tmp_path, body), evaluator)
    assert word in str(caught.value)


def test_a_field_that_appears_later_stops_the_run(evaluator, tmp_path):
    body = entry_only("data['volume' if self.n > 5 else 'close'] > 0", "n = Int(5, low=1, high=9)")
    converted, found = inspected(loaded(tmp_path, body), evaluator)
    assert found.fields == {"entry": ["close"]}
    converted.seal(found.fields)
    compute(converted.block("entry"), View(evaluator.panel), {"n": 5})
    with pytest.raises(StrategyProblem, match="檢查時沒有出現的欄位「volume」"):
        compute(converted.block("entry"), View(evaluator.panel), {"n": 6})


def test_infinite_scores_never_rank_first(evaluator, tmp_path):
    body = entry_only("data['close'] > 1") + "\n    def rank(self, data):\n        return data['close'] / 0.0\n"
    converted, _ = inspected(loaded(tmp_path, body), evaluator)
    assert np.isnan(compute(converted.block("rank"), View(evaluator.panel), {"order": "high"})).all()


def test_entry_and_exit_on_the_same_day_is_pointed_out(evaluator, tmp_path):
    body = entry_only("data['close'] > 1") + "\n    def exit(self, data):\n        return data['close'] > {}\n"
    _, clash = inspected(loaded(tmp_path / "a", body.format(1)), evaluator)
    _, clean = inspected(loaded(tmp_path / "b", body.format(1e9)), evaluator)
    assert len(clash.notes) == 1 and "同時成立" in clash.notes[0] and clean.notes == []


# ---------------------------------------------------------------- V5 偷看未來

PEEKS = {
    "讀隔天收盤": entry_only("np.roll(data['close'], -1, axis=0) > data['close']"),
    "全期平均標準化": entry_only("data['close'] > np.nanmean(data['close'], axis=0)"),
    "週線讀下一週收盤": entry_only("np.roll(data['close'], -1, axis=0) > data['close']", "timeframe = '1w'"),
    "出場讀隔天": entry_only("data['close'] > 1") + "\n    def exit(self, data):\n        return np.roll(data['low'], -1, axis=0) < data['close'] * 0.98\n",
    "讀隔天的大盤": entry_only("np.roll(data.market, -1, axis=0) > data.market"),
    "同產業全期平均": entry_only("data['close'] > np.nanmean(ta.group_mean(data['close'], data.industry, data.members), axis=0)"),
    "ATR 讀隔天": entry_only("data['close'] > 1") + "\n    def exit(self, data):\n        return np.roll(ta.atr(data['high'], data['low'], data['close'], 5), -1, axis=0) > data['close'] * 0.03\n",
    "權重讀隔天": entry_only("data['close'] > 1") + "\n    def weight(self, data):\n        return np.roll(data['close'], -1, axis=0) / data['close']\n",
    "排名讀隔天": entry_only("data['close'] > 1") + "\n    def rank(self, data):\n        return np.roll(data['close'], -1, axis=0) / data['close']\n",
}


@pytest.mark.parametrize("universe", [ALL, TOP, {"block": "symbols", "params": {"symbols": ["1101"]}}], ids=["all", "top", "single"])
@pytest.mark.parametrize("name", list(PEEKS))
def test_reading_the_future_is_rejected_with_a_date(evaluator, tmp_path, name, universe):
    with pytest.raises(StrategyProblem, match=r"偷看了未來的資料：\w{4} 在 20\d\d-\d\d-\d\d"):
        inspected(loaded(tmp_path, PEEKS[name]), evaluator, universe)


HONEST = """
class S(Strategy):
    timeframe = "{timeframe}"
    n = Int(5, low=2, high=20)

    def entry(self, data):
        strong = ta.cross_rank(data["close"] / ta.lag(data["close"], self.n), data.members) <= 3
        return strong & (data["volume"] > 0.5 * ta.mean(data["volume"], self.n)) & (data["foreign_net"] > ta.cross_mean(data["foreign_net"], data.members))

    def exit(self, data):
        return data["margin_balance"] > ta.highest(ta.lag(data["margin_balance"], 1), 10)

    def rank(self, data):
        return ta.total(data["trust_net"], self.n) / data["market_cap"]
"""


@pytest.mark.parametrize("timeframe", ["1d", "1w", "1mo"])
@pytest.mark.parametrize("universe", [ALL, TOP], ids=["all", "top"])
def test_honest_strategies_pass_without_hanging(evaluator, tmp_path, timeframe, universe):
    """讀成交量、法人、融資與市值：截斷用的面板不能沿用原面板的鎖，否則會停在這裡。"""
    evaluator.panel._extra.clear()  # 逼它在檢查途中才讀這些欄位
    _, found = within(60, lambda: inspected(loaded(tmp_path, HONEST.format(timeframe=timeframe)), evaluator, universe))
    assert found.fields["entry"] == ["close", "volume", "foreign_net"]
    assert found.fields["rank"] == ["trust_net", "market_cap"]


@pytest.mark.parametrize("timeframe", ["1d", "1w"])
def test_atr_passes_the_peeking_check(evaluator, tmp_path, timeframe):
    body = entry_only("data['close'] > ta.lag(data['close'], 1) + 0.2 * ta.atr(data['high'], data['low'], data['close'], 5)", f"timeframe = '{timeframe}'")
    _, found = inspected(loaded(tmp_path, body), evaluator)
    assert set(found.fields["entry"]) == {"close", "high", "low"}


# ---------------------------------------------------------------- 大盤與產業

GROUPED = """
class S(Strategy):
    timeframe = "{timeframe}"

    def entry(self, data):
        up = data.market > ta.mean(data.market, 5)
        return up & (data["close"] >= ta.group_mean(data["close"], data.industry, data.members)) & data.members

    def rank(self, data):
        return -ta.group_rank(data["close"], data.industry, data.members)
"""


@pytest.mark.parametrize("timeframe", ["1d", "1w", "1mo"])
def test_market_and_industry_pass_the_peeking_check(evaluator, tmp_path, timeframe):
    converted, found = inspected(loaded(tmp_path, GROUPED.format(timeframe=timeframe)), evaluator, TOP)
    assert found.fields == {"entry": ["close", "market", "industry"], "rank": ["close", "industry"]}
    converted.seal(found.fields)
    assert converted.block("entry").available == "close", "盤後定價撮合時大盤已收盤，可以用"


@pytest.mark.parametrize("timeframe", ["1d", "1w"])
def test_market_is_the_index_on_every_column(evaluator, tmp_path, timeframe):
    seen = {}
    converted = Converted(loaded(tmp_path, entry_only("data['close'] > 0", f"timeframe = '{timeframe}'")), ALL)
    view = View(evaluator.panel, np.array([0, 3, 5]), timeframe)

    def look(data):
        seen.update(market=data.market, industry=data.industry, close=data["close"])
        return data["close"] > 0

    converted.definition.cls.entry = lambda self, data: look(data)
    compute(converted.block("entry"), view, {})
    line = evaluator.panel.benchmark[view.signal_rows]
    assert seen["market"].shape == seen["close"].shape and np.isfinite(line).any()
    for column in seen["market"].T:
        np.testing.assert_array_equal(column, line)
    assert seen["industry"].tolist() == [evaluator.panel.industries[c] for c in (0, 3, 5)]
    for given in seen.values():
        with pytest.raises(ValueError, match="read-only"):
            given[0] = given[1]


@pytest.mark.parametrize("name", ["market", "industry"])
def test_market_and_industry_are_not_read_like_columns(evaluator, tmp_path, name):
    with pytest.raises(StrategyProblem, match=f"{name} 要寫成 data.{name}"):
        inspected(loaded(tmp_path, entry_only(f"data['{name}'] > 0")), evaluator)


def test_group_mean_and_rank_stay_inside_the_group():
    x = np.array([[3.0, 1.0, 8.0, 9.0, 4.0], [2.0, 2.0, np.nan, 1.0, 7.0]])
    member = np.array([[True, True, True, False, True], [True, True, True, True, True]])
    groups = np.array(["甲", "甲", "乙", "乙", "丙"])
    np.testing.assert_array_equal(ta.group_mean(x, groups, member), [[2, 2, 8, 8, 4], [2, 2, 1, 1, 7]])
    np.testing.assert_array_equal(ta.group_rank(x, groups, member), [[1, 2, 1, np.nan, 1], [1, 2, np.nan, 1, 1]])
    with pytest.raises(TypeError, match=r"data\.industry"):
        ta.group_mean(x, x, member)


# ---------------------------------------------------------------- V5b 名單


def test_members_equal_the_market_cap_list_every_day(evaluator, tmp_path):
    converted = Converted(loaded(tmp_path, TWINS["always"][0]), TOP)
    member = converted.methods["entry"].members.on(evaluator.panel)
    panel = evaluator.panel
    ranked = membership(_BUILT["store"], panel.days[0], panel.days[-1], top_n=5)
    snapshots = sorted(ranked["snapshot_date"].unique())
    lists = {day: set(ranked.filter(ranked["snapshot_date"] == day)["symbol"]) for day in snapshots}
    checked = 0
    for t, day in enumerate(panel.days):
        before = [s for s in snapshots if s < day]
        want = lists[before[-1]] if before else set()
        assert {panel.symbols[c] for c in np.flatnonzero(member[t])} == want, day
        checked += bool(want)
    assert checked > DAYS / 2 and len({frozenset(v) for v in lists.values()}) > 1  # 名單真的會變


def test_the_data_a_strategy_sees_follows_the_list(evaluator, tmp_path):
    """週線的名單取該週最後一個交易日，和引擎決定能不能買的日子相同。"""
    for timeframe in ("1d", "1w"):
        body = entry_only("data.members & (data['close'] > 0)", f"timeframe = '{timeframe}'")
        converted, _ = inspected(loaded(tmp_path / timeframe, body), evaluator, TOP)
        universe = evaluator.universe(TOP, 0, DAYS - 1)
        view = View(evaluator.panel, universe.view.columns, timeframe)
        got = compute(converted.block("entry"), view, {})
        priced = ~np.isnan(view["close"])
        np.testing.assert_array_equal(got, universe.member[view.signal_rows] & priced)


def test_stocks_outside_the_list_do_not_change_the_signal(evaluator, tmp_path):
    """名單外的股票改值後重算：用 data.members 的結果不變，直接取全體平均的會變。"""
    panel = evaluator.panel
    universe = evaluator.universe(TOP, 0, DAYS - 1)
    member = np.zeros(panel.shape, dtype=bool)
    member[:, universe.columns] = universe.member
    changed = replace(panel, close=np.asfortranarray(np.where(member, panel.close, panel.close * 9)), _extra={}, _lock=threading.Lock())
    for expression, same in (
        ("data['close'] > ta.cross_mean(data['close'], data.members)", True),
        ("ta.cross_rank(data['close'], data.members) <= 2", True),
        ("data['close'] > np.nanmean(data['close'], axis=1, keepdims=True)", False),
    ):
        converted, _ = inspected(loaded(tmp_path / str(len(expression)), entry_only(expression)), evaluator, TOP)
        before, after = (compute(converted.block("entry"), View(p, universe.view.columns), {}) & universe.member for p in (panel, changed))
        assert np.array_equal(before, after) is same
        assert before.any()


def test_comparing_over_more_than_one_batch_uses_every_stock(tmp_path):
    """300 檔：引擎每 256 檔一批，橫向比較仍要一次看到全部。"""
    days = sessions(40)
    rng = np.random.default_rng(7)
    items = []
    for i in range(300):
        closes = np.round(50 * np.exp(np.cumsum(rng.normal(0, 0.02, len(days)))), 2)
        items.append({"symbol": f"{1101 + i}", "category": "stock", "events": [],
                      "rows": [[d.isoformat(), c, c, c, c, "twse"] for d, c in zip(days, closes.tolist(), strict=True)]})
    settings = make_settings(tmp_path)
    seed_market(settings, {"sessions": [d.isoformat() for d in days], "symbols": items})
    whole = Evaluator(load_panel(settings), COSTS)
    converted, _ = inspected(loaded(tmp_path / "s", entry_only("data['close'] > ta.cross_mean(data['close'], data.members)")), whole)
    got = compute(converted.block("entry"), View(whole.panel), {})
    close = whole.panel.close * whole.panel.factor
    np.testing.assert_array_equal(got, close > close.mean(axis=1, keepdims=True))
    batched = compute(replace(converted.block("entry"), across=False), View(whole.panel), {})
    assert not np.array_equal(got, batched)  # 證明這項測試分得出兩種算法


def test_cross_rank_and_mean():
    x = np.array([[3.0, 1.0, np.nan, 9.0], [2.0, 2.0, 5.0, 1.0]])
    member = np.array([[True, True, True, False], [True, True, False, True]])
    np.testing.assert_array_equal(ta.cross_rank(x, member), [[1, 2, np.nan, np.nan], [1, 2, np.nan, 3]])
    np.testing.assert_array_equal(ta.cross_mean(x, member), [[2.0] * 4, [5 / 3] * 4])


def test_truncated_panel_has_its_own_lock(evaluator):
    short = truncated(evaluator.panel, 50)
    assert short._lock is not evaluator.panel._lock and short.shape[0] == 50 == len(short.days)
    assert within(10, lambda: short.extra("volume")).shape[0] == 50
