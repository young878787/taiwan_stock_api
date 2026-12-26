"""`kbt new`／`list`／`fields`，以及隨附的範例策略。"""

from __future__ import annotations

import pytest
from cli_support import MOMENTUM, REPO, Kbt, link_market, saved_market

from kstock.backtest.cli.config import read, strategy_names
from kstock.backtest.panel.fields import FIELDS
from kstock.backtest.strategy import ta
from kstock.backtest.strategy.loader import SETTINGS
from kstock.config.settings import Settings

EXAMPLES = strategy_names(Settings(project_root=REPO))
SPAN = ["--start", "2020-01-01"]


@pytest.fixture
def kbt(tmp_path, tmp_path_factory, capsys, monkeypatch) -> Kbt:
    return Kbt(tmp_path, link_market(saved_market(tmp_path_factory), tmp_path / "data"), capsys, monkeypatch)


@pytest.mark.parametrize("template", ["single", "portfolio"])
def test_a_new_strategy_runs_right_away(kbt, template):
    done = kbt("new", "我的_idea-1", "--template", template)
    assert done.code == 0 and "kbt run 我的_idea-1" in done.out
    folder = kbt.root / "strategy" / "我的_idea-1"
    assert {p.name for p in folder.iterdir()} == {"strategy.py", "config.toml"}
    symbols = ["--symbols", "1101"] if template == "single" else []  # 人工行情沒有 2330
    done = kbt("run", "我的_idea-1", *SPAN, *symbols)
    assert done.code == 0, done.err
    assert "我的_idea-1" in kbt("history").out
    (folder / "strategy.py").write_text("改過", encoding="utf-8")
    again = kbt("new", "我的_idea-1")
    assert again.code == 2 and "已經存在" in again.err and (folder / "strategy.py").read_text(encoding="utf-8") == "改過"


@pytest.mark.parametrize("name", ["../x", "a/b", "", ".x", "a b", "x" * 61])
def test_new_rejects_names_that_are_not_folders(kbt, name):
    done = kbt("new", name)
    assert done.code == 2 and "名稱只能用" in done.err and not (kbt.root / "strategy").exists()


def test_three_examples_are_included():
    assert EXAMPLES == ["breakout_top100", "ema_cross", "institutional_top100"]  # qlab 的因子資料夾不算


@pytest.mark.parametrize("name", EXAMPLES)
def test_examples_pass_the_checks(kbt, name):
    symbols = ["--symbols", "1101", "1102", "1103"] if isinstance(read(REPO / "strategy" / name / "config.toml")["stocks"]["symbols"], list) else []
    done = kbt("check", str(REPO / "strategy" / name), *SPAN, *symbols)
    assert done.code == 0, done.err
    done = kbt("run", str(REPO / "strategy" / name), *SPAN, *symbols)
    assert done.code == 0, done.err


def test_list_shows_the_latest_result_without_running_the_code(kbt):
    assert "kbt new" in kbt("list").out
    kbt.write("mom", MOMENTUM)
    kbt.write("broken", "raise SystemExit(3)", "這不是 TOML")
    kbt.write("many", MOMENTUM, '[stocks]\nsymbols = ["1101", "1102", "1103", "1104"]\n')
    (kbt.root / "strategy/volume_change_5d").mkdir()
    (kbt.root / "strategy/volume_change_5d/factor.py").write_text("raise SystemExit(3)", encoding="utf-8")
    kbt("run", "mom")
    done = kbt("list")
    assert done.code == 0 and kbt.runs[0].name in done.out and "還沒有跑過" in done.out
    assert "config.toml 有錯" in done.out and "1101、1102、1103 等 4 檔" in done.out and "volume_change_5d" not in done.out


def test_fields_lists_everything_a_strategy_can_use(kbt):
    out = kbt("fields").out
    assert all(name in out for name in FIELDS) and all(f"ta.{name}(" in out for name in ta.__all__)
    volume = next(line for line in out.splitlines() if line.strip().startswith("volume"))
    close = next(line for line in out.splitlines() if line.strip().startswith("close"))
    assert all(any(line.split()[:1] == [name] for line in out.splitlines()) for name in SETTINGS)  # 全部出場設定
    assert next(line for line in out.splitlines() if line.strip().startswith("stale_exit_gain")).split()[1] == "0.05"
    assert "data.market" in out and "data.industry" in out and "現行分類" in out
    assert "18:00" in volume and "next_open" in volume and "same_close" in close
