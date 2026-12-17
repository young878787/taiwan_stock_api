# qlab 結構整理：拆分 factor_backtest、qlab 分子套件、tests 分資料夾

狀態：**已結案（2026-12-17）**：三階段全部完成，回測結果與基準逐行相同，決策見 [ADR 0003](../../decisions/0003-qlab-structure.md)。使用者 2026-12-17 確認：要求直接實作本計畫（§1.4 待決項以建議採用）。基準 commit `8cfaa35`（main）。

## 0. 問題

工具箱 lint（2026-12-17 導入）在既有程式上有 4 項結構性違規，記於 `docs/guides/testing.md`「導入時基準」：

| 檢查 | 現況 | 上限 |
|---|---|---|
| `scripts/check_file_lines.py` | `src/qlab/factor_backtest.py` 1574 行；`tests/test_qlab.py` 860 行 | 800 |
| `scripts/check_dir_files.py` | `tests/` 25 個程式檔；`src/qlab/` 14 個程式檔（不含 `__init__.py`） | 10 |

四項互相牽連：把 `factor_backtest.py` 拆成多個模組會讓 `src/qlab/` 從 14 個變 19 個，所以 `qlab/` 必須同時分子套件。

`factor_backtest.py` 有 32 個頂層函式／類別、4 個模組層級常數。以 AST 實測的跨群引用（箭頭＝依賴）**單向、無環**：

| 群 | 內容 | 約行數 | 依賴 |
|---|---|---|---|
| 1 資料與宇宙 | `_resolve_universe_spec`、`_apply_pit_mask`、`_survivorship_note`、`_factor_python_bin`、`load_factor_wides`、`rerun_factors_on_data`、`_price_wides`、`_prepare_universe`；常數 `DEFAULT_FACTORS`、`DEFAULT_DATA_H5` | 180 | — |
| 2 訊號與投組引擎 | `PortfolioResult`、`auto_direction`、`ic_stability`、`_resolve_directions`、`build_signals`、`_metrics`、`portfolio_daily_returns`、`benchmark_daily_returns`、`_resolve_benchmark`、`evaluate_portfolios` | 280 | — |
| 3 交易明細 | `_symbol_trades`、`build_trade_ledger`、`export_trade_ledgers`、`_ledger_summary_section`；常數 `TRADE_LEDGER_COLUMNS` | 200 | 2 |
| 4 執行時點 | `_open_exec_overrides`、`execution_timing_variants` | 145 | 2、3 |
| 5 報告組裝 | `_yearly_stats`、`_yearly_section`、`_robustness_section`、`_interpretation`、`build_report` | 210 | 2 |
| 6 入口編排 | `run_backtest_report`、`run_oos_report`、`run_execution_timing_report`；常數 `BACKTEST_REPORT_FILENAME` | 420 | 1～5 |

**搬動會斷、且 pytest 抓不到的耦合**（已 grep 確認）：

- `rdagent_runner.py:82`、`:139` 把 `qlab.rdagent_instructor.InstructorLiteLLMBackend`、`qlab.short_factor_proposal.GuidedShortFactorHypothesisGen` 以**字串**寫進 RD-Agent 的環境變數，RD-Agent 於執行期動態匯入。現有測試只斷言字串相等（`test_rdagent_instructor.py:144,150`、`test_qlab.py:828`），搬檔後測試仍會全過，要真的跑 rdagent 才會壞。
- `test_rdagent_instructor.py:324` 的 `monkeypatch.setattr("qlab.rdagent_runner.settings", …)` 是字串目標。
- `__main__.py` 對 `qlab.factor_backtest` 有 3 處延遲匯入；`tests/` 有約 27 處 `from qlab.factor_backtest import …`，含 5 個底線私有函式（`_resolve_universe_spec`、`_ledger_summary_section`、`_price_wides`、`_open_exec_overrides`、`_resolve_directions`）。
- 文件引用路徑：`AGENTS.md`、`docs/` 內有 `qlab/benchmark.py`、`tests/test_adapter_finmind.py`、`tests/test_qlab.py` 等。
- `tests/test_qlab.py` 內的 helper `_flat_close` 被多個測試共用，拆檔時要隨使用者歸位或移到 `conftest.py`。

## 1. 設計

