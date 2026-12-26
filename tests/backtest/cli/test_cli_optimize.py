"""`kbt optimize`：與服務相同（V1）、可重現（V3）、中斷（V6）、搜尋範圍的規則、保留期次數。"""

from __future__ import annotations

import json
import os
import signal

import pytest
from cli_support import TWINS, Kbt, link_market, market, noise, schema_errors, seed_market, through_the_service, weekdays

from kstock.backtest.cli import optimize
from kstock.config.settings import Settings

_MARKET: dict[str, Settings] = {}
DAYS = weekdays(1300)  # 約 5 年：1 年保留期，其餘切得出滾動驗證
PERIOD = {"start": DAYS[0].isoformat(), "end": DAYS[-1].isoformat()}
SYMBOLS = ["1101", "1102", "1103", "1104"]
CONFIG = f"""
max_positions = 2
[stocks]
symbols = {json.dumps(SYMBOLS)}
[period]
start = {PERIOD["start"]}
[optimize]
holdout_years = 1
train_years = 2
min_trades = 5
"""
GRID = """
class Grid(Strategy):
    fast = Int(5, low=3, high=9, step=2)
    slow = Int(20, low=10, high=30, step=10)

    def entry(self, data):
        return ta.mean(data["close"], self.fast) > ta.mean(data["close"], self.slow)
"""


@pytest.fixture
def kbt(tmp_path, tmp_path_factory, capsys, monkeypatch) -> Kbt:
    if "one" not in _MARKET:
        settings = Settings(data_dir=tmp_path_factory.mktemp("cli-optimize") / "data")
        seed_market(settings, market(DAYS, noise, symbols=4, seed=7))
        _MARKET["one"] = settings
    return Kbt(tmp_path, link_market(_MARKET["one"], tmp_path / "data"), capsys, monkeypatch)


# ---------------------------------------------------------------- V1、V3


@pytest.mark.parametrize("name", list(TWINS))
def test_same_numbers_as_the_service(kbt, name):
    body, expected = TWINS[name]
    if name == "always":  # 沒有參數：改搜尋出場設定
        body = body.replace("class Twin(Strategy):", "class Twin(Strategy):\n            reentry = 'immediate'\n            take_profit = Float(0.1, low=0.05, high=0.2, step=0.05)")
        expected, exits = {"take_profit": [0.05, 0.1, 0.15, 0.2]}, [{"block": "signal_off"}, {"block": "take_profit", "params": {"pct": 0.1}}]
    else:
        exits = [{"block": "signal_off"}]
    kbt.write(name, body, CONFIG)
    mine = kbt("optimize", name, "--json", "--params", *expected).json()
    result = mine["result"]
    assert schema_errors("api/optimize_result", result) == []
    names = mine["run"]["axes"]
    assert {names[axis["path"]]: axis["values"] for axis in result["axes"]} == expected
    theirs, _ = through_the_service(kbt.settings, "optimization", {
        "schema_version": 1,
        "base": {
            "schema_version": 2, "universe": {"block": "symbols", "params": {"symbols": SYMBOLS}}, "period": PERIOD,
            "entry": {"block": name, "params": mine["config"]["params"]}, "exits": exits, "portfolio": {"max_positions": 2, "reentry": mine["config"]["exits"]["reentry"]},
        },
        "space": [{"path": axis["path"], "values": axis["values"]} for axis in result["axes"]],
        "max_trials": 5000, "constraints": {"min_trades": 5}, "validation": {"holdout_years": 1, "train_years": 2},
    })
    same = ("trials", "periods", "planned", "completed", "invalid", "walk_forward", "deflated_sharpe", "stability", "holdout_views", "limitations")
    assert {k: result[k] for k in same} == {k: theirs[k] for k in same}
    ours, other = result["best"], theirs["best"]
    assert (ours is None) == (other is None) and len(result["trials"]) > 1
    if ours:
        keep = ("params", "in_sample", "holdout", "holdout_benchmark")
        assert {k: ours[k] for k in keep} == {k: other[k] for k in keep}


def test_threads_and_rerun_do_not_change_the_result(kbt):
    folder = kbt.write("grid", GRID, CONFIG)
    assert kbt("optimize", "grid", "--workers", "1").code == 0
    (first,) = kbt.runs
    (folder / "strategy.py").unlink()
    assert kbt("optimize", str(first), "--workers", "8").code == 0
    second = next(run for run in kbt.runs if run != first)
    for name in ("result.json", "config.json"):
        assert (second / name).read_bytes() == (first / name).read_bytes()
    assert {p.name for p in first.iterdir()} == {"run.json", "strategy.py", "config.json", "result.json", "report.md"}
    assert "沒有交易明細" in kbt("show", first.name, "--trades").err


