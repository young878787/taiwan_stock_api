# 架構

台股量化研究資料管道與看盤終端，套件名 `kstock`，另含 `qlab` 子專案（Qlib + RD-Agent 因子研究）與 `web/` 前端。完整設計見 `docs/design/taiwan_stock_api_architecture_summary.md`，資料層與研究層分層見 `docs/design/layering_and_universe_design.md`。

```
adapters（FinMind／TWSE／yfinance）→ normalizers → models/schema.py
  → ParquetStore：data/normalized/<table>/year=YYYY/data.parquet
  → DuckStore：view 直接 read_parquet(glob)，不落 .db 檔
  → features（技術指標）／ backtest（向量化引擎）
```

看盤終端（兩個常駐行程，collector 是正本與 `serve/` 的唯一寫入者）：

```
官方端點（TWSE／TPEx）→ ingest（閘門、audit、collector 鎖）→ data/normalized/
  → serving（復權因子、KBR1 分塊、目錄）→ data/serve/
  → Caddy（帳密、靜態分塊與前端）／ server（API v2）→ web/
盤中（預設關閉）：證交所 MIS → live（API 程序內輪詢、組 15 分K）→ SSE → web/
  └ 留檔 data/raw/mis/ ─ 收盤後 collector 的 intraday_bars 與官方日K 核對 → normalized/bars_15m
daemon 排程呼叫入庫與重建兩步；狀態寫 run/ops.sqlite3，server 與 ops 讀它顯示燈號
```

## 模組職責

| 路徑 | 職責 |
|---|---|
| `src/kstock/adapters/` | FinMind／TWSE／TPEx／Yahoo Finance 資料來源 Adapter；`intraday/` 是盤中與分K 來源（MIS、Fugle） |
| `src/kstock/normalizers/` | 成交量單位、價格還原等標準化 |
| `src/kstock/models/schema.py` | Normalized Schema（`TABLES`、`TABLE_DTYPES`） |
| `src/kstock/storage/` | Parquet 分層儲存（寫入冪等、原子寫入）＋ DuckDB 查詢層 |
| `src/kstock/features/` | 技術指標 |
| `src/kstock/backtest/` | 向量化回測引擎（t 日收盤訊號、t+1 日生效）；`run_strategy` 依 `contracts/strategy_spec.schema.json` 跑模板策略（`templates/`、`costs`、`trades`），`jobs` 是 API 用的程序內佇列 |
| `src/kstock/obs/` | 跨層的日誌、錯誤分類、指標、告警、`ops.sqlite3`、健康規則；只依賴標準庫與 `kstock.config` |
| `src/kstock/ingest/` | 每日工作本體：價量、籌碼、除權息、日曆、跨來源比對；品質閘門、audit、collector 鎖 |
| `src/kstock/live/` | 盤中行情：輪詢節流、名單、記憶體組 15 分K、留檔（以上在 API 程序內），以及收盤後的核對入庫 `settle`（由 collector 執行） |
| `src/kstock/universe/` | 市值排名（`market_cap`：快照日收盤 × 同日發行股數，API 與 qlab 共用）、上市全市場清單、每週更新 |
| `src/kstock/serving/` | 由正本重建服務層：復權因子、KBR1 分塊、標的目錄與 meta；由服務層彙整多檔最後交易日行情（`quotes.py`） |
| `src/kstock/indicators/` | 指標正式實作（與前端 `web/src/indicators/` 共用黃金樣本）；不取代 `features/` |
| `src/kstock/userstate/` | 使用者狀態與回測紀錄（`app.sqlite3`）；線條逐條存、有版本號 |
| `src/kstock/server/` | API v2（`python -m kstock.server`），規格 `contracts/openapi.v2.json`；v1 在 `src/kstock/api/`，互不相干 |
| `src/kstock/daemon/` | 常駐排程（`python -m kstock.daemon`）：依 `contracts/jobs.json` 觸發、重試、補跑 |
| `src/kstock/ops/` | 維運 CLI：`status`、`jobs`、`logs`、`payload`、`rerun`、`alerts` |
| `src/kstock/backfill*.py`、`coverage.py` | 歷史回補：`--official` 走官方全市場逐日表，否則走 FinMind；`coverage` 產覆蓋率報告；`backfill_intraday` 以 Fugle 補 15 分K（選配） |
| `src/kstock/pipeline/`、`update.py` | 資料更新管道、增量更新 CLI |
| `src/qlab/` | 因子研究根層：`__main__`（CLI）、`config`、`factor_report`（因子清單與截面 IC）、`factor_analysis`（Qlib 原生路徑）、`universe`（`UniverseSpec`，宇宙語意單一來源） |
| `src/qlab/backtest/` | 因子投組回測。依賴單向：`loading`（資料與宇宙、PIT 資格）、`portfolio`（訊號與投組引擎）→ `ledger`（交易明細）→ `timing`（執行時點）；`report`（報告組裝）→ `portfolio`；`runners`（入口編排）→ 其餘全部；另有 `benchmark`（TAIEX 報酬指數基準） |
| `src/qlab/agent/` | RD-Agent 整合：`rdagent_runner`（環境組裝與啟動）、`rdagent_instructor`（結構化輸出 backend）、`short_factor_proposal`、`rdatest`。其中 `BACKEND`、`QLIB_FACTOR_HYPOTHESIS_GEN` 以點分字串交給 RD-Agent 動態匯入，搬動模組時須同步（有測試守住） |
| `src/qlab/dataset/` | 資料集匯出與校驗：`export`（Qlib bin）、`export_h5`（daily_pv.h5）、`data_check` |
| `contracts/` | 跨語言契約：Schema、工作排程、指標定義、黃金樣本、OpenAPI（索引見 `contracts/README.md`） |
| `web/` | 前端（Preact + KLineChart）：`data/`（分塊解碼、快取、線條同步）、`indicators/`、`chart/`（繪圖、導覽、籌碼與比較疊圖、重播）、`ui/`、`backtest/`；只走 HTTP 契約 |
| `deploy/` | systemd unit、Caddyfile、環境變數範本與部署演練 |
| `data/` | raw／normalized／features／serve／run／logs，由程式產生，不入版控 |

看盤終端的設計與決策見 `docs/design/trading_terminal_architecture.md`（[ADR 0004](docs/decisions/0004-trading-terminal-architecture.md)）；部署、備份與除錯見 `docs/guides/operations.md`。

進行中的計畫見 `docs/plans/active/`。