### 1.1 `src/qlab/` 目標結構

| 路徑 | 內容 | 檔數 |
|---|---|---|
| `qlab/`（根） | `__main__`、`config`、`factor_analysis`、`factor_report`、`universe` | 5 |
| `qlab/backtest/` | `loading.py`（群 1）、`portfolio.py`（群 2）、`ledger.py`（群 3）、`timing.py`（群 4）、`report.py`（群 5）、`runners.py`（群 6）、`benchmark.py`（自根層搬入） | 7 |
| `qlab/agent/` | `rdagent_instructor`、`rdagent_runner`、`rdatest`、`short_factor_proposal`（自根層搬入） | 4 |
| `qlab/dataset/` | `export`、`export_h5`、`data_check`（自根層搬入） | 3 |

- 各新模組預估 ≤ 470 行（最大為 `runners.py`），遠低於 800。
- 子套件 `__init__.py` 只放套件說明，**不做 re-export**，避免門面掩蓋斷鏈，也不多佔名額；一次改完所有內部引用（`qlab` 無外部使用者，只有 `__main__`、測試、文件）。
- 模組間依賴維持單向：`loading`、`portfolio` → `ledger` → `timing`；`portfolio` → `report`；`runners` → 其餘。
- 搬移以 `git mv` 保留歷史；`factor_backtest.py` 拆分時函式本體**逐字搬移**，不改邏輯、不改簽名、不順手重構。

### 1.2 `tests/` 目標結構

| 資料夾 | 內容 | 檔數 |
|---|---|---|
| `tests/`（根） | `conftest.py`、`test_settings.py` | 2 |
| `tests/adapters/` | `test_adapter_finmind`、`test_adapter_twse`、`test_adapter_yfinance` | 3 |
| `tests/storage/` | `test_storage_parquet`、`test_storage_duckdb` | 2 |
| `tests/pipeline/` | `test_pipeline_daily`、`test_pipeline_hourly`、`test_validation`、`test_quality`、`test_update`、`test_backfill` | 6 |
| `tests/universe/` | `test_universe`、`test_universe_history`、`test_instruments` | 3 |
| `tests/api/` | `test_opendata_api` | 1 |
| `tests/features/` | `test_features_technical`、`test_features_ml`、`test_normalize_price`、`test_normalize_volume`、`test_backtest_engine` | 5 |
| `tests/qlab/` | `test_qlab` 拆成 6 檔（見下）＋`test_qlab_universe`、`test_rdagent_instructor` | 8 |

`test_qlab.py`（34 個測試）依主題拆成 6 檔，每檔預估 ≤ 300 行：

| 新檔 | 測試（以名稱前綴表示） |
|---|---|
| `test_qlab_config_export.py` | `test_qlab_*`、`test_openrouter_*`、`test_export_*` |
| `test_qlab_portfolio.py` | `test_build_signals_*`、`test_portfolio_backtest_*`、`test_evaluate_portfolios_*` |
| `test_qlab_ledger.py` | `test_trade_ledger_*`、`test_ledger_summary_*` |
| `test_qlab_timing_prices.py` | `test_open_exec_overrides_*`、`test_execution_timing_*`、`test_price_wides_*`、`test_forward_returns_*`、`test_dividend_factor_column_formula` |
| `test_qlab_direction_report.py` | `test_auto_direction_*`、`test_ic_stability_*`、`test_resolve_directions_*`、`test_build_report_*`、`test_rerun_factors_*` |
| `test_qlab_rdagent_env.py` | `test_slice_top_symbols_*`、`test_build_rdagent_env_*`、`test_short_factor_proposal_*` |

歸類以測試實際內容為準（上表依名稱推定，`test_dividend_factor_column_formula` 等歸屬不確定者於實作時讀內容決定），只搬移、不改測試內容。

- 不新增 `__init__.py`，沿用 pytest 預設匯入模式；此模式要求不同資料夾**不得有同名測試檔**（目前全部唯一，拆分後新檔名也須唯一）。
- `from conftest import make_daily_bars`（8 處）在子資料夾是否仍可解析，**尚未實測**，於階段 A 第 1 步先驗證；若失敗再決定改法，不預設答案。
- 新增 1 個測試 `test_rdagent_env_dotted_paths_importable`：解析 `build_rdagent_env` 產出的兩個點分路徑（`BACKEND`、`QLIB_FACTOR_HYPOTHESIS_GEN`）並確認真的能匯入到該類別，補上「字串路徑搬檔後無人發現」的缺口（測試總數 +1）。