# ---------------------------------------------------------------- 輸出


def test_out_of_sample_comes_first_and_the_file_is_not_touched(kbt):
    folder = kbt.write("grid", GRID, CONFIG)
    before = (folder / "config.toml").read_bytes()
    out = kbt("optimize", "grid").out
    assert out.index("樣本外績效（主結論") < out.index("最佳參數") < out.index("樣本內（只供對照") < out.index("前 10 組")
    assert "不會自動改檔" in out and "[params]" in out and (folder / "config.toml").read_bytes() == before
    result = json.loads((kbt.runs[0] / "result.json").read_text(encoding="utf-8"))
    assert all(note in out for note in result["limitations"])
    assert kbt("show", "last").out.split("\n資料夾")[0].strip() == out.split("\n已保存")[0].strip()
    history = kbt("history").out
    holdout = result["best"]["holdout"]["annual_return"]
    assert "最佳化" in history and f"{holdout:+.1%}" in history


def test_no_eligible_combination_is_said_plainly(kbt):
    kbt.write("grid", GRID, CONFIG.replace("min_trades = 5", "min_trades = 9999"))
    done = kbt("optimize", "grid")
    assert done.code == 0 and "沒有任何一組符合條件" in done.out and "[params]" not in done.out
    assert "—" in kbt("history").out


def test_holdout_views_count_earlier_looks(kbt):
    kbt.write("grid", GRID, CONFIG)
    views = lambda *argv: kbt("optimize", "grid", "--json", *argv).json()["result"]["holdout_views"]  # noqa: E731
    assert views() == 1
    assert views() == 1  # 同樣的設定與資料，看到的是同一份結果
    assert views("--params", "fast") == 2
    assert views("--params", "slow", "--no-save") == 3
    assert views("--params", "slow", "--symbols", "1101") == 1  # 宇宙不同
    assert views("--params", "slow") == 3
    kbt.write("grid", GRID, CONFIG.replace("holdout_years = 1", "holdout_years = 0"))
    assert views() == 0


# ---------------------------------------------------------------- 搜尋哪些參數

MIXED = """
class Mixed(Strategy):
    stop_loss = Float(0.1, low=0.05, high=0.15, step=0.05)
    take_profit = 0.3
    both = Int(5, low=3, high=7)
    low_n = Int(5, low=3, high=7)
    high_n = Int(20, low=10, high=30, step=10)
    how = Choice("mean", ["mean", "ema"])
    ordered = [("low_n", "high_n")]

    def entry(self, data):
        line = ta.mean if self.how == "mean" else ta.ema
        return data["close"] > line(data["close"], self.both + self.low_n)

    def exit(self, data):
        return data["close"] < ta.mean(data["close"], self.both + self.high_n)
"""


def test_what_cannot_be_searched_is_explained(kbt):
    kbt.write("mixed", MIXED.replace("ordered =", "unused = Int(5, low=3, high=7)\n    ordered ="), CONFIG)
    picked = ("--params", "stop_loss", "how")
    notes = "".join(kbt("optimize", "mixed", "--json").json()["run"]["notes"])
    assert "沒有搜尋 unused（固定為 5）：策略程式沒有用到" in notes
    for name, word in (("unused", "策略程式沒有用到"), ("take_profit", "不能搜尋 take_profit"), ("hwo", "是不是 how")):
        failed = kbt("optimize", "mixed", "--params", name)
        assert failed.code == 2 and word in failed.err
    fixed = kbt("optimize", "mixed", "--json", "--params", "stop_loss", "--set", "how=ema").json()
    assert set(fixed["run"]["axes"].values()) == {"stop_loss"} and fixed["config"]["params"]["how"] == "ema"
    assert "已經用 --set 固定" in kbt("optimize", "mixed", *picked, "--set", "how=ema").err
    off = kbt("optimize", "mixed", "--json", "--set", "stop_loss=false").json()  # 停用的出場設定不搜尋
    assert set(off["run"]["axes"].values()) == {"both", "low_n", "high_n", "how"}


SHARED = """
class Shared(Strategy):
    n = Int(10, low=5, high=20, step=5)
    fast = Int(5, low=5, high=15, step=5)
    slow = Int(20, low=10, high=20, step=10)
    ordered = [("fast", "slow")]

    def entry(self, data):
        return (data["close"] > ta.mean(data["close"], self.n)) & (data["close"] > ta.mean(data["close"], self.fast))

    def exit(self, data):
        return (data["close"] < ta.lowest(ta.lag(data["close"], 1), self.n)) | (data["close"] < 0.97 * ta.mean(data["close"], self.slow))

    def rank(self, data):
        return data["close"] / ta.lag(data["close"], self.n)
"""


