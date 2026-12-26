"""單檔資金權重（V7）：`weight()`、`max_weight`、報告與錯誤訊息。"""

from __future__ import annotations

import csv
import json

import pytest
from cli_support import ALL, MOMENTUM, Kbt, entry_only, link_market, saved_market, schema_errors

RISK = """
    aim = Float(0.02, low=0.01, high=0.03, step=0.01)

    def weight(self, data):
        risk = ta.atr(data["high"], data["low"], data["close"], 5) / data["close"]
        return np.clip(self.aim / risk, 0.25, 3.0)
"""
ONES = '\n    def weight(self, data):\n        return np.ones(data["close"].shape)\n'


@pytest.fixture
def kbt(tmp_path, tmp_path_factory, capsys, monkeypatch) -> Kbt:
    return Kbt(tmp_path, link_market(saved_market(tmp_path_factory), tmp_path / "data"), capsys, monkeypatch)


def _saved(kbt: Kbt, *argv: str) -> tuple[dict, list[dict], str]:
    before = set(kbt.runs)
    done = kbt("run", *argv)
    assert done.code == 0, done.err
    (folder,) = set(kbt.runs) - before
    with (folder / "trades.csv").open(encoding="utf-8-sig") as file:
        return json.loads((folder / "result.json").read_text(encoding="utf-8")), list(csv.DictReader(file)), done.out


def test_weight_of_one_is_the_same_as_no_weight(kbt):
    kbt.write("plain", MOMENTUM)
    kbt.write("ones", MOMENTUM + ONES)
    (a, trades, out), (b, same, shown) = _saved(kbt, "plain"), _saved(kbt, "ones")
    assert trades and trades == same
    assert {**a, "spec_hash": ""} == {**b, "spec_hash": ""}, "逐位元相同"
    assert "，平均分配" in out and "平均的一份 × weight 的倍數，沒有設單檔上限" in shown


def test_weight_and_cap_decide_the_amount(kbt):
    kbt.write("risk", MOMENTUM + RISK, "max_weight = 0.3\n" + ALL)
    result, trades, out = _saved(kbt, "risk")
    assert schema_errors("api/backtest_result", result) == []
    equity = dict(zip(result["curve"]["date"], result["curve"]["equity"], strict=True))
    days = list(equity)
    shares = []
    for row in trades:  # 次日開盤成交；前一天的權益和成交當時差不到一天的漲跌
        before = equity[days[max(days.index(row["買進日"]) - 1, 0)]]
        shares.append(float(row["買進股數"]) * float(row["買進價"]) / before)
    assert max(shares) == pytest.approx(0.3, rel=0.05) and min(shares) < 0.2, "有的碰到上限，有的比平均的一份少"
    assert "單檔買進不超過權益的 30.0%" in out
    net = result["metrics"]["net"]
    assert max(shares) * 0.9 < net["max_position_weight"] <= 1.0
    assert f"單檔最高占權益 {net['max_position_weight']:.1%}（收盤市值，含買進後的漲跌）" in out and "平均持股比重" in out


def test_weight_cap_from_the_command_and_the_saved_folder(kbt):
    kbt.write("risk", MOMENTUM + RISK, "max_weight = 0.3\n" + ALL)
    first, trades, _ = _saved(kbt, "risk", "--max-weight", "0.1")
    folder = kbt.runs[0]
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    assert config["max_weight"] == 0.1 and first["metrics"]["net"]["max_position_weight"] < 0.2
    again, same, _ = _saved(kbt, str(folder))
    assert again == first and same == trades
    kbt.write("free", MOMENTUM + RISK)
    _saved(kbt, "free")
    assert "max_weight" not in json.loads((next(p for p in kbt.runs if "free" in p.name) / "config.json").read_text(encoding="utf-8"))
    shown = kbt("compare", *(p.name for p in kbt.runs)).out
    assert "每檔金額" in shown and "10.0%" in shown and "沒有設單檔上限" in shown
    assert "每檔金額：平均的一份 × weight 的倍數，單檔買進不超過權益的 30.0%" in kbt("check", "risk").out


def test_weight_without_a_value_is_not_bought(kbt):
    skip = '\n    def weight(self, data):\n        out = np.ones(data["close"].shape)\n        out[:, ::2] = np.nan\n        out[:, 1] = -1\n        return out\n'
    kbt.write("skip", MOMENTUM + skip)
    kbt.write("plain", MOMENTUM)
    _, trades, _ = _saved(kbt, "skip")
    _, every, _ = _saved(kbt, "plain")
    assert trades and {row["代碼"] for row in trades} < {row["代碼"] for row in every}


def test_weight_does_not_change_the_buy_and_hold_reference(kbt):
    kbt.write("plain", MOMENTUM)
    kbt.write("half", MOMENTUM + ONES.replace("np.ones(data[\"close\"].shape)", "np.full(data[\"close\"].shape, 0.5)"), "max_weight = 0.2\n" + ALL)
    held = [kbt("run", name, "--symbols", "1101", "--json", "--no-save").json()["result"]["metrics"]["buy_and_hold"] for name in ("plain", "half")]
    assert held[0] == held[1] and held[0]


@pytest.mark.parametrize(
    ("body", "config", "argv", "words"),
    [
        (MOMENTUM, "max_weight = 0.2\n" + ALL, [], ["config.toml 的 max_weight", "weight 方法"]),
        (MOMENTUM, ALL, ["--max-weight", "0.2"], ["--max-weight", "weight 方法"]),
        (MOMENTUM + ONES, "max_weight = 15\n" + ALL, [], ["max_weight", "小於或等於 1", "收到 15"]),
        (MOMENTUM + ONES, "max_weight = 0\n" + ALL, [], ["max_weight", "必須大於 0"]),
        (MOMENTUM + ONES.replace("np.ones", "np.nan * np.ones"), ALL, [], ["（weight）", "全部是 NaN", "一檔都不會買"]),
        (MOMENTUM + ONES.replace("np.ones(data[\"close\"].shape)", "data[\"close\"] > 0"), ALL, [], ["（weight）", "數字矩陣（倍數）"]),
        (entry_only("data['close'] > 0") + "\n    def scale_out(self, data):\n        return 1\n", ALL, [], ["不能用 scale_out", "分批"]),
        (entry_only("data['close'] > 0", "add = Float(0.5, low=0.1, high=0.9, step=0.1)"), ALL, [], ["不能用 add", "加碼"]),
        (entry_only("data['close'] > 0", "adjust_trade_position = True"), ALL, [], ["不能用 adjust_trade_position"]),
        (entry_only("data['close'] > 0", "max_weight = 0.2"), ALL, [], ["不能用 max_weight", "config.toml"]),
        (entry_only("data['close'] > 0", "weight = Float(0.5, low=0.1, high=0.9, step=0.1)"), ALL, [], ["參數不能叫 weight"]),
        (entry_only("data['close'] > 0", "weight = 0.5"), ALL, [], ["weight 必須是方法"]),
    ],
)
def test_weight_mistakes_are_explained(kbt, body, config, argv, words):
    kbt.write("bad", body, config)
    done = kbt("run", "bad", *argv)
    assert done.code == 2 and not done.out and not kbt.runs, done.err
    for word in words:
        assert word in done.err, done.err
