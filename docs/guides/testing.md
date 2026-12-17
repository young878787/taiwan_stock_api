# 測試

現行規則以此為準（[ADR 0001](../decisions/0001-docs-structure.md)）。

## 指令

```bash
uv sync                                       # 建立 .venv、安裝依賴（含 dev 群組）
uv run pytest                                 # 全部測試（完全離線、HTTP 全 mock）
uv run pytest tests/adapters/test_adapter_finmind.py   # 單一檔案
uv run pytest -k backtest                     # 依名稱挑選
uv run pytest --collect-only -q | tail -1     # 測試數量（以此為準，文件不寫死數字）
```

## 分層節奏

| 層 | 時機 | 指令 |
|---|---|---|
| L0 | 改什麼跑什麼 | `uv run pytest tests/<領域>/test_<模組>.py` 或 `-k <關鍵字>` |
| L1 | 單一功能完成 | `uv run pytest -k <領域>`（adapter／storage／backtest／qlab） |
| L2 | commit 前 | `uv run pytest` 全部，必須 0 failed |

## 規則

- 測試全部離線，不需網路或 `FINMIND_TOKEN`；勿在測試打真實 API。
- 測試依領域分資料夾（資料夾直接底下的程式檔上限 10）：`adapters/`、`api/`、`features/`、`pipeline/`、`qlab/`、`storage/`、`universe/`；根層只放 `conftest.py` 與 `test_settings.py`。不加 `__init__.py`，因此**不同資料夾不得有同名測試檔**。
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
| ast-grep scan | 2 項（`src/qlab/factor_analysis.py:35` no-environ-write、`src/qlab/agent/rdagent_runner.py:169` subprocess-needs-timeout） |
| check_file_lines | `src/qlab/factor_backtest.py`（1574 行）已於 2026-12-17 拆成 `src/qlab/backtest/` 6 個模組、`tests/test_qlab.py` 拆成 `tests/qlab/test_qlab_*.py` 6 檔，不再違規 |
| check_dir_files | `src/qlab/`、`tests/` 皆已於 2026-12-17 分子資料夾／子套件，不再違規 |

CI 只跑 lint，**不跑 pytest**；CI 綠燈不代表測試通過，commit 前仍須在本機跑 L2。