def test_a_parameter_shared_by_methods_is_searched_once(kbt):
    """V4：每一組的指標與 `kbt run --set` 相同；共用參數只算一個維度；跨方法順序相反的組合不執行。"""
    kbt.write("shared", SHARED, CONFIG)
    done = kbt("optimize", "shared", "--json").json()
    result, names = done["result"], done["run"]["axes"]
    assert sorted(names.values()) == ["fast", "n", "slow"] and result["planned"] == 4 * 3 * 2
    assert result["invalid"] == 4 * 2, "(10, 10)、(15, 10) 不執行"
    tried = [{names[path]: value for path, value in trial["params"].items()} for trial in result["trials"]]
    assert len(tried) == 16 and all(t["fast"] < t["slow"] for t in tried)
    period = result["periods"]["search"]
    for trial, values in zip(result["trials"], tried, strict=True):
        sets = [part for name, value in values.items() for part in ("--set", f"{name}={value}")]
        alone = kbt("run", "shared", "--json", "--no-save", "--start", period["start"], "--end", period["end"], *sets).json()["result"]
        found = {**alone["metrics"]["net"], **alone["orders"]}
        assert {name: found[name] for name in trial["metrics"]} == trial["metrics"], values
    only = kbt("optimize", "shared", "--json", "--params", "fast", "--set", "slow=10").json()["result"]
    assert (only["planned"], only["invalid"]) == (3, 2), "另一個參數固定時也要守住順序"


def test_exits_and_their_second_parameter_can_be_searched(kbt):
    """同一個出場的兩個設定各是一個維度；每一組與 `kbt run --set` 相同，結果可以貼回 [exits]。"""
    body = GRID.replace("class Grid(Strategy):", """class Grid(Strategy):
    reentry = "immediate"
    max_hold = 60
    stale_exit = Int(5, low=5, high=15, step=5)
    stale_exit_gain = Float(0.05, low=0.02, high=0.08, step=0.03)
    breakeven = Float(0.05, low=0.03, high=0.05, step=0.02)""")
    kbt.write("grid", body, CONFIG)
    done = kbt("optimize", "grid", "--json", "--params", "stale_exit", "stale_exit_gain", "breakeven").json()
    result, names = done["result"], done["run"]["axes"]
    assert set(names.values()) == {"stale_exit", "stale_exit_gain", "breakeven"} and result["planned"] == 3 * 3 * 2
    period = result["periods"]["search"]
    for trial in result["trials"][::6]:
        sets = [part for path, value in trial["params"].items() for part in ("--set", f"{names[path]}={value}")]
        alone = kbt("run", "grid", "--json", "--no-save", "--start", period["start"], "--end", period["end"], *sets).json()["result"]
        found = {**alone["metrics"]["net"], **alone["orders"]}
        assert {name: found[name] for name in trial["metrics"]} == trial["metrics"]
    shown = kbt("optimize", "grid", "--params", "stale_exit_gain").out
    assert "抱滿 5 個交易日、最高漲幅不到 （搜尋中），回到保本線就賣" in shown and "[exits]\n" in shown.replace("  ", "") and "stale_exit_gain = " in shown


def test_weight_parameters_can_be_searched(kbt):
    body = GRID + """
    aim = Float(0.02, low=0.01, high=0.03, step=0.01)

    def weight(self, data):
        return np.clip(self.aim * data["close"] / ta.atr(data["high"], data["low"], data["close"], 20), 0.25, 3.0)
"""
    kbt.write("risk", body, "max_weight = 0.6\n" + CONFIG)
    done = kbt("optimize", "risk", "--json", "--no-save", "--params", "aim").json()
    assert done["run"]["axes"] == {"weight.aim": "aim"} and done["config"]["max_weight"] == 0.6
    result, period = done["result"], done["result"]["periods"]["search"]
    assert len({trial["metrics"]["annual_return"] for trial in result["trials"]}) == 3
    for trial in result["trials"]:
        given = ("--start", period["start"], "--end", period["end"], "--set", f"aim={trial['params']['weight.aim']}")
        alone = kbt("run", "risk", "--json", "--no-save", *given).json()["result"]
        assert alone["metrics"]["net"]["annual_return"] == trial["metrics"]["annual_return"]


def test_every_option_is_checked_for_peeking(kbt):
    peek = 'line = ta.mean if self.how == "mean" else (lambda x, n: np.roll(x, -1, axis=0))'
    kbt.write("mixed", MIXED.replace('line = ta.mean if self.how == "mean" else ta.ema', peek), CONFIG)
    assert kbt("run", "mixed").code == 0  # 預設的選項沒有問題
    done = kbt("optimize", "mixed")
    assert done.code == 2 and "偷看了未來" in done.err and len(kbt.runs) == 1


