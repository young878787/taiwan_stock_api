# 架構

台股量化研究資料管道，套件名 `kstock`，另含 `qlab` 子專案（Qlib + RD-Agent 因子研究）。完整設計見 `docs/taiwan_stock_api_architecture_summary.md`，資料層與研究層分層見 `docs/layering_and_universe_design.md`。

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
| `src/qlab/` | 因子研究：export-h5、factor-report、backtest、exec-timing 等；宇宙語意見 `universe.py` |
| `data/` | raw／normalized／features，由程式產生，不入版控 |

進行中的計畫見 `docs/plans/active/`。
