# 測試

現行規則以此為準（[ADR 0001](../decisions/0001-docs-structure.md)）。

## 指令

```bash
uv sync                                       # 建立 .venv、安裝依賴（含 dev 群組）
uv run pytest                                 # 全部測試（完全離線、HTTP 全 mock）
uv run pytest tests/test_adapter_finmind.py   # 單一檔案
uv run pytest -k backtest                     # 依名稱挑選
uv run pytest --collect-only -q | tail -1     # 測試數量（以此為準，文件不寫死數字）
```

## 分層節奏

| 層 | 時機 | 指令 |
|---|---|---|
| L0 | 改什麼跑什麼 | `uv run pytest tests/test_<模組>.py` 或 `-k <關鍵字>` |
| L1 | 單一功能完成 | `uv run pytest -k <領域>`（adapter／storage／backtest／qlab） |
| L2 | commit 前 | `uv run pytest` 全部，必須 0 failed |

## 規則

- 測試全部離線，不需網路或 `FINMIND_TOKEN`；勿在測試打真實 API。
- 共用 fixture 在 `tests/conftest.py`：`make_daily_bars()`、`test_settings`（tmp_path 隔離）、`store`、`duck`。
- 修 bug 先寫能重現的測試；不得為了過關弱化或跳過有效測試。
- 無前視偏差由 `test_portfolio_backtest_no_lookahead` 驗證。

## Lint

lint 設定由個人工具箱部署（`ruff.base.toml`、`ruff.toml`、`rules/`、`scripts/check_*.py`、`.github/workflows/lint.yml`）：

```bash
uvx ruff@0.17.5 check .
uvx --from ast-grep-cli@0.51.2 ast-grep test && uvx --from ast-grep-cli@0.51.2 ast-grep scan
python3 scripts/check_file_lines.py && python3 scripts/check_dir_files.py && python3 scripts/check_lint_sync.py
```

### 導入時基準（2026-12-17）

導入工具箱時既有程式的違規數；新程式不得再增加：

| 檢查 | 結果 |
|---|---|
| ruff | 導入時 24 項，已於 2026-12-17 全部清理，現為 0 |
| ast-grep scan | 2 項（`src/qlab/factor_analysis.py:35` no-environ-write、`src/qlab/rdagent_runner.py:169` subprocess-needs-timeout） |
| check_file_lines | `src/qlab/factor_backtest.py` 1574 行、`tests/test_qlab.py` 860 行（上限 800；導入時 1576／861，差異為 ruff 清理移除的行） |
| check_dir_files | `tests/` 24 個程式檔（導入時 23，`test_update.py` 入版控後 +1）、`src/qlab/` 14 個程式檔（上限 10） |

CI 只跑 lint，**不跑 pytest**；CI 綠燈不代表測試通過，commit 前仍須在本機跑 L2。
