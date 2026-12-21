# 架構

台股量化研究資料管道，套件名 `kstock`，另含 `qlab` 子專案（Qlib + RD-Agent 因子研究）。完整設計見 `docs/design/taiwan_stock_api_architecture_summary.md`，資料層與研究層分層見 `docs/design/layering_and_universe_design.md`。

```
adapters（FinMind／TWSE／yfinance）→ normalizers → models/schema.py
  → ParquetStore：data/normalized/<table>/year=YYYY/data.parquet
  → DuckStore：view 直接 read_parquet(glob)，不落 .db 檔
  → features（技術指標）／ backtest（向量化引擎）
```

## 模組職責

| 路徑 | 職責 |
|---|---|
| `src/kstock/adapters/` | FinMind／TWSE／Yahoo Finance 資料來源 Adapter |
| `src/kstock/normalizers/` | 成交量單位、價格還原等標準化 |
| `src/kstock/models/schema.py` | Normalized Schema（`TABLES`、`TABLE_DTYPES`） |
| `src/kstock/storage/` | Parquet 分層儲存（寫入冪等、原子寫入）＋ DuckDB 查詢層 |
| `src/kstock/features/` | 技術指標 |
| `src/kstock/backtest/` | 向量化回測引擎（t 日收盤訊號、t+1 日生效） |
| `src/kstock/pipeline/`、`update.py` | 資料更新管道、增量更新 CLI |
| `src/qlab/` | 因子研究根層：`__main__`（CLI）、`config`、`factor_report`（因子清單與截面 IC）、`factor_analysis`（Qlib 原生路徑）、`universe`（`UniverseSpec`，宇宙語意單一來源） |
| `src/qlab/backtest/` | 因子投組回測。依賴單向：`loading`（資料與宇宙、PIT 資格）、`portfolio`（訊號與投組引擎）→ `ledger`（交易明細）→ `timing`（執行時點）；`report`（報告組裝）→ `portfolio`；`runners`（入口編排）→ 其餘全部；另有 `benchmark`（TAIEX 報酬指數基準） |
| `src/qlab/agent/` | RD-Agent 整合：`rdagent_runner`（環境組裝與啟動）、`rdagent_instructor`（結構化輸出 backend）、`short_factor_proposal`、`rdatest`。其中 `BACKEND`、`QLIB_FACTOR_HYPOTHESIS_GEN` 以點分字串交給 RD-Agent 動態匯入，搬動模組時須同步（有測試守住） |
| `src/qlab/dataset/` | 資料集匯出與校驗：`export`（Qlib bin）、`export_h5`（daily_pv.h5）、`data_check` |
| `data/` | raw／normalized／features，由程式產生，不入版控 |

Web 終端（看盤／繪圖／回測）、常駐採集服務、監控與日誌的**目標架構**已定案，見 `docs/design/trading_terminal_architecture.md`（[ADR 0004](docs/decisions/0004-trading-terminal-architecture.md)）；上表為現況，尚未實作的模組（`ingest`、`serving`、`indicators`、`server`、`daemon`、`obs`、`ops`、`web/`）以該文件為準。

進行中的計畫見 `docs/plans/active/`。
