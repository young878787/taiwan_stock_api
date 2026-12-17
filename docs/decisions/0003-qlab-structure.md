# 0003 qlab 與 tests 的結構與依賴方向

- 狀態：採用（後果段「未處理：ast-grep 2 項」已於 2026-12-17 處理，現行規則見 docs/guides/testing.md）
- 日期：2026-12-17
- 來源：[計畫書](../plans/completed/2026-12-17-qlab-restructure.md)；使用者 2026-12-17 要求直接實作該計畫（§1.4 待決項以計畫書的建議採用）

## 背景

導入個人工具箱 lint 時（見 [0001](0001-docs-structure.md)），既有程式有 4 項結構性違規：`src/qlab/factor_backtest.py` 1574 行（上限 800）、`tests/test_qlab.py` 860 行（上限 800）、`tests/` 25 個程式檔與 `src/qlab/` 14 個程式檔（上限 10）。拆 `factor_backtest.py` 會讓 `src/qlab/` 增為 19 個檔，因此必須與子套件化一起解。

`factor_backtest.py` 的 32 個頂層函式／類別與 4 個常數，依 AST 實測的跨群引用單向、無環。

## 決定

1. **`src/qlab/` 分子套件**：`backtest/`（回測 6 模組＋`benchmark`）、`agent/`（RD-Agent 整合 4 檔）、`dataset/`（匯出與校驗 3 檔）；根層保留 `__main__`、`config`、`factor_analysis`、`factor_report`、`universe`。
2. **`factor_backtest.py` 拆成 `qlab/backtest/` 六個模組**，依賴方向固定為 `loading`、`portfolio` → `ledger` → `timing`；`report` → `portfolio`；`runners` → 其餘。新增跨模組呼叫不得讓依賴出現環。
3. **不留 re-export 門面**：舊模組路徑直接移除，所有內部引用一次改完，避免門面掩蓋漏改。
4. **RD-Agent 以字串動態匯入的路徑由測試守住**：`test_rdagent_env_dotted_paths_importable` 把 `BACKEND`、`QLIB_FACTOR_HYPOTHESIS_GEN` 解析成真實類別；搬檔漏改時離線測試即失敗。
5. **`tests/` 依領域分資料夾**（`adapters/`、`api/`、`features/`、`pipeline/`、`qlab/`、`storage/`、`universe/`），不加 `__init__.py`，因此不同資料夾不得有同名測試檔。`test_qlab.py` 逐字拆成 6 個 `tests/qlab/test_qlab_*.py`。
6. **搬移不改行為**：函式本體逐字搬移，以 AST 逐節點比對確認；回測報告與交易明細以搬移前的基準逐行比對。

## 後果

- 跨模組使用底線開頭的內部函式（如 `runners` 匯入 `loading._prepare_universe`）；它們是 `qlab.backtest` 套件內部介面，不對外。
- `test_rdagent_instructor.py` 直接 `monkeypatch.setattr("qlab.agent.rdagent_runner.settings", …)`，字串目標隨模組位置而動，搬動時要一起改。
- 未處理：ast-grep 2 項（`factor_analysis.py` 寫 `os.environ`、`agent/rdagent_runner.py` 的 `subprocess.run` 無 timeout）另案；`run_oos_report`／`run_execution_timing_report` 的重複邏輯未去重；`_apply_pit_mask` 以迴圈變數計算「再平衡日合格檔數」的口徑維持既有行為。
- `qlab rdatest` 需真實金鑰，實跑確認由使用者進行。