### 1.3 階段與提交

三個階段各自獨立 commit，每階段跑完驗收才進下一階段，隨時可停：

| 階段 | 內容 | 生產程式風險 |
|---|---|---|
| A | 拆 `test_qlab.py`、`tests/` 分資料夾、更新文件內測試路徑 | 無（只動測試） |
| B | `qlab/` 分子套件（只搬檔＋改 import／字串路徑／文件路徑），含新增字串路徑測試 | 中（字串路徑） |
| C | 拆 `factor_backtest.py` 成 `qlab/backtest/` 6 個模組，並更新引用 | 高（動回測核心） |

### 1.4 待使用者決定

| 項目 | 建議 | 備註 |
|---|---|---|
| 子套件命名 | `backtest`／`agent`／`dataset` | 避開 `qlab.rdagent`（與第三方 `rdagent` 易混）、`qlab.data`（與 `data/` 目錄易混） |
| 不留 `qlab/factor_backtest.py` 門面 | 同意 | 門面仍佔 `qlab/` 一個名額，且會掩蓋漏改的引用 |
| 新增字串路徑可匯入測試 | 同意 | 測試數 244 → 245 |
| 是否三階段全做 | A、B、C 皆做；也可只做 A 或 A＋B | 只做 A 時 `tests/` 與 `test_qlab.py` 兩項違規消失，`qlab/` 兩項仍在 |

不在範圍：

- ast-grep 兩項（`factor_analysis.py:35` 寫 `os.environ`、`rdagent_runner.py:169` 的 `subprocess.run` 無 timeout）另案處理，其中 timeout 預設值待使用者決定。
- `run_oos_report`（164 行）、`run_execution_timing_report`（138 行）的重複邏輯去重。
- `_apply_pit_mask` 以迴圈洩漏變數 `fw` 計算「再平衡日合格檔數」的口徑問題（既有行為，各因子日期涵蓋不同時以最後一個因子為準）。
- 任何回測邏輯、成本、宇宙語意、報告格式的變更。

## 2. 實作步驟

**階段 A（tests）**

1. 在暫存複本以 `git mv` 試搬 1 個測試到子資料夾，確認 `from conftest import make_daily_bars` 與 `uv run pytest` 可解析 → `uv run pytest -q`
2. 拆 `test_qlab.py`；`_flat_close` 歸位；其餘 `tests/*.py` 依 §1.2 搬入子資料夾 → `uv run pytest --collect-only -q` 的測試名集合與基準相同
3. 更新 `AGENTS.md`、`docs/guides/testing.md`、`docs/qlab_setup.md` 內的測試路徑 → `grep -rnE 'tests/test_[a-z_]+\.py' AGENTS.md README.md docs ARCHITECTURE.md` 無指向不存在的檔
4. 全套驗收（§3）→ commit

**階段 B（qlab 子套件）**

5. `git mv` 搬 `rdagent_*`、`rdatest`、`short_factor_proposal` → `qlab/agent/`；`export`、`export_h5`、`data_check` → `qlab/dataset/`；`benchmark` → `qlab/backtest/`
6. 改所有 `import`／`from … import`（`__main__.py`、`src/qlab/*`、`tests/`），以及兩個字串路徑（`rdagent_runner.py` 內的 `BACKEND`、`QLIB_FACTOR_HYPOTHESIS_GEN`）與 `monkeypatch.setattr("qlab.rdagent_runner.settings", …)`
7. 新增 `test_rdagent_env_dotted_paths_importable` → 先暫時改錯路徑確認它會失敗（V2），再還原
8. 更新文件內的 `qlab/<檔名>.py` 路徑（`AGENTS.md`、`docs/qlab_setup.md`、`docs/layering_and_universe_design.md`、`ARCHITECTURE.md`）→ grep 無殘留
9. 全套驗收（§3）→ commit

**階段 C（拆 factor_backtest）**