def test_the_best_combination_is_checked_for_peeking(kbt):
    """數值參數只有某些值才偷看：回報之前要擋下來。"""
    body = GRID.replace("class Grid(Strategy):", "class Grid(Strategy):\n    skip = Int(0, low=0, high=1)").replace(
        'return ta.mean(data["close"], self.fast) > ta.mean(data["close"], self.slow)',
        'return np.roll(data["close"], -5, axis=0) > data["close"] if self.skip else ta.mean(data["close"], self.fast) > ta.mean(data["close"], self.slow)',
    )
    kbt.write("grid", body, CONFIG)
    assert kbt("run", "grid", "--no-save").code == 0
    done = kbt("optimize", "grid", "--params", "skip")
    assert done.code == 2 and "偷看了未來" in done.err and kbt.runs == []


def test_large_searches_are_sampled(kbt):
    kbt.write("grid", GRID, CONFIG + "max_trials = 6\nseed = 3\n")
    done = kbt("optimize", "grid", "--json").json()
    assert done["result"]["planned"] == 6 and done["run"]["method"] == "random"
    assert any("隨機搜尋：12 組裡抽了 6 組" in note for note in done["result"]["limitations"])


@pytest.mark.parametrize(
    ("body", "config", "argv", "words"),
    [
        (GRID, CONFIG + 'objective = "x"\n', [], ["[optimize] objective", "sharpe"]),
        (GRID, CONFIG + "max_trials = 9000\n", [], ["[optimize] max_trials", "小於或等於 5000"]),
        (GRID, CONFIG.replace("min_trades = 5", "min_trades = -1"), [], ["[optimize] min_trades"]),
        (GRID, CONFIG.replace("holdout_years = 1", "holdout_years = 6"), [], ["[optimize] holdout_years", "不到 1 年"]),
        (GRID, CONFIG + 'params = "fast"\n', [], ["[optimize] params", "清單"]),
        (GRID, CONFIG + 'param = ["fast"]\n', [], ["[optimize] 沒有 param", "是不是 params"]),
        (GRID.replace("step=2", "step=1").replace("high=9", "high=900"), CONFIG, [], ["fast 有 898 個候選值", "加大 step"]),
        (TWINS["always"][0], CONFIG, [], ["沒有可以搜尋的參數", "Int、Float 或 Choice"]),
        (
            "class Many(Strategy):\n" + "".join(f"    p{i} = Int(1, low=1, high=2)\n" for i in range(7))
            + "    def entry(self, data):\n        return data['close'] > " + " + ".join(f"self.p{i}" for i in range(7)),
            CONFIG, [], ["最多搜尋 6 個參數，現在有 7 個", "--params"],
        ),
    ],
)
def test_mistakes(kbt, body, config, argv, words):
    kbt.write("s", body, config)
    done = kbt("optimize", "s", *argv)
    assert done.code == 2, done.err
    assert all(word in done.err for word in words), done.err
    assert "Traceback" not in done.err and kbt.runs == []


# ---------------------------------------------------------------- V6 中斷


def interrupt_at(monkeypatch, count: int, times: int = 1) -> None:
    """完成 `count` 組時，對自己送真的 SIGINT。"""
    real = optimize._progress

    def patched(say, stop):
        show, sent = real(say, stop), []

        def step(done, total, label):
            show(done, total, label)
            if total and done >= count and len(sent) < times:
                sent.append(done)
                os.kill(os.getpid(), signal.SIGINT)

        return step

    monkeypatch.setattr(optimize, "_progress", patched)


def test_ctrl_c_keeps_what_is_done(kbt, monkeypatch):
    kbt.write("grid", GRID.replace("step=2", "step=1").replace("step=10", "step=1"), CONFIG)
    before = signal.getsignal(signal.SIGINT)
    interrupt_at(monkeypatch, 20)
    done = kbt("optimize", "grid", "--workers", "2")
    assert done.code == 130 and "整理已完成的組合" in done.err and signal.getsignal(signal.SIGINT) is before
    (folder,) = kbt.runs
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    assert result["partial"] and 20 <= result["completed"] < result["planned"] == 147
    assert "中途停止" in done.out and "未跑完" in kbt("history").out
    assert kbt("compare", folder.name, folder.name).code == 2


def test_ctrl_c_before_anything_is_done_or_twice_saves_nothing(kbt, monkeypatch):
    kbt.write("grid", GRID, CONFIG)
    with monkeypatch.context() as patch:
        interrupt_at(patch, 0)
        done = kbt("optimize", "grid")
        assert done.code == 130 and kbt.runs == [] and "沒有保存" in done.err
    interrupt_at(monkeypatch, 2, times=2)
    done = kbt("optimize", "grid")
    assert done.code == 130 and kbt.runs == []
