# 架構

台股量化研究資料管道與看盤終端，套件名 `kstock`，另含 `qlab` 子專案（Qlib + RD-Agent 因子研究）與 `web/` 前端。完整設計見 `docs/design/taiwan_stock_api_architecture_summary.md`，資料層與研究層分層見 `docs/design/layering_and_universe_design.md`。

```
adapters（TWSE／TPEx／ISIN 一覽表）→ normalizers → models/schema.py
  → MarketStore：PostgreSQL market schema（正本）＋ data/normalized/<table>/year=YYYY/data.parquet（快取）
  → DuckStore：view 直接 read_parquet(glob)，不落 .db 檔
  → features（技術指標）／ backtest（網頁與命令列的投組回測；engine.py 只給 qlab）
```

看盤終端（三個常駐行程加 PostgreSQL；collector 是行情與 `serve/` 的唯一寫入者）：

```
官方端點（TWSE／TPEx／公開資訊觀測站）→ ingest（閘門、audit、collector 鎖）→ PostgreSQL market ＋ data/normalized/
  → serving（復權因子、KBR1 分塊、目錄）→ data/serve/
  → server（登入、前端、分塊、API v2，都在 http://localhost:8010）→ web/
盤中（預設關閉）：證交所 MIS → live（API 程序內，有人看才輪詢、組 15 分K；收盤後只補查報價）→ SSE → web/
  └ 留檔 data/raw/mis/ ─ 收盤後 collector 的 intraday_bars 與官方日K 核對 → bars_15m
回測：server 寫入佇列（app.backtest_runs）→ backtest/worker（獨立行程）讀 data/normalized/ 計算 → 結果寫回同一張表
命令列回測（kbt）：strategy/<名稱>/ ＋ data/normalized/ → 同一份引擎 → data/backtests/（不連資料庫）
daemon 排程呼叫入庫與重建兩步；狀態寫 PostgreSQL ops schema，server 與 ops 讀它顯示燈號
使用者資料（帳號、自選、版面、線條、回測、偏好）在 PostgreSQL app schema，由 server 讀寫
```

## 模組職責

