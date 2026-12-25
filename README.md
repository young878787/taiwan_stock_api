# kstock — 台股量化研究資料管道與看盤終端

從證交所、櫃買中心的官方端點每日採集全市場行情，存進 PostgreSQL 長期保存，供回測、因子研究與看盤網站使用。

```
官方端點 → Adapter → Normalized Schema → PostgreSQL（正本）＋ Parquet（快取）
  ├→ DuckDB → 回測、因子研究（qlab）
  └→ 預建 K 線分塊 → API v2 → 看盤網站（web/）
```

模組職責見 [ARCHITECTURE.md](ARCHITECTURE.md)，設計見 [總體架構](docs/design/taiwan_stock_api_architecture_summary.md) 與 [看盤終端](docs/design/trading_terminal_architecture.md)。

## 快速開始

需要 Python ≥ 3.11、[uv](https://docs.astral.sh/uv/getting-started/installation/) 與 PostgreSQL 16。

```bash
cp .env.example .env   # 填資料庫帳密
uv sync                # 建立虛擬環境並安裝依賴（含 dev: pytest）
uv run pytest          # 全部測試（離線；自己起拋棄式資料庫，不碰正式的）
```

建立資料庫與帳號見[維運手冊 §2](docs/guides/operations.md#2-安裝)。

## 看盤終端（K 線、繪圖、回測）

正式版只有一個入口 http://localhost:8010，前端、K 線分塊與 API 都由同一個程序送出，要登入才能使用：

```bash
uv run python -m kstock.ops user add <名稱> --admin   # 建立第一個帳號（密碼互動輸入）
deploy/install.sh                                     # 建置前端、安裝使用者層服務並啟動
```

| 指令 | 用途 |
|---|---|
| `uv run python -m kstock.daemon` | 常駐採集：依 `contracts/jobs.json` 每日抓官方資料、重建服務層 |
| `uv run python -m kstock.backtest.worker` | 回測服務：從佇列一次取一件計算（正式版由 systemd 常駐） |
| `uv run python -m kstock.ops status` | 燈號、各工作最近一次結果；另有 `jobs`、`logs`、`payload`、`rerun`、`alerts` |
| `uv run python -m kstock.backfill --dry-run` | 官方全市場歷史回補的請求量與時間預估（見[回補指南](docs/guides/backfill.md)） |
| `pnpm -C web lint && pnpm -C web test && pnpm -C web build` | 前端檢查；`pnpm -C web test:e2e` 跑 Playwright |

操作習慣比照常見的圖表終端。在圖上按 `?` 看全部快捷鍵，常用的有：

| 操作 | 按鍵 |
|---|---|
| 換標的、週期 | 直接打字（`2317`、`1w`），或 `Ctrl+K` |
| 新增指標 | `/` |
| 跳到日期、重設圖表 | `Alt+G`、`Alt+R` |
| 趨勢線、水平線、垂直線 | `Alt+T`、`Alt+H`、`Alt+V` |
| 復原、重做（線條；剛移除的自選、指標、副圖也能復原） | `Ctrl+Z`、`Ctrl+Y` |

三大法人與融資融券在指標對話框的「籌碼」；比較、K 棒重播在頂欄。比較用收盤價計算，未含息。

### 命令列回測（kbt）

策略寫成 Python 檔、股票與期間寫在 `config.toml`，用法類似 Freqtrade。只讀本機行情，不需要登入、網頁或資料庫連線：

```bash
uv run kbt new my_idea        # 建立 strategy/my_idea/（附註解，馬上能跑）
uv run kbt run my_idea        # 回測，結果存到 data/backtests/
uv run kbt optimize my_idea   # 參數最佳化，主數字是樣本外績效
uv run kbt compare last <另一份編號>
```

用法、欄位說明與限制見[使用手冊](docs/guides/backtest_cli.md)。

### 市值前 100 名企業

```bash
# $J 是登入後的 Cookie 檔，取得方式見維運手冊 §7
curl -b "$J" "http://localhost:8010/api/v2/universe/market-cap?limit=100"                    # 最新
curl -b "$J" "http://localhost:8010/api/v2/universe/market-cap?date=2015-06-30&market=OTC"   # 指定日期、只看上櫃
```

- 上市櫃普通股（不含 ETF、特別股、存託憑證），市值＝收盤價（原始價）× 同一天的發行股數，單位新臺幣元。
- `date` 取該日（含）以前最近的快照，實際日期看回應的 `as_of`；歷史快照每月一個（月底交易日）。`limit` 1～500，`market` 為 `all`／`TSE`／`OTC`。
- 資料要先回補（`kstock.backfill`，含 `issued_shares`）；行情不完整時回 503，不給殘缺的名單。
- 回測請用 `membership()` 的逐時點名單，不要拿最新名單回測過去（[ADR 0009](docs/decisions/0009-market-cap-universe.md)）。

### 跨標的查詢與下載

```bash
curl -b "$J" "http://localhost:8010/api/v2/query/bars?start=2026-12-24&end=2026-12-24&sort=-turnover_twd&limit=50"   # 單日全市場
curl -b "$J" "http://localhost:8010/api/v2/query/bars?symbols=2330,2317&start=2020-01-01&limit=5000&format=csv" -o bars.csv   # 多檔區間，CSV
curl -b "$J" "http://localhost:8010/api/v2/query/chips?kind=institutional&symbols=2330&start=2026-12-01"             # 籌碼
```

- 不帶 `symbols` 時 `start` 與 `end` 必須是同一天。篩選例：`filter=volume_shares:gte:1000000`，可重複。
- 每頁預設 1,000 列、最多 5,000 列；下一頁帶 `cursor`（JSON 的 `next_cursor`，CSV 在 `X-Next-Cursor` 標頭）。每人同時最多 2 個查詢。

安裝、升級、備份還原與除錯見[維運手冊](docs/guides/operations.md)。

## 目錄結構

| 路徑 | 說明 |
|---|---|
| `src/kstock/adapters/` | TWSE／TPEx 與 ISIN 一覽表的資料來源 Adapter |
| `src/kstock/normalizers/` | 成交量單位、價格還原等標準化 |
| `src/kstock/storage/` | 行情正本（PostgreSQL）、Parquet 快取檔、DuckDB 查詢層 |
| `src/kstock/features/` | 技術指標（回報率、MA、RSI 等） |
| `src/kstock/backtest/` | 投組回測（積木、模擬、網頁的常駐服務、命令列工具 `kbt`），以及 qlab 用的向量化引擎 |
| `strategy/` | `kbt` 的策略：一個資料夾一個策略（`strategy.py`＋`config.toml`）；`volume_change_5d/` 是 qlab 的因子與舊報告 |
| `src/kstock/pipeline/` | 資料更新管道（下載 → 標準化 → 寫入） |
| `src/kstock/{db,obs,ingest,live,serving,indicators,userstate,server,daemon,ops}/` | 看盤終端的後端，職責見 [ARCHITECTURE.md](ARCHITECTURE.md) |
| `web/`、`contracts/`、`deploy/` | 前端、跨語言契約、部署範本 |
| `docs/` | 設計、操作指南、決策（ADR）、流程圖與計畫書 |
| `tests/` | 全部離線：HTTP 用錄製樣本，資料庫用拋棄式叢集 |
| `data/` | raw / normalized / features（由程式產生，不入版控） |

## 標準 Schema（NORMALIZED 層）

統一輸出欄位（`src/kstock/models/schema.py`）：

- `daily_bar`：symbol, market, date, open/high/low/close, volume_shares, turnover_twd, trade_count, source
- `hourly_bar`：同 daily_bar 欄位，但 `date` 為 naive Datetime（台北時間的小時開始）；只剩舊資料，已停止更新
- `instrument`：symbol, name, market, industry, list_date, delist_date, status
- `institutional` / `margin`：見 schema.py

成交量一律標準化成 **股（volume_shares）**，策略只讀這個欄位。

## 環境變數

| 變數 | 用途 |
|---|---|
| `TWSE_BASE_URL` | TWSE OpenAPI（公開，無需金鑰） |
| `SHIOAJI_KEY` / `SHIOAJI_SECRET` | 第二階段使用，先保留 |
| `KSTOCK_DATA_DIR` | 資料根目錄（預設 `./data`） |
| `KSTOCK_DB_HOST`／`_PORT`／`_NAME`／`_USER`／`_PASSWORD` | PostgreSQL 連線；密碼必填（視同金鑰） |
| `KSTOCK_BACKUP_DIR` | 每日備份位置；預設與資料庫同一顆硬碟，建議改到別處 |

其餘部署用變數見 `deploy/env.example`。

## AI 因子研究（qlab 子專案：Qlib + RD-Agent）

`src/qlab/` 與本套件共用 venv、`.env` 與 `data/`，把 normalized daily 轉成 Qlib bin 格式後進行 AI 因子分析（Alpha158 + LightGBM、RD-Agent 因子自動演化）。安裝、金鑰（支援 **OpenRouter** / DeepSeek / OpenAI）與使用說明見 **`docs/guides/qlab_setup.md`**。

一般作業不需要 qlab 的 AI 依賴。要執行下列研究功能時，再明確安裝：

```bash
uv sync --group ai
```

```bash
uv run python -m qlab export     # data/normalized/daily → data/qlab/qlib_data（Qlib bin 格式）
uv run python -m qlab ic --start 2021-01-01 --end 2026-08-26   # Alpha158 + LightGBM IC 分析
uv run python -m qlab rdagent quant   # RD-Agent（需 Docker + LLM 金鑰）

# fin_factor 因子演化（台股 daily_pv.h5；金鑰由 .env 自動注入）
uv run python -m qlab export-h5                    # 台股日K → daily_pv.h5（正式版 + debug 20 檔）
uv run python -m qlab export-tw100                 # 切出代碼前 100 檔 → factor_source_data_tw100/（code_first_n 正式口徑）
uv run python -m qlab rdagent fin_factor --universe tw100   # 演化宇宙=前 100 檔（與回測口徑一致）
uv run python -m qlab rdagent fin_factor --universe tw100 --guidance short
                                                   # 假設性引導：做空導向（高值→未來跌；
                                                   # 禁止 volume_change_5d 反向與既有因子翻版，
                                                   # 見 qlab/agent/short_factor_proposal.py）
uv run python -m qlab factor-report --fwd-days 5   # 因子清單 + 截面 Rank IC → data/qlab/factor_report.md
uv run python -m qlab backtest --top-symbols 100 --direction short
                                                   # 做空回測（top 訊號、報酬取負、含成本淨值）
```

## 使用範例

```python
from kstock.config.settings import settings
from kstock.adapters.twse import TWSEAdapter
from kstock.storage.market import MarketStore
from kstock.storage.duckdb import DuckStore
from kstock.pipeline.daily import DailyUpdatePipeline

store = MarketStore(settings.data_dir)
pipeline = DailyUpdatePipeline(adapter=TWSEAdapter(), store=store, duck=DuckStore(settings))
pipeline.run(symbols=["2330"], start_date="2026-11-01", end_date="2026-12-24")   # 逐檔按月抓，大量歷史請用 kstock.backfill

duck = DuckStore(settings)
duck.register_views()
df = duck.query("SELECT * FROM daily WHERE symbol='2330' ORDER BY date DESC LIMIT 5")
```

三大法人與融資融券由每日排程以官方全市場表寫入（`kstock.ingest.chips`），單位一律是股，由 DuckDB 查詢。

### 選股宇宙（採集清單 / collection manifest）

```python
from kstock.universe.twse_whole_market import WholeMarketQuotes, select_top_liquid

quotes = WholeMarketQuotes()
frames = quotes.fetch_recent_days(sample_days=5)     # 近 5 個交易日全市場報表（TWSE）
top = select_top_liquid(frames, n=300)               # 依日均成交金額排名（排除 ETF、低價股）
top.write_csv("data/universe/top_liquidity_300.csv")
```

> **宇宙語意分工**（詳見 `docs/design/layering_and_universe_design.md`）：`data/universe/`
> 下的清單是**採集範圍 manifest**（如 top_liquidity_300.txt），
> 不是回測宇宙；回測宇宙由 `qlab.universe.UniverseSpec` 定義（`code_first_n` 正式口徑），
> 兩者不得混用。歷史宇宙回推（含下市候選清單）見「歷史宇宙回推」段。

```bash
uv run python -m kstock.instruments                   # 證交所 ISIN 一覽表 → instrument 參考表（單檔 upsert）
uv run python -m kstock.universe_history --start 2008-01-01 --sleep 5   # MI_INDEX 月抽樣 + 官方終止上市清單 → manifest
```

資料品質：`clean_daily(df)` 可在 ML 訓練前移除停牌等無效價格列；
OHLC 一致性檢查含四捨五入容差（≤ max(0.06 元, 0.2%×價格)）。

### ML 特徵管線（FEATURE 層）

```python
from kstock.features.ml import build_ml_features
from kstock.storage.parquet import ParquetStore

store = ParquetStore()
feat = build_ml_features(
    store.read_normalized("daily"),
    store.read_normalized("institutional"),
    store.read_normalized("margin"),
)
store.write_feature("ml_daily_v1", feat)   # -> data/features/ml_daily_v1.parquet
```

20 欄特徵：動能（return_1d/5d/20d、ma 比值）、波動、量比、RSI_14，
籌碼（外資/投信/三大法人淨買張數與淨買比率、融券增減率），以及**無洩漏**標籤 `label_ret_1f`。
所有欄位僅用當日（含）以前資訊。