10. 依 §1.1 在 `qlab/backtest/` 建 `loading.py`、`portfolio.py`、`ledger.py`、`timing.py`、`report.py`、`runners.py`，函式本體逐字搬移，常數隨所屬群；刪除 `factor_backtest.py`
11. 改 `__main__.py` 與 `tests/` 的引用（含 5 個私有函式的匯入路徑）
12. 全套驗收（§3），含 R1 回測結果逐行比對 → commit
13. 計畫結案：移到 `docs/plans/completed/`，寫 ADR（目錄結構與依賴方向），同步 `ARCHITECTURE.md`、`docs/guides/testing.md`（刪除已清除的基準項）、`docs/decisions/README.md`

## 3. 驗收計畫

### 3.1 自動化（離線）

| 項目 | 指令 | 通過標準 | 失敗時 |
|---|---|---|---|
| V1 測試不遺失 | 基準與每階段後各跑 `uv run pytest --collect-only -q`，取測試函式名（去掉路徑）排序比對 | 階段 A、C：集合完全相同；階段 B：只多 `test_rdagent_env_dotted_paths_importable` | 找出遺失或重名的測試補回，不刪測試 |
| V2 新檢查會咬人 | 暫時把 `rdagent_runner.py` 的 `BACKEND` 路徑改錯一個字元；另暫時在某資料夾加到第 11 個程式檔 | 前者新測試 FAIL；後者 `check_dir_files.py` 結束碼 1；還原後皆 PASS，`git diff` 不含暫時修改 | 測試寫錯，修測試 |
| V3 全套 | `uv run pytest -q`；`uvx ruff@0.17.5 check .`；`uvx --from ast-grep-cli@0.51.2 ast-grep test`；`python3 scripts/check_file_lines.py`；`python3 scripts/check_dir_files.py`；`python3 scripts/check_lint_sync.py` | 0 failed；ruff 0；check_file_lines 0（階段 A 後只剩 `factor_backtest.py`，階段 C 後 0）；check_dir_files 0（階段 A 後只剩 `src/qlab/`，階段 B 後 0）；ast-grep scan 維持基準 2 項、不得新增；sync 通過 | 修到通過，不放寬設定與上限 |
| V4 無殘留引用 | `grep -rnE 'qlab\.(factor_backtest|benchmark|export|export_h5|data_check|rdagent_[a-z]+|rdatest|short_factor_proposal)\b' src tests docs AGENTS.md README.md`（排除 `docs/plans/completed`、`docs/reference`） | 階段 B、C 後 0 筆 | 補改引用 |

### 3.2 真實環境（回測結果一致，僅階段 C 必做、階段 B 建議做）

本機有 `data/qlab/factor_source_data_tw_debug/daily_pv.h5`、`factor_source_data_tw100/daily_pv.h5` 與 RD-Agent 工作區因子。基準與重構後各跑一組，`--output` 一律指向各自的暫存目錄（不覆蓋 `data/qlab/` 既有報告；`--trades` 的 CSV 會寫到 `--output` 的同一資料夾）：

| 項目 | 指令（基準＝`8cfaa35`，重構後同指令） | 通過標準 |
|---|---|---|
| R1 預設含成本 | `uv run python -m qlab backtest --trades --output <dir>/r1.md` | 報告與 `trades_*.csv` 逐行相同（忽略「產出時間」行） |
| R2 免成本 | `… backtest --gross --output <dir>/r2.md` | 同上 |
| R3 做空 | `… backtest --direction short --output <dir>/r3.md` | 同上 |
| R4 樣本外 | `… backtest --oos 0.7 --output <dir>/r4.md` | 同上 |
| R5 執行時點 | `… exec-timing --output <dir>/r5.md` | 同上 |
| R6 PIT 宇宙 | `… backtest --pit-top-n 20 --output <dir>/r6.md`（實際參數於基準時以 `--help` 與資料檔數確認可跑） | 同上 |

失敗時：停下回報差異，不調整測試或報告去遷就。基準必須在動任何程式之前先產出並保存。

### 3.3 人工（使用者判斷）

| 項目 | 做法 | 通過標準 |
|---|---|---|
| H1 子套件命名與結構 | 階段 B 前回報 `git mv` 清單 | 使用者接受或指定調整 |
| H2 `rdagent` 實跑 | 階段 B 後，使用者以真實金鑰跑 `uv run python -m qlab rdatest`（本計畫無法離線驗證） | 使用者回報結構化輸出正常 |