| 路徑 | 職責 |
|---|---|
| `src/kstock/adapters/` | TWSE／TPEx、ISIN 一覽表與公開資訊觀測站月營收的資料來源 Adapter；`intraday/` 是盤中與分K 來源（MIS、Fugle） |
| `src/kstock/normalizers/` | 成交量單位、價格還原等標準化 |
| `src/kstock/models/schema.py` | Normalized Schema（`TABLES`、`TABLE_DTYPES`） |
| `src/kstock/db/` | 最底層：PostgreSQL 連線池、交易、結構遷移（`migrations/`）、`pg_dump` 備份；只依賴 psycopg 與 `kstock.config` |
| `src/kstock/storage/` | 行情儲存：`market`（正本寫入，與 Parquet 快取檔同步、當機復原、核對）、`market_read`（單檔與跨標的查詢）、`parquet`（讀快取檔）、`duckdb`（查詢層） |
| `src/kstock/features/` | 技術指標 |
| `src/kstock/backtest/` | 投組回測：`panel/`（正本 → 交易日 × 標的矩陣、欄位可得時點）→ `blocks/`（策略積木與目錄、設定檢查）→ `sim/`（Numba 逐日撮合、績效指標）→ `optimize/`（參數搜尋、保留期與滾動驗證、折減後 Sharpe）→ `worker/`（常駐服務與報告組裝，`python -m kstock.backtest.worker`）。命令列工具 `kbt`：`strategy/`（策略類別、參數、`ta`、轉成積木、檢查有沒有偷看未來）→ `cli/`（設定檔、執行、存檔與報告），計算用同一份 `worker` 引擎。`engine.py` 是凍結的向量化引擎，只給 qlab 用 |
| `src/kstock/obs/` | 跨層的日誌、錯誤分類、指標、告警、健康規則；只依賴標準庫、`kstock.config` 與 `kstock.db` |
| `src/kstock/ingest/` | 每日工作本體：價量、籌碼、月營收、除權息、日曆、跨來源比對；品質閘門、audit、collector 鎖 |
| `src/kstock/live/` | 盤中行情：訂閱與排程、輪詢節流、記憶體組 15 分K、留檔（以上在 API 程序內），以及收盤後的核對入庫 `settle`（由 collector 執行） |
| `src/kstock/universe/` | 市值排名（`market_cap`：快照日收盤 × 同日發行股數，API 與 qlab 共用）、上市全市場清單、每週更新 |
| `src/kstock/serving/` | 由正本重建服務層：復權因子、KBR1 分塊、標的目錄與 meta；由服務層彙整多檔最後交易日行情（`quotes.py`） |
| `src/kstock/indicators/` | 指標正式實作（與前端 `web/src/indicators/` 共用黃金樣本）；不取代 `features/` |
| `src/kstock/userstate/` | 帳號與登入狀態（`accounts`）、每位使用者的自選、版面、線條、偏好與回測紀錄；先綁定使用者才能查；線條逐條存、有版本號 |
| `src/kstock/server/` | 唯一的對外入口（`python -m kstock.server`）：API v2（規格 `contracts/openapi.v2.json`）、`auth/`（把關與登入）、`static/`（前端與 K 線分塊）、`data`（依資料版本快取的查詢結果） |
| `src/kstock/daemon/` | 常駐排程（`python -m kstock.daemon`）：依 `contracts/jobs.json` 觸發、重試、補跑 |
| `src/kstock/ops/` | 維運 CLI：`status`、`jobs`、`logs`、`payload`、`rerun`、`alerts`、`rebuild-cache`、`user`（帳號管理） |
| `src/kstock/backfill*.py`、`coverage.py` | 歷史回補：官方全市場逐日表；`coverage` 產覆蓋率報告；`backfill_intraday` 以 Fugle 補 15 分K（選配） |
| `src/kstock/pipeline/`、`update.py` | 資料更新管道、增量更新 CLI |
| `src/qlab/` | 因子研究根層：`__main__`（CLI）、`config`、`factor_report`（因子清單與截面 IC）、`factor_analysis`（Qlib 原生路徑）、`universe`（`UniverseSpec`，宇宙語意單一來源） |
| `src/qlab/backtest/` | 因子投組回測。依賴單向：`loading`（資料與宇宙、PIT 資格）、`portfolio`（訊號與投組引擎）→ `ledger`（交易明細）→ `timing`（執行時點）；`report`（報告組裝）→ `portfolio`；`runners`（入口編排）→ 其餘全部；另有 `benchmark`（TAIEX 報酬指數基準） |
| `src/qlab/agent/` | RD-Agent 整合：`rdagent_runner`（環境組裝與啟動）、`rdagent_instructor`（結構化輸出 backend）、`short_factor_proposal`、`rdatest`。其中 `BACKEND`、`QLIB_FACTOR_HYPOTHESIS_GEN` 以點分字串交給 RD-Agent 動態匯入，搬動模組時須同步（有測試守住） |
| `src/qlab/dataset/` | 資料集匯出與校驗：`export`（Qlib bin）、`export_h5`（daily_pv.h5）、`data_check` |
| `contracts/` | 跨語言契約：Schema、工作排程、指標定義、黃金樣本、OpenAPI（索引見 `contracts/README.md`） |
| `web/` | 前端（Preact + KLineChart）：`data/`（分塊解碼、快取、線條同步；`account/` 是每人一份的本機資料與偏好同步）、`indicators/`、`chart/`（繪圖、導覽、籌碼與比較疊圖、重播）、`ui/`、`backtest/`（策略回測與歷史紀錄）、`research/`（qlab 報告，獨立入口）；只走 HTTP 契約 |
| `strategy/` | `kbt` 的策略，一個資料夾一個：`strategy.py`（買賣規則）＋`config.toml`（股票、期間、成本）。只有 CLI 會載入；`volume_change_5d/` 是 qlab 的因子與舊報告 |
| `deploy/` | 使用者層 systemd unit、`install.sh`（安裝與升級）、環境變數範本、部署演練 |
| `data/` | raw／normalized／features／serve／run／logs，由程式產生，不入版控；行情與使用者資料的正本在 PostgreSQL，不在這裡 |

看盤終端的設計與決策見 `docs/design/trading_terminal_architecture.md`（[ADR 0004](docs/decisions/0004-trading-terminal-architecture.md)、[0014](docs/decisions/0014-single-release-postgres.md)）；部署、備份與除錯見 `docs/guides/operations.md`。

進行中的計畫見 `docs/plans/active/`。
