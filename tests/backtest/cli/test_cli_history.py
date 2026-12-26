"""`kbt history`／`show`／`compare`：只讀存檔。"""

from __future__ import annotations

import json

import pytest
from cli_support import MOMENTUM, Kbt, link_market, saved_market

from kstock.backtest.cli import store


@pytest.fixture
def kbt(tmp_path, tmp_path_factory, capsys, monkeypatch) -> Kbt:
    kbt = Kbt(tmp_path, link_market(saved_market(tmp_path_factory), tmp_path / "data"), capsys, monkeypatch)
    kbt.write("mom", MOMENTUM)
    return kbt


@pytest.fixture
def fixed_clock(monkeypatch):
    """每次存檔往後一秒，順序與編號才固定。"""
    ticks = iter(range(100))
    monkeypatch.setattr(store, "created_now", lambda: f"2026-12-25T10:00:{next(ticks):02d}+08:00")


def test_nothing_yet(kbt):
    done = kbt("history")
    assert done.code == 0 and "還沒有任何結果" in done.out
    assert kbt("show", "last").code == 2


def test_history_is_newest_first_and_filters_by_strategy(kbt, fixed_clock):
    kbt.write("other", MOMENTUM.replace("0.08", "0.05"))
    for command in (["run", "mom"], ["run", "other"], ["run", "mom", "--symbols", "top5"]):
        assert kbt(*command).code == 0
    out = kbt("history").out
    first, second, third = (out.index(f"20261225-10000{i}") for i in (2, 1, 0))
    assert first < second < third and "市值前 5 名" in out and "回測" in out
    only = kbt("history", "other").out
    assert "100001-other" in only and "-mom-" not in only
    assert kbt("history", "nothing").code == 0
    (kbt.settings.data_dir / "backtests" / ".tmp-20261225-100009-mom-aaaaaaaa-1").mkdir()  # 沒寫完的不算
    assert "100009" not in kbt("history").out


def test_show_repeats_the_report_and_lists_trades(kbt, fixed_clock):
    printed = kbt("run", "mom").out
    kbt("run", "mom", "--symbols", "1101", "1102")
    first, second = kbt.runs
    assert kbt("show", first.name[:15]).out.split("\n資料夾")[0].strip() == printed.split("\n已保存")[0].strip()
    assert second.name in kbt("show", "last").out
    for given, word in (("20261225", "請多打幾碼"), ("1999", "沒有編號開頭是")):
        done = kbt("show", given)
        assert done.code == 2 and word in done.err
    trades = kbt("show", first.name, "--trades").out
    result = json.loads((first / "result.json").read_text(encoding="utf-8"))
    assert f"{result['orders']['closed_trades'] + result['orders']['open_positions']:,} 筆" in trades
    symbol = result["symbols"][0]["symbol"]
    only = kbt("show", first.name, "--symbol", symbol).out.splitlines()
    rows = [line for line in only if line.strip().startswith(symbol)]
    assert rows and len(rows) < len(trades.splitlines())
    assert "沒有買過 9999" in kbt("show", "last", "--symbol", "9999").err


def test_compare_warns_about_every_difference_in_basis(kbt, fixed_clock):
    kbt("run", "mom")
    kbt("run", "mom", "--set", "days=5")
    kbt("run", "mom", "--symbols", "top5", "--start", "2020-06-01", "--slippage-bps", "10", "--capital", "500000")
    a, b, c = (run.name for run in kbt.runs)
    same = kbt("compare", a, b).out
    assert "不能直接比高低" not in same and "運氣" in same and "days=5" in same and "days=10" in same
    differ = kbt("compare", a, c).out
    assert "期間、股票範圍、成交方式、資金不同，績效的差距不完全來自策略" in differ
    config = json.loads((kbt.runs[1] / "config.json").read_text(encoding="utf-8"))
    del config["execution"]["price_limits"]  # 以前的結果沒有這個設定，等同沒有模擬
    (kbt.runs[1] / "config.json").write_text(json.dumps(config), encoding="utf-8")
    assert "成交方式" not in kbt("compare", a, b).out and "不模擬漲跌停" in kbt("show", b).out
    meta = json.loads((kbt.runs[1] / "run.json").read_text(encoding="utf-8"))
    (kbt.runs[1] / "run.json").write_text(json.dumps(meta | {"data_version": "2020-12-30+ffffffff"}), encoding="utf-8")
    assert "資料版本不同" in kbt("compare", a, b).out
    assert "兩份不同的結果" in kbt("compare", a, a).err and "兩份不同的結果" in kbt("compare", a).err


def test_same_second_gets_a_running_number(kbt, monkeypatch):
    monkeypatch.setattr(store, "created_now", lambda: "2026-12-25T10:00:00+08:00")
    for _ in range(11):
        store.save(kbt.settings, "20261225-100000-mom-0123abcd", {"run.json": json.dumps({"strategy": "mom"})})
    names = [run.id for run in store.history(kbt.settings)]
    assert names[0].endswith("-11") and names[1].endswith("-10") and names[-1] == "20261225-100000-mom-0123abcd"
    assert store.find(kbt.settings, "20261225-100000-mom-0123abcd").id == names[-1]  # 完整編號優先於開頭相符