### 3.4 不在本次範圍

- 效能比較：本次不改運算，不驗證速度。
- `rdagent fin_factor` 完整演化迴圈：耗時且需金鑰，只驗 H2 的 `rdatest` 與字串路徑測試。

## 4. 風險與假設

- **字串路徑靜默斷裂**（最高風險）：由新增測試與 H2 緩解；漏改其他以字串動態匯入的位置的可能性已用 `grep -rnE "['\"]qlab\."` 掃過 `src`、`tests`、`docs`、`README.md`、`AGENTS.md`、`pyproject.toml`，僅找到 §0 列出的字串（原始碼 2 處、測試 4 處），但無法排除 RD-Agent 工作區內生成檔案的引用（`data/` 不入版控、未掃描）。
- **私有函式匯入**：測試直接匯入 5 個底線函式，拆分後其歸屬模組以 §1.1 為準；若任一函式實際被跨群呼叫而造成循環匯入，停下回報，不以延遲匯入繞過。
- **pytest 匯入模式**：子資料夾下 `conftest` 解析與同名檔限制為假設，階段 A 第 1 步先驗證。
- **R1～R6 基準**：只在本機現有資料與因子上成立；若本機資料更新或工作區因子變動，基準需重產。無法跑的項目須在實作結果標為「未驗證」。
- **環境**：qlab 測試與 `rdatest` 需要 `ai` 依賴群組，請用 `uv sync --group ai`；單純 `uv sync` 會卸載該群組（遠端 commit `3206f99` 已將其改為選配）。

## 5. 實作結果

2026-12-17，分支 `main`（基準 `8cfaa35`），三個階段各一個 commit（階段 A `07cca86`、階段 B `387c899`、階段 C 為本計畫結案所在的 commit），已實際執行確認：

| 項目 | 結果 |
|---|---|
| V1 測試名稱集合 | 階段 A、C 後與基準 244 個完全相同；階段 B、C 後只多 `test_rdagent_env_dotted_paths_importable`（共 245） |
| V2 檢查會咬人 | 把 `BACKEND` 路徑改錯一個字元 → 新測試 FAIL（`ModuleNotFoundError: qlab.rdagent_instructor`）；還原後 PASS，`git diff` 不含暫時修改 |
| V3 全套 | `pytest` 245 passed；`ruff` 0；`ast-grep test` 3 passed；`check_file_lines` 0 違規；`check_dir_files` 0 違規；`check_lint_sync` 通過；`ast-grep scan` 維持基準 2 項、未新增 |
| V4 殘留引用 | `src`、`tests`、`docs`（排除 `docs/reference`）無舊模組路徑 |
| AST 逐節點比對 | `factor_backtest.py` 36 個頂層節點（32 函式／類別＋4 常數）在 6 個新模組中的 `ast.dump` 與原檔完全相同 |
| R1～R6 回測比對 | 預設含成本（含 2 份交易明細 CSV）、`--gross`、`--direction short`、`--oos 0.7`、`exec-timing`、`--pit-top-n 20`：階段 B、階段 C 後的報告與搬移前基準逐行相同（忽略「產出時間」行）；基準先以同程式連跑兩次確認可重現 |

實作過程中發現並修正的問題：

- 拆分腳本初版漏掉類別／函式的裝飾器（`PortfolioResult` 的 `@dataclass(frozen=True)`），3 個測試因此失敗。原本的完整性檢查用同一個切片函式，無法發現；改成 AST 逐節點比對後才補上。
- 計畫書原寫 `test_qlab.py` 有 35 個測試，實際為 34 個。
- 計畫書預期階段 A 後 `src/qlab/` 仍有 14 個檔，與實際一致；階段 B 後為 6 個。

尚未驗證：

- H2：`uv run python -m qlab rdatest` 需真實金鑰，未執行；RD-Agent 實跑只由新增的字串路徑測試間接覆蓋。
- 本機資料與工作區因子以外的情境（例如全市場 `factor_source_data_tw`）的回測，未比對。
- ast-grep 2 項違規（`factor_analysis.py` 寫 `os.environ`、`agent/rdagent_runner.py` 無 timeout）依計畫不在範圍，仍待處理。
