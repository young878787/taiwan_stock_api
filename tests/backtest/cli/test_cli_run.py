"""`kbt run`／`check`／`status`：與網頁相同（V1）、不碰資料庫（V2）、可重現（V3）、錯誤訊息（V4）、寫檔中斷（V6）。"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from cli_support import ALL, MOMENTUM, TWINS, Kbt, entry_only, link_market, saved_market, schema_errors, through_the_service

from kstock.backtest.blocks.base import REGISTRY
from kstock.backtest.cli import commands, store
from kstock.backtest.worker.engine import Engine

@pytest.fixture
def kbt(tmp_path, tmp_path_factory, capsys, monkeypatch) -> Kbt:
    return Kbt(tmp_path, link_market(saved_market(tmp_path_factory), tmp_path / "data"), capsys, monkeypatch)


# ---------------------------------------------------------------- V1 與網頁相同


@pytest.mark.parametrize("name", list(TWINS))
def test_same_numbers_as_the_service(kbt, name):
    body = TWINS[name][0].replace("class Twin(Strategy):", "class Twin(Strategy):\n            take_profit = 0.15")
    if name == "always":
        body = body.replace("take_profit", "reentry = 'immediate'\n            take_profit")
    kbt.write(name, body, ALL + '[execution]\nslippage_bps = 5\nprice = "next_close"\n[cost]\ncommission_discount = 0.6\n')
    mine = kbt("run", name, "--json").json()
    params = mine["config"]["params"]
    theirs, trades = through_the_service(
        kbt.settings,
        "backtest",
        {
            "schema_version": 2, "universe": {"block": "all_common", "params": {}},
            "period": mine["config"]["period"], "entry": {"block": name, "params": params},
            "exits": [{"block": "signal_off"}, {"block": "take_profit", "params": {"pct": 0.15}}],
            "portfolio": {"max_positions": 4, "reentry": mine["config"]["exits"]["reentry"]}, "capital_twd": 10_000_000.0,
            "execution": {"price": "next_close", "slippage_bps": 5.0}, "cost": {"commission_discount": 0.6},
        },
    )
    same = ("curve", "metrics", "orders", "yearly", "monthly", "symbols", "exit_reasons", "costs_applied", "anomalies", "limitations", "data_version")
    assert {k: mine["result"][k] for k in same} == {k: theirs[k] for k in same}
    assert (Path(mine["path"]) / "trades.csv").read_text(encoding="utf-8-sig") == store.trades_csv(trades).replace("\r\n", "\n")
    assert len(trades["id"]) >= 5  # 不是兩邊都沒有交易


# ---------------------------------------------------------------- 存檔


def test_everything_needed_to_look_back_is_saved(kbt):
    kbt.write("mom", MOMENTUM)
    done = kbt("run", "mom")
    assert done.code == 0, done.err
    (folder,) = kbt.runs
    assert {p.name for p in folder.iterdir()} == {"run.json", "strategy.py", "config.json", "result.json", "trades.csv", "report.md"}
    assert (folder / "strategy.py").read_bytes() == (kbt.root / "strategy/mom/strategy.py").read_bytes()
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    assert schema_errors("api/backtest_result", result) == []
    meta = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert folder.name.endswith(result["spec_hash"][:8]) and "-mom-" in folder.name
    assert meta["command"] == "kbt run mom" and meta["git"] is None and meta["data_version"] == result["data_version"]
    assert meta["fields"] == {"entry": ["close", "volume"], "exit": ["close"], "rank": ["close"]}
    assert (folder / "trades.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    with (folder / "trades.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    assert sum(float(row["淨損益"]) for row in rows) == pytest.approx(result["metrics"]["net"]["net_profit_twd"], abs=0.01)
    # 每一條限制都要出現在終端機與 report.md
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert result["limitations"] and all(note in done.out and note in report for note in result["limitations"])
    assert "TAIEX" in done.out and done.out.index("口徑") < done.out.index("淨績效") < done.out.index("逐年")


def test_reading_the_industry_is_a_stated_limitation(kbt):
    grouped = MOMENTUM.replace('(data["volume"] > 0)', '(data["close"] >= ta.group_mean(data["close"], data.industry, data.members))')
    kbt.write("mom", MOMENTUM)
    kbt.write("grouped", grouped)
    said = [kbt("run", name, "--json", "--no-save").json() for name in ("mom", "grouped")]
    warned = [any("產業是今天的分類" in note for note in done["result"]["limitations"]) for done in said]
    assert warned == [False, True] and said[1]["run"]["fields"]["entry"] == ["close", "industry"]


def test_no_save_and_json_keep_stdout_clean(kbt):
    kbt.write("mom", MOMENTUM)
    done = kbt("run", "mom", "--no-save", "--json")
    assert done.json()["path"] is None and kbt.runs == [] and "讀取行情" in done.err


def test_rerun_from_the_saved_folder_gives_the_same_result(kbt):
    """V3：覆寫過的設定也記得；改掉原策略之後，仍然能由結果資料夾重現。"""
    folder = kbt.write("mom", MOMENTUM)
    assert kbt("run", "mom", "--set", "days=5", "--set", "stop_loss=0.05", "--symbols", "1101", "1102", "1103", "--end", "2020-11-30").code == 0
    (first,) = kbt.runs
    (folder / "strategy.py").write_text("x = 1", encoding="utf-8")
    done = kbt("run", str(first))
    assert done.code == 0, done.err
    again = next(p for p in kbt.runs if p != first)
    for name in ("result.json", "trades.csv", "config.json", "strategy.py"):
        assert (again / name).read_bytes() == (first / name).read_bytes()
    config = json.loads((first / "config.json").read_text(encoding="utf-8"))
    assert config["params"] == {"days": 5, "leave": 5} and config["exits"]["stop_loss"] == 0.05
    assert config["period"] == {"start": "2020-01-01", "end": "2020-11-30"} and "-mom-" in again.name


def test_order_of_overrides(kbt):
    """指令 ＞ config.toml ＞ strategy.py。"""
    kbt.write("mom", MOMENTUM, ALL + "[params]\ndays = 15\nleave = 7\n[exits]\nstop_loss = false\nmax_hold = 20\n")
    other = kbt.root / "other.toml"
    other.write_text(ALL.replace("10_000_000", "500_000"), encoding="utf-8")
    config = kbt("run", "mom", "--json", "--no-save", "--set", "leave=9").json()["config"]
    assert config["params"] == {"days": 15, "leave": 9}
    unused = dict.fromkeys(("stop_loss", "take_profit", "trailing_stop", "rank_out", "breakeven", "stale_exit", "profit_lock", "atr_stop", "atr_trail", "time_exit"), False)
    assert config["exits"] == {**unused, "max_hold": 20, "reentry": "after_reset"}  # 沒有用到的附屬參數不列
    config = kbt("run", "mom", "--json", "--no-save", "--config", str(other), "--slippage-bps", "3").json()["config"]
    assert config["params"] == {"days": 10, "leave": 5} and config["exits"]["stop_loss"] == 0.08
    assert config["capital_twd"] == 500_000 and config["execution"]["slippage_bps"] == 3
    assert config["period"]["end"] == "2020-12-29"  # 省略時到資料的最後一天


def test_built_in_exits_with_their_second_parameter(kbt):
    """附屬參數省略時用預設值；停用主設定時一起不用；報告寫出全部設定與賣出原因，存檔可以重跑。"""
    body = MOMENTUM.replace("stop_loss = 0.08", "stale_exit = 30\n    stale_exit_gain = 0.08\n    atr_stop = 2\n    breakeven = Float(0.05, low=0.02, high=0.1, step=0.01)")
    kbt.write("mom", body, ALL + "[exits]\natr_stop_days = 5\ntime_exit = 8\n")
    done = kbt("run", "mom", "--set", "stale_exit=false")
    assert done.code == 0, done.err
    exits = json.loads((kbt.runs[0] / "config.json").read_text(encoding="utf-8"))["exits"]
    used = {"atr_stop": 2.0, "atr_stop_days": 5, "breakeven": 0.05, "time_exit": 8, "time_exit_gain": 0.0}
    assert {name: value for name, value in exits.items() if value is not False and name != "reentry"} == used and exits["stale_exit"] is False
    for text in ("漲過 5.0% 後跌回保本線就賣", "跌破成本 − 2 × ATR（5 日）就賣", "抱滿 8 個交易日、獲利不到 0.0% 就賣", "ATR 停損", "時間停損"):
        assert text in done.out, text
    assert "回到保本線就賣" not in done.out
    assert kbt("run", str(kbt.runs[0])).code == 0
    first, again = kbt.runs
    assert (first / "result.json").read_bytes() == (again / "result.json").read_bytes()
    result = json.loads((first / "result.json").read_text(encoding="utf-8"))
    assert schema_errors("api/backtest_result", result) == []
    off = kbt("run", "mom", "--json", "--no-save", *(part for name in ("stale_exit", "atr_stop", "breakeven", "time_exit") for part in ("--set", f"{name}=false")))
    assert not any(value for name, value in off.json()["config"]["exits"].items() if name != "reentry")


def test_price_limits_from_the_file_or_the_command(kbt):
    """設定檔與指令都可以開關；報告寫明口徑，統計只在開啟時出現。"""
    kbt.write("mom", MOMENTUM, ALL + "[execution]\nprice_limits = true\n")
    on = kbt("run", "mom").out
    assert "模擬漲跌停" in on and "不模擬漲跌停" not in on and "因跌停而延後賣出" in on and "未考慮漲跌停" not in on
    off = kbt("run", "mom", "--price-limits", "off").out
    assert "不模擬漲跌停" in off and "因跌停而延後賣出" not in off and "未考慮漲跌停" in off
    assert kbt("run", "mom", "--price-limits", "on", "--json", "--no-save").json()["config"]["execution"]["price_limits"] is True
    assert "模擬漲跌停" in kbt("check", "mom").out
    compared = kbt("compare", *(run.name for run in kbt.runs)).out
    assert "成交方式不同" in compared and "不模擬漲跌停" in compared
    kbt.write("bad", MOMENTUM, ALL + "[execution]\nprice_limits = \"on\"\n")
    assert "[execution] price_limits" in kbt("run", "bad").err


@pytest.mark.parametrize(("symbols", "count"), [("top5", 5), ("liquid3", 3), ("all", 12)])
def test_named_lists_need_no_change_in_the_strategy(kbt, symbols, count):
    kbt.write("mom", MOMENTUM)
    done = kbt("run", "mom", "--symbols", symbols, "--json", "--no-save").json()
    assert done["result"]["universe"]["symbols"] >= count and done["config"]["stocks"]["symbols"] == symbols


def test_misleading_setups_are_pointed_out(kbt):
    kbt.write("s", entry_only("data['close'] > 0"), ALL)
    kbt.write("ranked", MOMENTUM, ALL)
    assert "沒有寫 rank" in kbt("run", "s", "--no-save").out  # 12 檔搶 4 個名額，依代碼買
    assert "沒有寫 rank" not in kbt("run", "ranked", "--no-save").out
    few = kbt("run", "s", "--no-save", "--symbols", "1101").out
    assert "最多只用到 25% 的資金" in few and "沒有寫 rank" not in few


def test_failed_write_leaves_nothing_behind(kbt, monkeypatch):
    kbt.write("mom", MOMENTUM)
    real = Path.write_bytes

    def broken(self, data):
        if self.name == "report.md":
            raise OSError("磁碟已滿")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", broken)
    done = kbt("run", "mom")
    assert done.code == 1 and "磁碟已滿" in done.err and kbt.runs == []


def test_interrupt_while_calculating(kbt, monkeypatch):
    kbt.write("mom", MOMENTUM)

    def interrupted(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(commands.Session, "backtest", interrupted)
    done = kbt("run", "mom")
    assert done.code == 130 and kbt.runs == [] and "中斷" in done.err


def test_registered_blocks_and_temporary_files_are_removed(kbt):
    before = set(REGISTRY)
    kbt.write("mom", MOMENTUM)
    kbt("run", "mom", "--no-save")
    kbt("run", "mom", "--no-save", "--start", "2030-01-01")
    assert set(REGISTRY) == before


# ---------------------------------------------------------------- 檢查


def test_check_reuses_a_passed_result_until_something_changes(kbt):
    folder = kbt.write("mom", MOMENTUM)
    first, second = kbt("check", "mom"), kbt("check", "mom")
    assert first.code == 0 and "沿用" not in first.out and "entry 用到的欄位：close、volume" in first.out
    assert "沿用先前的結果" in second.out and "偷看未來" not in second.err
    assert "沿用" not in kbt("check", "mom", "--set", "days=5").out
    (folder / "strategy.py").write_text((folder / "strategy.py").read_text(encoding="utf-8") + "\n# 改過\n", encoding="utf-8")
    assert "沿用" not in kbt("check", "mom").out
    assert kbt.runs == []


def test_a_strategy_that_peeks_is_not_run(kbt):
    kbt.write("bad", entry_only("np.roll(data['close'], -1, axis=0) > data['close']"))
    for command in ("check", "run", "run"):  # 沒有通過的不會被記成通過
        done = kbt(command, "bad")
        assert done.code == 2 and "偷看了未來" in done.err and "Traceback" not in done.err
    assert kbt.runs == []


def test_status_lists_the_tables(kbt):
    done = kbt("status")
    assert done.code == 0 and "2020-12-29" in done.out and "三大法人" in done.out and str(kbt.settings.normalized_dir) in done.out


# ---------------------------------------------------------------- V4 錯誤訊息

GOOD = entry_only("data['close'] > 0", "n = Int(5, low=1, high=9)")
STOCKS = '[stocks]\nsymbols = "all"\n'


@pytest.mark.parametrize(
    ("body", "config", "argv", "words"),
    [
        (GOOD, ALL, ["--config", "nope.toml"], ["找不到設定檔 nope.toml"]),
        (GOOD, "max_positions = \n", [], ["config.toml", "line 1"]),
        (GOOD, "max_position = 3\n" + STOCKS, [], ["config.toml", "沒有 max_position", "是不是 max_positions"]),
        (GOOD, STOCKS + "[execution]\nprise = 'x'\n", [], ["[execution] 沒有 prise", "是不是 price"]),
        (GOOD, 'symbols = "all"\n', [], ["symbols 要寫在 [stocks] 底下"]),
        (GOOD, "max_positions = 1\n", [], ["[stocks] symbols", "沒有填"]),
        (GOOD, "period = 3\n" + STOCKS, [], ["要寫成 [period] 表格"]),
        (GOOD, STOCKS + "[execution]\nprice = 'open'\n", [], ["[execution] price", "'next_open'", "收到 'open'"]),
        (GOOD, STOCKS + "[execution]\nlot = 10\n", [], ["[execution] lot", "收到 10"]),
        (GOOD, "max_positions = 0\n" + STOCKS, [], ["max_positions", "大於或等於 1"]),
        (GOOD, 'max_positions = "3"\n' + STOCKS, [], ["max_positions", "型別不正確"]),
        (GOOD, STOCKS + '[period]\nstart = "2020/01/01"\n', [], ["[period] start", "YYYY-MM-DD"]),
        (GOOD, STOCKS + '[period]\nstart = "2020-06-01"\nend = "2020-05-01"\n', [], ["2020-06-01～2020-05-01", "不足 2 天"]),
        (GOOD, STOCKS + "[period]\nstart = 2005-01-01\n", [], ["[period] start", "成本表自"]),
        (GOOD, ALL, ["--start", "2031-01-01", "--end", "2032-01-01"], ["資料涵蓋 2020-01-01"]),
        (GOOD, STOCKS + "[params]\nm = 3\n", [], ["[params]", "沒有 m 這個參數", "可用：n"]),
        (GOOD, STOCKS + "[params]\nn = 10\n", [], ["[params]", "n必須介於 1～9"]),
        (GOOD, ALL, ["--set", "n=10"], ["--set", "n必須介於 1～9，收到 10"]),
        (GOOD, ALL, ["--set", "n"], ["名稱=數值"]),
        (GOOD, STOCKS + "[exits]\nstop_loss = 1.5\n", [], ["[exits]", "stop_loss必須介於"]),
        (GOOD, STOCKS + "[exits]\nrank_out = 5\n", [], ["rank_out", "rank 方法"]),
        (GOOD, STOCKS + "[exits]\nreentry = 'x'\n", [], ["[exits] reentry"]),
        (GOOD, STOCKS + "[exits]\nstale_exit_gain = 0.05\n", [], ["寫了 stale_exit_gain，但沒有設定 stale_exit"]),
        (GOOD, ALL, ["--set", "atr_trail=3", "--set", "atr_trail_days=false"], ["--set", "atr_trail_days 不能單獨停用"]),
        (GOOD, ALL, ["--set", "profit_lock=0.3", "--set", "profit_lock_trail=0.95"], ["--set", "profit_lock_trail必須介於"]),
        (TWINS["ema_cross"][0], ALL, ["--set", "fast=5", "--set", "slow=4"], ["fast（5）必須小於 slow（4）"]),
        (GOOD, ALL, ["--symbols", "9999"], ["正本沒有這些代碼的日K：9999"]),
        (GOOD, ALL, ["--symbols", "top0"], ["--symbols", "檔數必須介於 1～2000"]),
        (GOOD, ALL, ["--symbols", "top5", "1101"], ["不能混用"]),
        (GOOD, ALL, ["--symbols", "台積電"], ["代碼格式不正確：台積電"]),
        (GOOD, ALL, ["--symbols", *(str(n) for n in range(1101, 1152))], ["最多指定 50 檔，收到 51 檔"]),
        (GOOD, '[stocks]\nsymbols = "1101"\n', [], ["[stocks] symbols", '["1101"]']),
        (GOOD, '[stocks]\nsymbols = "sp500"\n', [], ["認不得「sp500」", "top100", "liquid100", "all"]),
        (GOOD, "[stocks]\nsymbols = [1101]\n", [], ["代碼要加引號"]),
        (GOOD, "[stocks]\nsymbols = []\n", [], ["可用的寫法"]),
        ("x = 1", ALL, [], ["strategy.py", "沒有策略類別"]),
        (GOOD + "\n\n" + GOOD.replace("class ", "class Second"), ALL, [], ["strategy.py", "Second"]),
        (entry_only("1 / 0"), ALL, [], ["strategy.py 第 9 行（entry）：ZeroDivisionError"]),
        (entry_only("data['close'][:, 0]"), ALL, [], ["strategy.py（entry）", "形狀"]),
        (entry_only("data['volume'] > 0"), STOCKS + "[execution]\nprice = 'same_close'\n", [], ["[execution] price", "成交股數", "次日開盤"]),
        (GOOD, '[stocks]\nsymbols = "liquid5"\n[execution]\nprice = "same_close"\n', [], ["[execution] price", "成交金額"]),
    ],
)
def test_mistakes_point_at_the_field_or_the_line(kbt, body, config, argv, words):
    kbt.write("s", body, config)
    done = kbt("run", "s", *argv)
    assert done.code == 2, done.err
    assert all(word in done.err for word in words), done.err
    assert "Traceback" not in done.err and done.out == "" and kbt.runs == []


def test_unknown_strategy_lists_what_exists(kbt):
    kbt.write("mom", MOMENTUM)
    (kbt.root / "strategy/reports_only").mkdir()
    done = kbt("run", "mon")
    assert done.code == 2 and "找不到策略「mon」" in done.err and "目前有：mom" in done.err
    assert "不是策略資料夾" in kbt("run", "reports_only").err


def test_missing_market_data_says_where_it_looked(tmp_path, capsys, monkeypatch):
    kbt = Kbt(tmp_path, tmp_path / "data", capsys, monkeypatch)
    kbt.write("mom", MOMENTUM)
    for command in (["run", "mom"], ["status"]):
        done = kbt(*command)
        assert done.code == 2 and "KSTOCK_DATA_DIR" in done.err and str(kbt.settings.normalized_dir) in done.err + done.out


def test_internal_errors_are_not_blamed_on_the_user(kbt, monkeypatch):
    kbt.write("mom", MOMENTUM)
    monkeypatch.setattr(commands.report, "sections", lambda *_: 1 / 0)
    done = kbt("run", "mom")
    assert done.code == 1 and "ZeroDivisionError" in done.err and "內部錯誤" in done.err


def test_closing_the_pipe_early_is_not_an_error(kbt):
    code = "import sys; from kstock.backtest.cli.main import main; sys.exit(main(['fields']))"
    with subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        process.stdout.close()  # 還沒輸出就關閉，等同 `kbt fields | true`
        err = process.stderr.read()
        assert process.wait(timeout=60) == 0 and err == b""


def test_new_market_data_while_calculating_starts_over(kbt, monkeypatch):
    kbt.write("mom", MOMENTUM)
    real, seen = Engine.execute, []

    def execute(self, *args):
        finished = real(self, *args)
        seen.append(finished.data_version)
        return replace(finished, data_version="2020-12-30+ffffffff") if len(seen) == 1 else finished

    monkeypatch.setattr(Engine, "execute", execute)
    done = kbt("run", "mom", "--json").json()
    assert len(seen) == 2 and done["run"]["data_version"] == seen[1]
    monkeypatch.setattr(Engine, "execute", lambda self, *args: replace(real(self, *args), data_version="2020-12-30+ffffffff"))
    done = kbt("run", "mom")
    assert done.code == 2 and "行情持續更新中" in done.err and len(kbt.runs) == 1


def test_a_damaged_check_record_is_checked_again(kbt):
    kbt.write("mom", MOMENTUM)
    kbt("check", "mom")
    (record,) = (kbt.settings.data_dir / "backtests/.checks").iterdir()
    record.write_text("{", encoding="utf-8")
    done = kbt("check", "mom")
    assert done.code == 0 and "重新檢查" in done.err and "沿用" not in done.out
    assert "沿用" in kbt("check", "mom").out


def test_help_does_not_load_the_compiler():
    code = "import sys; from kstock.backtest.cli.main import main\ntry: main(['--help'])\nexcept SystemExit: pass\nassert 'numba' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60, capture_output=True)
