# 設計文件：台股看盤／繪圖／回測 Web 終端——目標架構定案

- 狀態：**定案（2026-12-21）**：使用者 2026-12-21 確認 §13 全部採建議值，並追加「常駐採集服務＋監控」與「日誌分類保存的除錯架構」（D10–D12）；決策理由見 [ADR 0004](../decisions/0004-trading-terminal-architecture.md)。**WP0 契約已實作（2026-12-21）**：`contracts/`、`tests/contracts/`；其餘 WP 的程式已於 2026-12-22 完成（[實作計畫](../plans/completed/2026-12-21-trading-terminal-implementation.md)；M1、M2 尚未驗收），看盤前端兩期改版於 2026-12-23 完成（[ADR 0010](../decisions/0010-terminal-ui-upgrade.md)、[ADR 0011](../decisions/0011-terminal-ux-phase2.md)）。**歷史回補改以官方全市場表為主（2026-12-21，[ADR 0008](../decisions/0008-official-history-sources.md)）**：D1、D10（價量拆兩段）、WP-A0／A4、§12 已同步。**單一正式版、使用者帳號、狀態與行情改存 PostgreSQL（2026-12-25，[ADR 0014](../decisions/0014-single-release-postgres.md)）**：§3.2、§4、D2、D9～D11 已同步；§1 盤點、§9～§11 的交付物與工作包、§13 的拍板是當時的紀錄，保留原文。
- 建立日期：2026-12-21
- 定位：鎖定**目標、邊界、契約、交付物、工作分解**。實作細節由各 WP 的 agent 依本檔契約自行決定；契約（§6）改動須回到本檔並經使用者同意。
- 相關：[總體架構](taiwan_stock_api_architecture_summary.md)、[分層與宇宙治理](layering_and_universe_design.md)、[盤中資料計畫](../plans/active/2026-12-17-realtime-update-plan.md)

---

## 0. 一句話目標

> 在自有伺服器上，做一個**載入極快**、可**看盤＋畫線＋即時重算指標＋規劃交易＋檢視回測**的台股 Web 終端；資料由伺服器每日從證交所／櫃買中心官方端點自動入庫，**全市場、至少 10 年（目標 2008 起）**，以 FastAPI 統一對外，讓後續回測與指標擴充只需「加一個模組、掛一條路由」。

本專案是同類型產品（圖表終端）的自有實作。版面配置、操作方式與快捷鍵可對齊業界習慣；**不使用任何既有產品的名稱、標誌、圖示、配色或專有圖表函式庫**（[ADR 0010](../decisions/0010-terminal-ui-upgrade.md)）。

---

## 1. 現況盤點（可重用 vs 缺口）

盤點日 2026-12-21；重現指令：

```bash
uv run python -c "import duckdb;print(duckdb.sql(\"select count(*),count(distinct symbol),min(date),max(date) from read_parquet('data/normalized/daily/*/*.parquet')\").fetchall())"
uv run pytest --collect-only -q | tail -1
```

| 項目 | 現況 | 對本專案的意義 |
|---|---|---|
| daily | 1,260,047 列、444 檔、2008-01-02 ~ 2026-12-17，**100% 來源 FinMind**、原始價未復權；**444 檔全為上市（`market='TSE'`），無上櫃** | 與官方抽樣 0 差異（ADR 0008），可直接當底稿；但只涵蓋「流動性前 300 + 下市回補」，**非全市場**，上櫃需從零回補 |
| institutional / margin | 300 檔、2021 起 | 籌碼副圖可用，歷史不足 10 年 |
| instrument | 3,148 檔（TSE 1,624／OTC 1,137／EMG 387） | 搜尋清單的來源 |
| hourly | Yahoo、20 檔、量能不可靠 | **不用於終端**（AGENTS 已註明） |
| 儲存 | Parquet（年分區、原子寫入、`(symbol,date)` 冪等）+ DuckDB view | 保留；缺「服務層」（給前端的快取格式） |
| 增量更新 | `kstock.update`（FinMind 逐檔）；無排程、無交易日曆 | 每日主路徑要改成官方全市場一次抓 |
| TWSE | `TWSEAdapter`（逐檔逐月）、`WholeMarketQuotes`（MI_INDEX 一日全市場）、`STOCK_DAY_ALL` | MI_INDEX 可直接升格為每日主路徑 |
| TPEx | **已解（2026-12-21 實測）**：新版網站 `www/zh-tw/afterTrading/dailyQuotes` 等免金鑰端點，行情 2007-04-23 起（[ADR 0008](../decisions/0008-official-history-sources.md)） | 尚無 adapter；WP-A0 錄製樣本 |
| 指標 | `features/technical.py`（SMA、RSI 以 ewm 近似且補 50、量比） | **定義與看盤慣例不同**，不能直接拿來對齊前端（見 D6） |
| 回測 | `kstock/backtest/engine.py`（向量化、t 收盤訊號 t+1 生效）、`qlab/backtest/`（因子投組、淨績效、TAIEX TRI 基準、PIT） | 回測核心已具備，缺「參數化入口 + 結果 API」 |
| FastAPI | 只有作業支線的日K 增刪改查（v1；2026-12-25 已刪除） | **不擴充**，新服務另起 v2（見 D9） |
| 前端 | 無 | 全新 |
| Shioaji | 設定欄位保留、無實作、未安裝、憑證空 | 輔助來源，需使用者提供憑證與同意加依賴 |
| 治理 | 程式檔 ≤ 800 行、單資料夾 ≤ 10 個程式檔、ruff/ast-grep、248 個離線測試 | WP 分檔時必須遵守 |

---

## 2. 產品目標與成功標準

### 2.1 使用情境（v1 必須成立）

1. 打開網頁 → 直接看到上次的標的與版面，K 線、成交量、已存的線條全部就位。
2. 輸入代碼或名稱（`2330`、`台積`）→ 切換標的，10 年以上日K 可無縫左拉。
3. 日／週／月切換；原始價／前復權切換（除息缺口消失）。
4. 加 EMA、SMA、MACD、RSI、KD、BOLL、VOL；改參數**當下**重算重繪。
5. 畫趨勢線、水平線、射線、平行通道、費波納契回撤、矩形、文字、**多空部位規劃工具**（進場／停損／目標＋風險報酬比、以張計的部位與金額）。線條自動存檔、跨裝置還原。
6. 自選股清單、多版面。
7. 選一個策略模板（例：EMA 交叉、MACD 翻正）設定參數 → 送出回測 → 看淨值曲線 vs TAIEX 含息報酬指數、MDD、換倉、**含成本**年化，以及 K 線上的進出場標記。
8. 檢視既有 qlab 因子回測結果（報告與交易明細）。

### 2.2 可量測的成功標準

| # | 標準 | 量測方式（WP 驗收時實測，不是承諾值） |
|---|---|---|
| S1 | 全市場上市櫃普通股 + ETF + 大盤指數，2008-01-02 起日K，含已下市股 | DuckDB 計數對照 instrument 與下市 manifest；覆蓋率報告 |
| S2 | 交易日 T 的開高低收於 T 日 15:00 前入庫並可在前端看到；最終成交量（含零股、盤後定價、鉅額）T 日 18:30（之前顯示暫值並標示，ADR 0008）；法人 T 日 17:00、融資券 T 日 22:00 | 排程 log 時間戳 |
| S3 | 與官方逐筆一致：收盤價誤差 0、成交股數誤差 0 | 每日交叉校驗報告（§8） |
| S4 | 效能預算全部達標 | §7 量測腳本 |
| S5 | 前端指標與後端 Polars 指標數值一致（相對誤差 ≤ 1e-9） | 黃金樣本對照測試（D6） |
| S6 | 回測結果可重現：同 StrategySpec + 同資料版本 → 同數字 | 回測結果帶 `data_version` 與 spec hash |
| S7 | 採集服務常駐、自我恢復：`kill -9` 後 ≤ 30 s 由 systemd 拉起；停機 N 天後重啟自動補齊缺漏交易日；任一工作失敗 ≤ 5 分鐘出現在狀態頁與告警 | 演練腳本（WP-G）+ `kstock.ops status` |
| S8 | 任一失敗可由 `run_id` 追到：完整日誌、錯誤分類、原始回應現場檔 | 故障演練：注入上游格式變更，依除錯 SOP 走完一次 |

---

## 3. 範圍邊界

### 3.1 v1 做

- 全市場日K（上市 TSE、上櫃 OTC、ETF、TAIEX、櫃買指數）、除權息事件、三大法人、融資融券。
- **常駐採集服務**（內建排程、啟動補跑、看門狗）、交易日曆、品質閘門、交叉校驗。
- **監控與告警**（狀態頁、`/metrics`、webhook）、**分類結構化日誌**與除錯工具 `kstock.ops`。
- 服務層（預建二進位分塊 + 快取策略）、FastAPI v2。
- Web 終端：K 線、週月重採樣、復權切換、§2.1 列出的指標與繪圖工具、自選股、版面、線條持久化與多裝置同步、K 棒重播（日K 歷史練盤，[ADR 0010](../decisions/0010-terminal-ui-upgrade.md)）。
- 回測：單標的 StrategySpec 模板回測（伺服器執行）、qlab 結果檢視。

### 3.2 v1 不做（明確排除）

| 不做 | 理由 |
|---|---|
| 下單、帳務、自動交易 | 風險與合規面另案處理；Shioaji 在本案只做「資料」 |
| 對外公開、SaaS 部署、細到個別功能的權限 | 只給家中成員使用；帳號由管理者建立，分管理者與一般使用者兩級（ADR 0014） |
| 自訂腳本語言（類 Pine） | 成本高；先以 StrategySpec（JSON）+ Python 外掛擴充 |
| 權證、期貨、選擇權、興櫃 | 權證數萬檔且短命，會灌爆宇宙；期權結構不同，另立表 |
| 全市場 tick 收錄 | 量體與授權問題；盤中僅限自選清單（M3） |
| 行動 App、社群功能 | 非核心 |
| Grafana／ELK／Airflow 等外部維運平台 | 單機過重；以 JSONL + DuckDB 查詢、`/metrics` 預留介接即可 |
| 使用任何非開源授權的商用圖表函式庫 | 授權與鎖定風險 |

### 3.3 延後（v1 之後，架構先預留接口）

- M3：Shioaji 分K（自選清單）、新聞／重大訊息面板、跨來源驗證。
- 盤中圖與即時推播已於 2026-12-23 以 MIS＋SSE 提前完成（[ADR 0012](../decisions/0012-intraday-in-api-process.md)）。
- M4：價格警示、投組層級回測參數化 UI。

---

## 4. 目標架構

```mermaid
flowchart TD
    Twse[["TWSE 官方端點"]]
    Tpex[["TPEx 官方端點"]]
    Finmind[["FinMind（校驗、補洞）"]]
    Shioaji[["Shioaji（輔助）"]]
    Ingest["kstock.daemon 常駐採集<br/>排程 → kstock.ingest"]
    Logs[("data/logs<br/>分類 JSONL 日誌")]
    Ops[("PostgreSQL ops<br/>工作紀錄／告警")]
    Gate{"品質閘門<br/>通過？"}
    Market[("PostgreSQL market<br/>行情正本")]
    Parquet[("Parquet 快取<br/>data/normalized")]
    Quarantine["❌ 隔離＋告警<br/>不覆寫正本"]
    Serving["kstock.serving<br/>預建 KBR1 分塊"]
    Chunks[("服務分塊<br/>data/serve")]
    Duck[("DuckDB view")]
    UserDb[("PostgreSQL app<br/>帳號／自選／版面／線條")]
    Api["kstock.server<br/>登入、前端、分塊、API v2"]
    Jobs["回測工作<br/>kstock.backtest / qlab"]
    Web["Web 終端<br/>web/（Vite + TS）"]

    Twse --> Ingest
    Tpex --> Ingest
    Finmind --> Ingest
    Shioaji -.-> Ingest
    Ingest --> Gate
    Gate -- "通過" --> Market
    Market --> Parquet
    Market -- "單檔與跨標的查詢" --> Api
    Gate -- "不通過" --> Quarantine
    Parquet --> Serving
    Serving --> Chunks
    Parquet --> Duck
    Duck --> Api
    Duck --> Jobs
    Jobs --> Api
    UserDb --> Api
    Chunks --> Api
    Api --> Web
    Ingest -.-> Logs
    Ingest -.-> Ops
    Ops --> Api
```

分層與依賴方向（只能往下依賴）：

```
web（前端）           ── 只透過 HTTP 契約（§6）取資料，不知道 Parquet 的存在
server（FastAPI v2）  ── 組裝層：只呼叫 serving / indicators / backtest / userstate 的公開函式
serving | indicators | backtest | userstate
daemon                ── 常駐排程：呼叫 ingest / serving，寫 ops schema；**行情唯一寫入者**
ingest                ── 只經 MarketStore 寫行情；不知道前端
obs（跨層）           ── 日誌、執行脈絡、告警、指標；所有層都可依賴，它不依賴任何業務模組
adapters / normalizers / models.schema / storage
db                    ── 最底層：PostgreSQL 連線、交易、結構遷移、備份
```

---

## 5. 關鍵設計決策

每條寫「決定／理由／放棄了什麼」。拍板後原文搬進 ADR 0004。

### D1 資料來源分工與優先序

官方端點的路徑、參數、欄位、單位與歷史深度見 skill `twse-api` 的 [端點清單](../../.claude/skills/twse-api/references/endpoints.md)（2026-12-21 實測）；歷史回補改走官方的理由見 [ADR 0008](../decisions/0008-official-history-sources.md)。

| 用途 | 主 | 輔 | 說明 |
|---|---|---|---|
| 每日上市價量 | TWSE `MI_INDEX`（一日全市場 1 次請求） | — | 已有 `WholeMarketQuotes`；成交量分段補齊，見 D10 `prices`／`prices_final` |
| 每日上櫃價量 | TPEx `afterTrading/dailyQuotes`（一日全市場 1 次請求，約 2 MB，含權證） | TPEx OpenAPI `tpex_mainboard_daily_close_quotes`（只有最新一天） | 2026-12-21 實測免金鑰可用 |
| 歷史回補 | **官方逐日全市場表**：上市 2004-02-11 起、上櫃 2007-04-23 起；v1 目標仍為 2008 起（Q4） | FinMind（校驗、補洞） | 每交易日每表 1 次請求；上市每分鐘 ≤10 次，2008 起 4 張表約 31 小時，checkpoint 續跑 |
| 除權息 | TWSE `TWT49U`、TPEx `bulletin/exDailyQ`（皆可一次查一年） | FinMind 股利表 | 用於復權因子（D3）；TWT49U 股利資料 2003-05-05 起 |
| 三大法人 | TWSE `T86`（2012-05-02 起；更早用 `TWT38U`／`TWT44U`／`TWT43U` 三表合併）、TPEx `insti/dailyTrade`（2014-12-01 起） | FinMind | **上櫃 2008-01～2014-11 官方查不到**，由 FinMind 補（`source='finmind'`），覆蓋率報告標註 |
| 融資融券 | TWSE `MI_MARGN`、TPEx `margin/balance`（單位皆為張，adapter ×1000） | FinMind | 2008-01-02 可查 |
| 指數 | TWSE `MI_INDEX` 的價格與報酬指數表（每日）、`TAIEX/MFI94U` 報酬指數（按月，2003-01-02 起）、`TAIEX/MI_5MINS_HIST`；TPEx `indexInfo/inx` | FinMind | qlab 基準改官方來源屬另案（ADR 0008 第 6 條） |
| 交易日曆 | TWSE 休市日公告 | 實際有無成交 | 區分「休市」與「抓取失敗」 |
| 上市名單（逐日） | 回補時各日全市場表上的代號 | `universe_history` 月抽樣 | 下市日以官方「終止上市」清單為準；代碼重用依存在區間裁切 |
| 分K／盤中／交叉驗證 | Shioaji | — | M3；需憑證 |
| 重大訊息 | 公開資訊觀測站 `ajax_t51sb10`（全市場依日期，上市 `KIND=L`／上櫃 `KIND=O`，2001 年起可查）；當日另有證交所 OpenAPI `opendata/t187ap04_L` | — | 官方；查詢結果分頁，取法由 WP-A0 確認 |
| 媒體新聞 | 無官方來源 | FinMind 新聞資料集（選配） | 只存標題、時間、來源、連結（著作權）；Shioaji 據目前了解不提供新聞 API，需 WP-I 依官方文件確認 |

**同鍵優先序**：`twse = tpex > finmind > shioaji`。現行 `ParquetStore.write_normalized` 是 `keep="last"`，事後的 FinMind 回補會蓋掉官方值 → WP-A1 改成依 `source` 優先序合併（同優先序才 last-wins）。官方回補會依此蓋過既有 FinMind 列（抽樣 0 差異，價格不跳動），被蓋過的列數記 `audit`。

**官方值會在發布後修正**：成交量會分段補齊（D10）；三大法人疑似也會更正（2026-12-17 抽樣 299 檔有 24 檔與庫內 FinMind 不同，2026-08-26 抽樣 300 檔則 0 差異）。最終值以次一交易日重抓為準（`cross_check`）。

放棄：
- 以 FinMind 為每日主路徑：600 請求/小時的免費額度撐不起全市場 × 3 表。
- 以 FinMind 為歷史主回補：官方逐日表已涵蓋 2008 起，請求數少兩個數量級；FinMind 只剩 2008～2014-11 上櫃法人這個洞要補。
- 逐檔端點 `STOCK_DAY`：只到 2010-01-04，請求數又是逐日表的數十倍。

### D2 儲存：PostgreSQL 正本 + Parquet 快取 + 衍生服務層

> 2026-12-25 改（[ADR 0014](../decisions/0014-single-release-postgres.md)）。原決定是 Parquet 正本加 SQLite 使用者狀態、不引入 PostgreSQL，理由見 ADR 0004。

- **行情正本是 PostgreSQL 的 `market` schema**；`data/normalized/` 的 Parquet 是同一次寫入產生的快取，qlab、回測、因子研究照舊讀它。寫入一律經 `MarketStore`：① 依來源優先序算出新增與更新列 → ② 寫好 Parquet 暫存檔並算雜湊 → ③ 一個交易寫入資料列與雜湊（`market.partition_state`） → ④ 暫存檔換成正式檔。中斷後由雜湊發現不符並重建；`weekly_refresh` 每週全量核對。
- 行情表：`adj_event`（除權息事件，鍵 `(symbol, ex_date)`，`kind` 值域同 `symbol_meta.schema.json`）、`calendar`（交易日，鍵 `(date, market)`）、`index_daily`（指數日K，鍵 `(index_id, date)`；加權／櫃買含開高低收，報酬指數只有收盤；ADR 0008 第 6 條的報酬指數存這裡）。依 AGENTS 規則同步 `TABLES`、`TABLE_DTYPES`、`DuckStore.register_views`。
- 市值排名另加 `issued_shares` 表（發行股數，單位股，鍵 `(symbol, date)`；上市 `MI_QFIIS`、上櫃 `dailyQuotes`）。
- 分K 另加 `bars_15m` 表（鍵 `(symbol, date)`，`date` 為 K 棒開始的台北時間，來源優先序 `fugle > mis`；只供看盤，不進回測）。盤中快照留檔在 `data/raw/mis/`，由 API 程序寫、`intraday_bars` 工作核對官方日K 後入庫（ADR 0012）。
- **服務層** `data/serve/` 是可隨時刪掉重建的衍生物（D4）。
- **使用者資料**（帳號、登入狀態、自選、版面、線條、偏好、回測紀錄）放 `app` schema，API 寫；個人資料的主鍵都含 `user_id`，存取層先綁定使用者才能查。**維運狀態**（`job_run`、`alert`、`daemon_state`、回補進度等）放 `ops` schema，由 collector 與維運 CLI 寫，API 只在盤中請求達每日上限時寫一則告警。
- 結構以編號 SQL 檔遷移（`src/kstock/db/migrations/`），版本記在 `public.schema_version`；資料庫比程式新時拒絕啟動。
- 備份：`database_backup` 每日 `pg_dump` 使用者資料與維運狀態（留 7 份），每週加備行情（留 4 份）。
- 放棄：ORM（SQL 量不大）；Redis（登入狀態查資料庫中位數 0.03 ms，不快取停用才會立即生效）；讓 qlab 與回測改讀資料庫（掃整表 Parquet 較快，也不必依賴資料庫在線）。

### D3 復權：正本只存原始價，因子分開提供

- 正本 `daily` 永遠是**原始價**（與券商報價、交易規劃一致）。
- 復權因子由 `adj_event` 計算：除權息日 `f = 前日收盤 / 除權息參考價`，累乘得序列。
- 前端預設顯示**原始價**，可切**前復權**（最新價＝真實價，歷史向下調整）；回測一律依 AGENTS 規則用**向後復權含息報酬**。
- 服務層**分塊只放原始價**，因子以小檔另送——新的除息事件只讓因子檔失效，不會讓 10 年的價格分塊失效（D4 快取才成立）。
- 已知限制沿用 AGENTS：減資／分割的殘留跳動，`adj_event` 需涵蓋減資（WP-A3 驗收列出案例）。

### D4 傳輸格式與快取：預建二進位分塊 + 內容雜湊檔名

- 每檔兩塊：`tail`（去年 1/1 至今，約 250–500 根，每日重建）、`hist`（更早全部，只在跨年或資料更正時重建）。
- 檔名含內容雜湊 → `Cache-Control: private, immutable, max-age=1y`；瀏覽器另存 IndexedDB。
- 每檔一個小的 `meta`（JSON，帶 ETag）：分塊 URL、復權因子、基本資料。前端流程：`meta` → `tail`（先畫）→ `hist`（背景補，左拉時已在）。
- 格式 **KBR1**（§6.2）：欄式、little-endian、TypedArray 零拷貝解碼，價格以「分」存 int32（台股最小跳動 0.01 元，可精確表示；建置時驗證往返精確，不精確即視為資料異常擋下）。
- 同一份資料另提供 JSON（除錯與程式呼叫），直接查 PostgreSQL 主鍵索引；日K、籌碼、市值、報價與跨標的查詢的回應依「參數＋資料版本」快取在 API 記憶體（總量上限 128 MB），資料版本一換就失效。
- 前端 `web/dist`、K 線分塊與 `/api` 都由同一個 API 程序送出（預壓 `.br`，`kstock.server.static`）；資料回應大於 1 KB 時 gzip。
- 放棄：Arrow IPC（JS 端函式庫體積大，與「最快載入」衝突）；即時查 DuckDB 回 JSON（每次切換都要掃描＋序列化）。

### D5 前端技術

| 層 | 選擇 | 理由 |
|---|---|---|
| 建置 | Vite + TypeScript（strict） | 快、產物小、agent 熟悉 |
| UI | Preact + Signals | React 相容 API（agent 好寫）、runtime 約 4 KB |
| 圖表 | **KLineChart**（Apache-2.0） | 內建繪圖 overlay（線段、射線、通道、費波納契等）與自訂指標介面，免從零做繪圖引擎；以 `ChartPort` 介面包一層，日後可換 |
| 本地快取 | IndexedDB（idb-keyval 等輕量包） | 分塊與清單離線命中 |
| 測試 | Vitest（單元、指標對齊）、Playwright（E2E、效能量測） | |
| 套件管理 | pnpm | |

放棄：TradingView Lightweight Charts（體積更小，但**無內建繪圖工具**，畫線要自己做，工期最大）；任何需申請授權的商用圖表庫。

### D6 指標：前後端雙實作，以「指標目錄 + 黃金樣本」鎖定一致

- **單一定義來源** `contracts/indicators.json`：id、參數與預設值、輸出欄、暖機根數、公式文字。
- 前端 TS 實作負責「即時重算」；後端新模組 `kstock.indicators`（Polars）負責回測與 API。
- 黃金樣本：後端對固定資料（含跳空、停牌、除息日）產出 `contracts/fixtures/indicators/*.json`，前端 Vitest 讀同一批比對（S5）。
- 定義釘死（看盤業界慣例）：EMA α=2/(n+1)，**以前 n 根 SMA 為種子**，暖機期輸出 null；MACD(12,26,9)＝EMA12−EMA26、訊號線＝MACD 的 EMA9、柱＝差；RSI 用 Wilder RMA（SMA 種子）；KD(9,3,3) 台股慣例（RSV、K=⅔K+⅓RSV、初值 50）；BOLL(20,2) 母體標準差。
- **不改**既有 `features/technical.py`（qlab 依賴其行為），新模組獨立。

### D7 繪圖座標：以「原始價 + 交易日時間戳」存

- 線條錨點存 `(timestamp, raw_price)` 與建立時的顯示模式；在前復權模式下顯示時，依錨點日期的因子換算。
- 理由：前復權序列每逢除息就整段改變，若存復權座標，舊線條會漂移。
- 手繪工具的點可帶 `offset`（相對當日 K 棒中心 −0.5～0.5 根），避免只能落在整根而呈鋸齒。

### D8 回測：積木式 StrategySpec（JSON）+ 獨立回測服務

> 2026-12-25 起改為第二版，做法與理由見[計畫書](../plans/active/2026-12-25-backtest-v2.md)。本節最前面是現行規格；其後「第一版」只留作歷史說明，成本表仍沿用。

**第二版**

- 策略由五種積木組成：宇宙、進場、過濾、排名、出場（`contracts/strategy_spec.schema.json`，`schema_version: 2`）。積木目錄 `contracts/strategy_blocks.json` 由程式的登錄產生，前端表單與最佳化範圍都以它為準。
- 成交：策略觸發就成交，預設次日開盤；不模擬漲跌停與單量。每個欄位登錄可得時點，成交量、法人、融資券最早次日成交，選太早回 422。
- 記帳：現金、股數、手續費（可打折、最低 20 元）、證交稅依類別與成交日查表、滑價；訊號與報酬用含息復權價，成交價與股數用原始價。年化用日曆天。
- 未解釋的價格跳動（普通股復權後仍超過 `price_limits.json` 的上限）報酬以 0 計並逐筆列出。
- 執行在獨立的 `kstock-backtest.service`，以 PostgreSQL 當佇列；全服務一次 1 件、每人最多 5 件排隊、保存最近 200 筆。
- 最佳化主數字用樣本外：保留期、滾動驗證、折減後 Sharpe、參數穩定度。

**第一版（2026-12-25 以前）**

- v1 只開放**模板**（EMA 交叉、MACD、RSI 區間、突破），以 `contracts/strategy_spec.schema.json` 描述；伺服器用 `kstock.indicators` + `kstock/backtest/engine.py` 執行。新增模板 = 加一個 Python 模組 + 註冊，前端表單由 schema 自動產生。
- 評估規則完全沿用 AGENTS：t 收盤訊號 t+1 生效、報酬以復權計、基準 TAIEX 含息報酬指數、**主數字為淨績效**，免成本只作對照。
- **成本依證券類別與期間計**（2026-12-21 使用者確認，[ADR 0006](../decisions/0006-cost-by-security-type.md)）：宇宙含 ETF，不能一律套股票的 0.3% 證交稅。成本表 `contracts/cost_schedule.json` 以「類別 × 生效區間」描述，回測依交易日查表：

  | 類別 | 手續費（買賣各） | 證交稅（賣出） | 備註 |
  |---|---|---|---|
  | 股票 | 0.1425% | 0.3% | 來回 0.585%（AGENTS 預設） |
  | ETF（股票型等） | 0.1425% | 0.1% | 來回 0.385% |
  | 債券 ETF | 0.1425% | 停徵 | 至 2036-12-31（延長 10 年的修正案 2026-12-22 立法院三讀通過；見下） |
  | ETN | 0.1425% | 0.1% | 同 ETF（櫃買中心 ETN 說明） |
  | 現股當沖 | 0.1425% | 0.15% | 至 2027-12-31；v1 模板為 t+1 生效，不會產生當沖，僅列備查 |

  類別判定依 instrument 表 `industry`（`ETF`／`上櫃ETF`／`上櫃指數股票型基金(ETF)` → ETF，其中代碼尾碼 `B` → 債券 ETF；`ETN`／`指數投資證券(ETN)` → ETN），判定不出時以股票稅率計（保守）。只看尾碼會誤判：特別股 `2882B` 國泰金乙特也以 B 結尾；槓桿／反向債券 ETF 尾碼為 L／R，不適用停徵。受益證券（REITs）稅率待查證，暫以股票計。
  債券 ETF 停徵延長案於 2026-12-22 三讀通過，成本表依 ADR 0007 第 6 條改為 2027-01-01～2036-12-31 停徵（`enacted`；查證當日尚未見總統公布）。同案把**主動式債券 ETF**（尾碼 `D`）自 2027-01-01 起納入停徵，v1 未另立類別，仍以 0.1% 保守計；槓桿／反向債券 ETF 不適用。
- 結果固定附：`data_version`（資料最後日期 + 正本雜湊）、spec hash、執行指令等效參數 → 可重現（S6）。
- **同標的買進持有對照**（2026-12-22 使用者同意）：`metrics.buy_and_hold`、`equity.buy_and_hold` 以同一個引擎、部位恆為 1 計算——同期間、同價格序列、同成本表與滑價；第一個可交易日收盤買進、損益自次日起；期末不賣出、不計出場成本（與策略期末持倉的處理一致）。主數字仍是策略淨績效。
- 口徑不成立時明講：基準從缺時 `conventions.benchmark` 為 `unavailable`；正本沒有任何復權事件資料時 `conventions.returns` 為 `unadjusted_price_return`，畫面不得稱為復權含息。
- 已知未建模，結果頁固定標註：漲跌停無法成交、手續費最低 20 元、零股與流動性衝擊。
- 執行：程序內工作佇列（`ProcessPoolExecutor`，同時 1–2 個），狀態存 PostgreSQL `app.backtest_runs`，只有送件者看得到；不引入 Celery/Redis。
- qlab 因子投組回測 v1 只做**結果檢視**（讀既有報告與 trades CSV），不從前端觸發長時間 RD-Agent。

### D9 API 與唯一入口

- `kstock.server`（FastAPI app factory）一個程序送出前端、K 線分塊與 `/api/v2`，路由分檔；作業用的 v1 已於 2026-12-25 刪除，查詢併入 `/api/v2/query/bars`。
- OpenAPI 由程式產生並提交到 `contracts/openapi.v2.json`；前端型別由它產生（`openapi-typescript`），CI 等效檢查：產生物與提交版一致。
- 認證（2026-12-25 改）：每人一個帳號，登入後以 `HttpOnly` Cookie 識別；`/api`、`/serve`、`/metrics` 底下除登入端點外一律要登入。帳號只能由 `kstock.ops user` 建立。預設只綁 `127.0.0.1`，綁其他位址必須設定 TLS 憑證，`Host` 須是本機名稱或列在 `KSTOCK_ALLOWED_HOSTS`。

### D10 常駐採集服務（collector daemon）

**決定**：採集服務以**常駐程序**運行，內建排程，不用 systemd timer 一個個觸發。

| 項目 | 內容 |
|---|---|
| 程序 | 三個常駐 systemd 服務（使用者層）：`kstock-collector`（`python -m kstock.daemon`；採集、入庫、服務層重建）、`kstock-api`（uvicorn）、`kstock-backtest`（`python -m kstock.backtest.worker`；見 D8）。開機自啟 |
| 單一寫入者 | **只有 collector 寫行情（PostgreSQL 與 Parquet）與 `data/serve`**；API 與回測只讀。手動 CLI（`kstock.ops rerun`、`kstock.backfill`）要先拿同一把鎖 `data/run/collector.lock`（flock）才寫，collector 運行中則排隊，不會兩邊同時寫 |
| 自我恢復 | `Restart=always`、`RestartSec=10`；`WatchdogSec=120`，collector 每 30 s 以 sd_notify 送心跳（標準庫 socket 實作，不加依賴）。主迴圈卡住 → systemd 砍掉重啟 |
| 排程器 | asyncio 單執行緒排程，依交易日曆觸發；工作本體丟到 worker 執行緒或子程序，每個工作有 timeout（預設 15 min），逾時視為失敗 |
| 啟動補跑 | 啟動時比對交易日曆與 `job_run`：缺哪個交易日的哪個工作，就依日期順序補跑（全部冪等）。機器停一週回來會自動補齊 |
| 狀態機 | `scheduled → running → success`；`skipped_holiday`；`retry_wait → running`（重試窗內）；超過截止 → `failed`；閘門不過 → `quarantined`。每次執行有一個 `run_id`，寫入 `ops.job_run` |
| 隔離 | 盤中行情輪詢 MIS，跑在 API 程序的背景執行緒，不在 collector 內（[ADR 0012](../decisions/0012-intraday-in-api-process.md)）。日後的 Shioaji 訂閱（M3）跑在子程序，崩潰只重啟子程序，不影響盤後排程 |
| 優雅停機 | 收到 SIGTERM：不再派新工作，等進行中的工作結束（上限 60 s），逾時就中止；正本寫入是原子寫入，不會留下半寫入的檔案 |

工作表（台北時間；交易日才跑，「截止」後仍未成功就判 `failed` 並告警）：

| 工作 | 首次觸發 | 重試 | 截止 | 成功後連鎖 |
|---|---|---|---|---|
| `prices`（上市櫃開高低收、指數；成交量先寫暫值） | 14:30 | 每 10 min | 16:00 | `serving_rebuild`、`intraday_bars` |
| `prices_final`（最終成交量、金額、筆數覆寫暫值） | 18:00 | 每 10 min | 19:30 | `serving_rebuild` |
| `institutional`（三大法人） | 16:30 | 每 15 min | 19:00 | — |
| `margin`（融資融券） | 21:30 | 每 15 min | 23:30 | — |
| `corporate`（除權息、減資） | 21:45 | 每 30 min | 23:45 | `serving_rebuild` |
| `serving_rebuild` | 連鎖觸發（`prices`、`prices_final`、`corporate`、`cross_check` 成功後各一次；輸入沒變的標的略過） | 1 次 | 觸發後 30 min | — |
| `intraday_bars`（盤中快照轉 15 分K，與官方日K 核對後入庫；2026-12-23 新增） | 連鎖觸發（`prices` 成功後） | 1 次 | 觸發後 30 min | — |
| `cross_check`（重抓前一交易日官方表覆寫更正，再與 FinMind 校驗） | 次一交易日 08:00 | 每 30 min | 12:00 | `serving_rebuild` |
| `issued_shares`（抓前一交易日發行股數） | 次一交易日 08:20 | 每 30 min | 12:00 | — |
| `weekly_refresh`（instrument、下市清單、覆蓋率） | 週日 10:00 | 每 1 h | 週日 18:00 | — |
| `maintenance`（日誌壓縮與保留、磁碟檢查） | 每日 03:00 | 1 次 | 04:00 | — |
| `database_backup`（`pg_dump`：狀態每天、行情每週；2026-12-25 新增） | 每日 03:30 | 每 30 min | 23:00 | — |

「上游尚未公告」（交易日但回應為空）屬正常，重試窗內不告警；截止時仍空才算失敗。

**價量兩段**（ADR 0008 第 3 條）：官方的開高低收在首次公告時就是最終值，成交量則分段補齊。2026-12-02～04 第三方監測：上市約 14:00 首次出現，只含整股一般交易；14:45 前後加入零股與盤後定價；17:30 前後加入鉅額交易。上櫃 14:52 出現，已含零股與盤後定價；17:46 加入鉅額交易。

- `prices` 寫入開高低收與當下的成交量，meta 以 `provisional_volume_date` 標示暫值。不寫空值，因為指標輸入不得含缺值（ADR 0007）。
- `prices_final` 覆寫最終值。證交所在補量期間，不同快取會交替回傳新舊版本，所以要相隔 ≥1 分鐘抓兩次、內容相同，且鉅額交易明細 `block/BFIAUU` 已公布，才採用。
- 啟動補跑過去的交易日時，直接取最終值。

**放棄**：各工作用 systemd timer 觸發（每次冷啟動，難統一管理補跑與狀態）；Airflow／Prefect／Celery（單機用太重）。

### D11 監控與告警

**指標**（collector 計算後寫入 `ops` schema；API 也加入自己的請求指標）：

| 指標 | 說明 |
|---|---|
| `heartbeat_age_s` | collector 最後心跳距今秒數 |
| `job_last_success` / `job_last_failure` | 各工作最後成功／失敗時間與 `run_id` |
| `freshness_lag_days` | 各表最大日期落後「最近應有交易日」幾個**交易日** |
| `rows_today` / `rows_prev` | 當日入庫筆數與前一交易日比 |
| `quality_mismatch` | 跨來源不一致件數 |
| `quarantine_open` | 未處理的隔離批次 |
| `disk_free_gb` | 資料磁碟剩餘空間 |
| `error_count_24h` | 各分類 ERROR 筆數 |
| `api_latency_p95_ms` | API 各路由 p95 |

**燈號規則**（狀態頁與告警共用同一份判定，定義在 `kstock.obs.health`）：

| 條件 | 燈號 |
|---|---|
| `heartbeat_age_s > 300` | 🔴 |
| 交易日 16:00 後 `daily` lag ≥ 1；19:00 後 `institutional` lag ≥ 1；23:30 後 `margin` lag ≥ 1 | 🔴 |
| `quarantine_open > 0` 或任一工作 `failed` | 🔴 |
| `quality_mismatch > 0`、`disk_free_gb < 10`、同一工作 1 h 內被限流 ≥ 3 次 | 🟡 |
| `disk_free_gb < 2` | 🔴 |

燈號補充定義（2026-12-22，WP-J）：lag 的基準是「今天以前最近的交易日，今天是交易日就含今天」；交易日未到截止前容許落後 1 日，其餘（含休市日）落後即紅；整點算已到截止；表沒有資料或從未收到心跳也判紅。

**對外介面**：`/api/v2/system/status`（總覽與燈號）、`/api/v2/system/jobs`、`/api/v2/system/alerts`、`/metrics`（Prometheus 文字格式，手寫、不加依賴；接 Grafana 不在 v1 範圍）。

**告警送達**：
1. 寫入 `alert` 分類日誌；
2. 寫入 `ops.alert`，以 `(rule, key)` **去重**，告警未解除前不重複發送；解除時發一則「恢復」；
3. 選配 webhook（`.env` 的 `KSTOCK_ALERT_WEBHOOK`，ntfy／Telegram／Discord 都是 HTTP POST）。送達失敗只記日誌，不影響主流程。

**前端**：狀態列燈號與「資料至 YYYY-MM-DD」；系統頁列出工作、告警、最近錯誤，點 `run_id` 可看該次執行的日誌。

### D12 日誌分類與除錯架構

**決定**：用標準庫 `logging` 加自寫 JSON formatter（不加依賴），統一由 `kstock.obs` 設定；**一行一個事件（JSONL）、依分類分檔、依日期切檔**。

**分類**：logger 名稱 `kstock.<category>.*` 的第二段決定分類。

| 分類 | 內容 | 保留期 |
|---|---|---|
| `scheduler` | daemon 生命週期、排程、狀態轉移、補跑 | 90 天 |
| `ingest` | 上游請求、解析、寫入 | 90 天 |
| `quality` | 閘門、跨來源校驗、覆蓋率 | 1 年 |
| `serving` | 分塊建置 | 30 天 |
| `api` | 存取日誌（路由、狀態碼、耗時）與錯誤 | 30 天 |
| `backtest` | 回測工作 | 90 天 |
| `shioaji` | 訂閱、斷線重連（M3） | 30 天 |
| `audit` | 正本變更紀錄（只增不改） | 永久 |
| `alert` | 告警與恢復 | 永久 |

- 路徑：`data/logs/<category>/<category>-YYYY-MM-DD.jsonl`；7 天後 gzip；保留期由 `maintenance` 工作執行；`KSTOCK_LOG_DIR` 可改位置。**不放 repo 的 `log/`**（那裡已被 RD-Agent 執行期產物佔用）。
- 事件欄位（`contracts/log_event.schema.json`）：`ts`（ISO 8601，+08:00）、`level`、`category`、`logger`、`event`（固定的 snake_case 事件名，如 `fetch_done`、`gate_failed`）、`msg`、`run_id`、`job`、`request_id`、`symbol`、`trade_date`、`source`、`rows`、`duration_ms`、`error_type`、`exc`（traceback）、`extra`。
- 執行脈絡：以 `contextvars` 自動帶入 `run_id`／`job`／`request_id`，業務程式不必手動傳。API middleware 產生 `X-Request-ID` 並回傳在 header；回測工作沿用送出它的那個 `request_id`。
- 輸出：檔案收完整 JSON；stdout／journald 只收 WARNING 以上、一行人類可讀格式（`journalctl -u kstock-collector` 只看重點）。等級：`KSTOCK_LOG_LEVEL=INFO`，可分類覆寫 `KSTOCK_LOG_LEVELS=ingest:DEBUG,api:WARNING`。
- **金鑰遮罩**：FinMind token、Shioaji key/secret、webhook URL、`Authorization` header，包括出現在 URL query 裡的，一律在 formatter 層遮罩，並有測試守住。
- 新模組（`daemon`、`ingest`、`serving`、`server`、`obs`）**禁止 `print`**，以 ast-grep 規則強制；既有 CLI 的 `print` 不追溯修改。

**錯誤分類與處置**（`error_type`，每個例外都必須歸類；未歸類一律算 `bug`）：

| `error_type` | 例 | 處置 |
|---|---|---|
| `network` | 連線逾時、5xx | 重試窗內重試 |
| `rate_limited` | TWSE 428、**TWSE HTTP 200 但回 HTML 封鎖頁**（不是 JSON）、FinMind 402 | 退避 60／180／420 s |
| `upstream_not_ready` | 交易日但尚未公告 | 重試，截止前不告警 |
| `holiday` | 交易日曆顯示休市 | `skipped_holiday` |
| `upstream_schema_changed` | 欄位名稱或數量變了 | **立即告警**、保存原始回應、不重試 |
| `quality_gate` | 閘門不過 | 隔離、告警、正本不動 |
| `data_conflict` | 跨來源不一致 | 🟡，寫入品質報告 |
| `bug` | 其餘未預期例外 | 告警，附 traceback |

**現場保存**：解析失敗或閘門不過時，原始回應存到 `data/logs/payloads/<run_id>/<source>-<endpoint>.json.gz`，日誌記錄路徑。這份檔可直接複製成 `tests/fixtures/http/` 的回歸測試樣本。

**稽核（audit）**：每次寫入正本記一筆：表、交易日區間、檔數、新增／更新／因來源優先序被擋的列數、來源、檔案路徑、寫入前後雜湊。用來回答「這個數字什麼時候、被哪個來源改的」。

**除錯工具 `kstock.ops`**（CLI；以 DuckDB 直接查 JSONL，不需 ELK）：

```bash
uv run python -m kstock.ops status                                  # 燈號、各表最新日、未解告警
uv run python -m kstock.ops jobs --since 3d --state failed          # 找失敗的 run_id
uv run python -m kstock.ops logs --run <run_id>                     # 該次執行的完整日誌
uv run python -m kstock.ops logs --category ingest --level ERROR --since 2026-12-20
uv run python -m kstock.ops payload <run_id>                        # 列出現場保存的原始回應
uv run python -m kstock.ops rerun prices --date 2026-12-19          # 拿鎖、冪等重跑
uv run python -m kstock.ops alerts --open
```

**除錯 SOP**（寫進 `docs/guides/operations.md`）：燈號變紅 → `ops status` → `ops jobs` 找失敗的 `run_id` → `ops logs --run` → 依 `error_type` 查處置表 → 若是上游或解析問題，把 payload 轉成 fixture、先寫一個會失敗的測試 → 修 → `ops rerun` → 確認燈號恢復、告警解除。

**放棄**：structlog／loguru（多一個依賴，標準庫已足夠）；ELK／Loki（單機過重，DuckDB 查 JSONL 已足夠）。

---

## 6. 契約（WP0 產出，所有 WP 的共同依據）

官方端點的欄位對照、版式差異、代碼篩選規則見[附錄：官方端點欄位對照](trading_terminal_endpoints.md)（WP-A0）。

契約檔集中在 repo 根 `contracts/`（機器可讀，程式與測試直接引用；文件只放說明）。

### 6.1 API v2 端點（初版）

| Method | Path | 用途 | 快取 |
|---|---|---|---|
| GET | `/api/v2/symbols` | 全部標的清單（代碼、名稱、市場、類別、產業、上下市日） | ETag（固定 URL，前端無從預知雜湊） |
| GET | `/api/v2/symbols/{symbol}/meta` | 分塊 URL、復權因子、最後資料日、最後一根成交量是否為暫值（`provisional_volume_date`） | ETag |
| GET | `/serve/bars/daily/{symbol}.{tail\|hist}.{hash}.kbr` | KBR1 分塊（靜態檔） | immutable |
| GET | `/api/v2/bars/{symbol}?interval=1d&start&end&adjust=none\|forward&format=json\|kbr` | 任意區間查詢（第三方、除錯） | ETag |
| GET | `/api/v2/bars/{symbol}/intraday?start&end` | 15 分K（2026-12-23 新增）：時間鍵 `YYYY-MM-DDTHH:MM`＝台北時間的 K 棒開始時刻，`complete=false` 代表該根行情有缺漏；1 小時、4 小時由前端合成 | ETag |
| GET | `/api/v2/live/quotes?symbols=2330,2317` | 盤中行情與連線狀態（即時／延遲／中斷／已收盤／未啟用）；沒有行情的代碼略過 | no-store |
| POST | `/api/v2/live/focus` | 回報正在看的標的（每 30 秒一次、90 秒失效），回傳該檔行情 | no-store |
| GET | `/api/v2/chips/{symbol}?kind=institutional\|margin&start&end` | 籌碼副圖、詳情卡 | ETag |
| GET | `/api/v2/query/bars?symbols&market&start&end&sort&filter&cursor&limit&format=json\|csv` | 跨標的日K（2026-12-25 新增）：多檔 × 區間，或不帶 `symbols` 時單日全市場；`sort=-close`、`filter=close:gte:100`（可重複）；游標分頁，每頁最多 5,000 列，CSV 的下一頁在 `X-Next-Cursor`。單句 10 秒逾時，每人同時最多 2 個 | ETag |
| GET | `/api/v2/query/chips?kind=institutional\|margin&…` | 跨標的籌碼，參數同上 | ETag |
| GET | `/api/v2/quotes?symbols=2330,2317` | 多檔最後交易日行情（收盤口徑，最多 500 檔，2026-12-22 新增）；除權息日以參考價為漲跌基準，查無的代碼列在 `missing`、不讓整批失敗 | ETag |
| GET | `/api/v2/universe/market-cap?date&limit&market=all\|TSE\|OTC` | 市值前 N 名普通股（收盤原始價 × 同日發行股數；無可用快照 503、早於第一個快照 404） | ETag |
| GET | `/api/v2/indicators` | 指標目錄（即 `indicators.json`） | ETag |
| POST | `/api/v2/indicators/compute` | 後端計算（給不想在前端算的呼叫端） | — |
| GET | `/api/v2/strategies` | 積木目錄（即 `strategy_blocks.json`） | ETag |
| POST | `/api/v2/backtests` | 送出回測 → 202；相同設定且 `data_version` 相同時回 200 與既有工作；每人最多 5 件排隊，超過回 429 | no-store |
| POST | `/api/v2/optimizations` | 送出參數最佳化 → 202；規則同上，查詢、取消、刪除與回測共用 | no-store |
| GET | `/api/v2/backtests?offset&limit` | 自己的歷史紀錄，新的在前 | no-store |
| GET | `/api/v2/backtests/{job_id}` | 狀態、進度、摘要與曲線 | no-store |
| PATCH | `/api/v2/backtests/{job_id}` | 改名稱、釘選（釘選的不清除） | no-store |
| GET | `/api/v2/backtests/{job_id}/trades?symbol&offset&limit` | 交易明細 | no-store |
| POST | `/api/v2/backtests/{job_id}/cancel` | 取消排隊中或執行中的工作；已結束回 409 | no-store |
| DELETE | `/api/v2/backtests/{job_id}` | 刪除已結束的紀錄；執行中回 409 | — |
| POST | `/api/v2/optimizations` | 送出最佳化，其餘操作與回測共用 | no-store |
| GET | `/api/v2/research/reports` 、`/{name}`、`/{name}/trades/{file}` | qlab 報告清單、單篇、交易明細 CSV（`text/csv`） | ETag |
| POST | `/api/v2/auth/login` | 帳密登入，成功時設定登入 Cookie；同一帳號 15 分鐘內錯 5 次回 429 | no-store |
| POST | `/api/v2/auth/logout`、`/api/v2/auth/password` | 登出這個瀏覽器；改密碼（其他裝置全部登出） | no-store |
| GET | `/api/v2/auth/me` | 目前登入者 `{user_id, username, role}` | no-store |
| GET/PUT | `/api/v2/user/preferences/{key}` | 個人偏好（指標樣版與收藏、最近看過、清單顯示、線條預設、主題、首次提示）；內容由前端解讀，後寫的為準；沒存過時 `value` 為 null | — |
| GET/PUT/DELETE | `/api/v2/user/watchlists[/{id}]` | 自選股；`sections`（選填）為可收合分組，`symbols` 仍是成員與順序的唯一依據，舊文件與舊前端不受影響 | — |
| GET/PUT/DELETE | `/api/v2/user/layouts[/{id}]` | 版面（指標組合與參數、週期〔`15m`／`1h`／`4h`／`1d`／`1w`／`1mo`〕、復權模式、圖型、價格座標與反轉、副圖高度、籌碼副圖、比較標的、事件標記） | — |
| GET | `/api/v2/user/drawings/{symbol}?since_rev=N` | 線條（D7 座標）與目前版本 `rev`；沒有資料時回 200 與空 `items`。帶 `since_rev` 回增量（含已刪除的 id）；版本太舊或比伺服器新時回全量 | — |
| POST | `/api/v2/user/drawings/{symbol}/ops` | 逐條寫入：每筆回 `applied`／`duplicate`／`conflict`（見下） | — |
| PUT/DELETE | `/api/v2/user/drawings/{symbol}?base_rev=N` | 整組取代（`base_rev` 必填，與目前版本不符回 409）／整組刪除（不必帶） | — |
| GET | `/api/v2/user/events` | SSE：`drawings` 線條改動通知 `{symbol, rev, client_id}`、`quote` 盤中行情（同 `live/quotes`，只含有變動的代碼），25 秒心跳；線條事件只送本人，登出或停用時斷線 | no-store |
| GET | `/api/v2/system/status` | 燈號、各表最後日期、心跳、資料版本（D11） | no-store |
| GET | `/api/v2/system/jobs?since&state&job` | 工作執行紀錄 | no-store |
| GET | `/api/v2/system/alerts?open=true` | 告警 | no-store |
| GET | `/api/v2/system/logs?run_id&job&category&level&since&limit` | 日誌查詢（系統頁點 `run_id` 用） | no-store |
| GET | `/metrics` | Prometheus 文字格式指標 | no-store |

**線條逐條同步**（2026-12-22）：每檔有單調遞增的版本號 `rev`，每次有效寫入加 1，並記在被改的那條線上。

- 寫入帶 `base_rev`（前端編輯那條線時所知的版本）。線在 `base_rev` 之後被改過或刪除 → `conflict`，不寫入，回傳伺服器上的內容；不同的線互不影響。
- `op_id` 等於該線最後一次套用的操作 → `duplicate`，不重複套用（回應遺失後可放心重送）。
- 對已刪除的線 `put`，且 `base_rev` 不早於刪除 → 復活（復原刪除用）。
- 刪除是軟刪除，保留 30 天供增量同步；清掉之後，`since_rev` 早於清除點的請求改回全量。
- SSE 只通知「哪一檔到第幾版」。假設 API 只有一個程序；多程序時事件不會跨程序送達。

權限：行情、籌碼、盤中報價、燈號登入者都能看；`system/jobs`、`system/alerts`、`system/logs`、`/metrics` 限管理者（一般使用者 403）；`user/*` 與回測只看得到自己的，別人的資料一律 404。未登入或登入失效一律 401；資料庫連不上回 503。

使用者資料端點：`PUT` 回 200 與存檔後的本體、`DELETE` 回 204、單筆不存在回 404；清單回應為 `{"watchlists": [...]}`、`{"layouts": [...]}`。

錯誤格式沿用 v1 的 `{"detail": ...}`；日期一律 ISO `YYYY-MM-DD`；量一律**股**，前端顯示時才換算張。

**回應格式**（WP0 定案）：每個端點的請求／回應本體以手寫 JSON Schema 鎖定在 `contracts/api/`（共用定義在 `common.schema.json`），並附合規／違規範例（`contracts/examples/`）。`openapi.v2.json` 仍由 WP-D 從程式產生；WP-D 的 pydantic 模型須以測試證明其輸出符合 `contracts/api/` 的 Schema——Schema 是規格，OpenAPI 是實作的產物。

### 6.2 KBR1 二進位格式（日K v1）

```
offset  型別         內容
0       char[4]      "KBR1"
4       uint32       n（列數）
8       uint32       price_scale（固定 100）
12      uint32       flags（保留，0）
16      int32[n]     date：自 1970-01-01 起的日數
        int32[n]×4   open, high, low, close：價格 × price_scale；缺值 = INT32_MIN
        padding      補 0 至 8 bytes 對齊
        float64[n]×2 volume_shares, turnover_twd；缺值 = NaN
```

全部 little-endian、依日期升冪、同一檔內日期唯一。Python 端寫入器與 TS 端解碼器各自有單元測試，並共用 `contracts/fixtures/kbr/` 的位元組樣本互測（`manifest.json` 列出期望解碼值、長度、sha256）。

錯誤代碼（兩端一致，樣本含違規檔）：解碼 `magic`（非 KBR1）、`unsupported`（price_scale／flags 不支援）、`length`（長度與 n 不符）；編碼 `not_cent`（價格非 0.01 元整數倍）、`range`（超出 int32；INT32_MIN 保留給缺值）、`order`（日期非嚴格遞增）、`shape`（欄長不一）。

### 6.3 其餘契約檔

全部檔案與用法見 [`contracts/README.md`](../../contracts/README.md)。

| 檔案 | 內容 |
|---|---|
| `contracts/README.md` | 契約索引、版本、變更流程、重產樣本指令 |
| `contracts/indicators.json` | 指標目錄（D6）；Schema：`contracts/indicators.schema.json` |
| `contracts/fixtures/indicators/` | 黃金樣本（輸入 OHLCV + 各指標預期輸出；含漲停跳空、停牌缺口、平盤、長度不足） |
| `contracts/fixtures/kbr/` | KBR1 位元組樣本與 `manifest.json`（含違規檔與錯誤代碼） |
| `contracts/fixtures/adjust/` | 復權樣本（前／向後復權因子、線條錨點換算，D3／D7） |
| `contracts/fixtures/resample/` | 週／月 K 重採樣樣本（2026-12-22 新增，計畫 P5）：週＝ISO 週、月＝曆月，桶日期＝桶內最後交易日，無成交列不參與價格，先復權再重採樣，暫值量加總並標示 |
| `contracts/fixtures/quotes/` | 最後交易日行情樣本（2026-12-22 新增）：除權息、停牌後復牌、當日無成交、首日上市、暫值、30 日均量視窗；後端 `kstock.serving.quotes` 與前端 `quoteOf` 共用 |
| `contracts/fixtures/backtest/` | 回測樣本（2026-12-25 新增）：價格整理、撮合順序、記帳與指標，涵蓋 D8 第二版的成交規則 B1～B20 |
| `contracts/tools/` | 參考實作（標準庫）與樣本產生腳本 `gen_fixtures.py`；正式程式不得 import（HB-14） |
| `contracts/strategy_spec.schema.json` | 回測請求 v2（D8）：宇宙、期間、週期、五種積木、投組、成交、成本、資金 |
| `contracts/strategy_spec_v1.schema.json` | 第一版回測請求；新執行路徑接手後移除 |
| `contracts/optimize_spec.schema.json` | 參數最佳化請求：搜尋範圍、方法、目標、條件、驗證方式 |
| `contracts/strategy_blocks.json` | 策略積木目錄：欄位可得時點、積木參數、指標定義。由 `uv run python -m kstock.backtest.blocks` 產生，不手改（測試比對）；Schema：`contracts/strategy_blocks.schema.json` |
| `contracts/cost_schedule.json` | 成本表：證券類別 × 生效區間 → 手續費、證交稅（D8）；Schema：`contracts/cost_schedule.schema.json` |
| `contracts/price_limits.json` | 漲跌幅生效區間（2026-12-25 新增）：只供回測判定異常價格，不模擬漲跌停成交；Schema：`contracts/price_limits.schema.json` |
| `contracts/drawing.schema.json` | 線條格式 v2（D7）：24 種工具、版本號 `rev`、增量欄位、非整根位置 `offset`、分K 錨點的選填時刻 `clock`（日K 忽略；省略＝當日第一根）；v1 線條內容不變即合法 |
| `contracts/api/` | API v2 請求／回應 Schema（§6.1）與共用定義 |
| `contracts/examples/` | 每個 Schema 的 `valid_*`／`invalid_*` 範例 |
| `contracts/openapi.v2.json` | 由程式產生（D9，WP-D）；須與 `contracts/api/` 一致 |
| `contracts/log_event.schema.json` | 日誌事件欄位與 `error_type` 列舉（D12） |
| `contracts/jobs.json` | 工作表：名稱、觸發時間、重試、截止、連鎖、燈號截止（D10／D11），daemon 與狀態頁共用；Schema：`contracts/jobs.schema.json` |

**契約變更規則**：改契約 = 改本檔 §6 + 對應契約檔 + 兩端測試，同一個 commit；破壞性變更升版（`KBR2`、`schema_version+1`），舊版保留一個里程碑。

---

## 7. 效能預算

| 指標 | 預算 | 量測 |
|---|---|---|
| 首次載入 JS+CSS（gzip） | ≤ 200 KB（回測頁另拆 chunk，不計入） | `vite build` 產物報告 |
| 冷啟動到 K 線可見（區網、無快取） | ≤ 1.0 s | Playwright + `performance.mark` |
| 熱切換標的（IndexedDB 命中） | ≤ 150 ms | 同上 |
| 冷切換標的（區網） | ≤ 300 ms | 同上 |
| 單檔日K 分塊（2008 年起全部歷史，br 壓縮後） | ≤ 80 KB（2026-12-22 由 60 KB 放寬：回補滿 18 年後 2330、2454 推估 65～68 KB） | 建置結果的 `largest_chunks` |
| 5,000 根改指標參數重算 + 重繪 | ≤ 16 ms（一幀） | Vitest bench + Playwright |
| 5,000 根拖曳縮放 | 穩定 60 fps | Playwright trace |
| 每日分塊重建（全市場） | ≤ 5 min | 排程 log |

預算是**驗收門檻**；未達標時先量測找瓶頸，不得以「功能已完成」跳過。

---

## 8. 資料品質與驗證

- **入庫閘門**（每日、阻擋式）：當日筆數 ≥ 前一交易日 × 0.95（法人 × 0.7，因為官方只列當日有法人買賣的證券）；`close > 0`；`low ≤ min(open, close) ≤ max(open, close) ≤ high`（open 依 AGENTS 已知異常允許例外清單）；量 ≥ 0；同鍵唯一。不通過 → 寫入 `data/quarantine/`、告警、正本不動。
- **無成交與有量無價**（2026-12-22，WP-A0 實測）：官方價格欄為缺值符號或 `0.00` 時，開高低收一律寫 null、成交量照實保留（只有零股成交的證券會有量無價）。下游（指標、圖表、重採樣、回測）先剔除 null 價列再計算。停牌股不在官方價量表上，不補列。
- **跨來源校驗**（每日、非阻擋）：先重抓前一交易日官方表，官方更正以新值覆寫並記 `audit`（D1）；再比 TWSE/TPEx vs FinMind vs Shioaji（M3）；收盤價與成交股數須**完全相同**，差異寫入 `data_quality` 報告並在 `/system/status` 顯示件數。
- **覆蓋率報告**（每週）：各市場 × 各年 應有／實有檔數，對照 instrument 與下市 manifest（含代碼重用的存在區間切割，沿用 `universe_history`）。
- **服務層一致性**：KBR1 分塊解碼後與 DuckDB 查詢逐列相同（WP-B 的驗收測試）。
- 以上每一項的結果都寫入 `quality` 分類日誌與 `ops` schema，並套用 D11 的燈號規則。

---

## 9. 交付物清單

| # | 交付物 | 位置 | 里程碑 |
|---|---|---|---|
| T1 | 本設計文件定案 + ADR 0004 | `docs/design/`、`docs/decisions/` | M0 |
| T2 | 契約檔與黃金樣本 | `contracts/` | M0 |
| T3 | 每日入庫管線（TWSE/TPEx/除權息/日曆/法人/融資券）+ 品質閘門 | `src/kstock/ingest/` | M1 |
| T3a | 可觀測性基礎：日誌、執行脈絡、遮罩、告警、燈號判定、指標 | `src/kstock/obs/` | M1 |
| T3b | 常駐採集服務 + `kstock.ops` 除錯 CLI | `src/kstock/daemon/`、`src/kstock/ops/` | M1 |
| T4 | 全市場 2008 起歷史回補（官方逐日全市場表，FinMind 補洞）+ 覆蓋率報告 | `kstock.backfill` 擴充 | M1 |
| T5 | 服務層建置器（KBR1、meta、symbols） | `src/kstock/serving/` | M1 |
| T6 | 指標模組（Polars，對齊黃金樣本） | `src/kstock/indicators/` | M1 |
| T7 | FastAPI v2（market、indicators、user、system） | `src/kstock/server/` | M1 |
| T8 | 使用者狀態儲存 | `src/kstock/userstate/` | M1 |
| T9 | Web 終端：圖表、指標、繪圖、自選、版面 | `web/` | M1 |
| T10 | 部署（collector／api 兩個 systemd service、安裝腳本）+ 維運指南與除錯 SOP | `deploy/`、`docs/guides/operations.md` | M1 |
| T11 | 回測 API + 模板 + 前端回測頁 + qlab 結果檢視 | `kstock.server`、`kstock/backtest/`、`web/` | M2 |
| T12 | Shioaji adapter、分K、跨來源校驗、新聞面板 | `src/kstock/adapters/shioaji.py` 等 | M3 |
| T13 | 文件同步：ARCHITECTURE、README、AGENTS 指令段、flows | 各處 | 每個里程碑 |

---

## 10. 多 agent 工作分解

### 10.1 協作規則

1. **契約先行**：WP0 完成並經使用者確認前，其他 WP 不開工。
2. **檔案所有權**：每個 WP 只改自己「擁有」欄的路徑；需要動別人的路徑 → 在自己 PR 描述提出，由該 WP 或主控整合。共用檔（`models/schema.py`、`storage/parquet.py`、`AGENTS.md`、`ARCHITECTURE.md`）只由指定 WP 修改。
3. 每個 WP 一個分支／worktree，驗收指令全綠才合併；遵守 [共通硬邊界](../guides/hard-boundaries.md)（ruff、ast-grep HB-01～11、800 行／10 檔上限、測試禁連網、文件一致性）。
4. 測試全部離線（HTTP mock、黃金樣本），不打真實 API；真實環境驗收另列並附基準。
5. 規則衝突時以 `AGENTS.md` 的評估規則為準。

### 10.2 工作包

| WP | 內容 | 擁有路徑 | 依賴 | 驗收（摘要） |
|---|---|---|---|---|
| **WP0** 契約 | §6 所有契約檔、黃金樣本產生腳本、KBR1 位元組樣本；ADR 0004 | `contracts/`、`docs/decisions/0004-*` | — | 契約檔通過 JSON Schema 驗證；樣本可由腳本重產且逐位元組相同 |
| **WP-A0** 端點探勘 | 以 skill `twse-api` 端點清單（2026-12-21 已實測歷史深度與欄位）為起點，錄製每日與**歷史版式**樣本：上櫃行情 17／19 欄兩版、早期 `0.00` 無成交列、T86 與 `TWT38U`／`TWT44U`／`TWT43U`、休市日；監測法人表發布與更正時間；確認公開資訊觀測站 `ajax_t51sb10` 分頁取法 | `docs/design/` 附錄、`tests/fixtures/http/` | — | 每個端點有錄製樣本與欄位對照表；單位（股/張）逐一註明；欄位對應以庫內既有 FinMind 列比對 0 差異 |
| **WP-J** 可觀測性基礎 | `kstock.obs`：logging 設定、JSON formatter、分類切檔、contextvars、遮罩、`error_type`、告警送達與去重、燈號判定、`/metrics` 產生器、保留期清理；ast-grep 禁 `print` 規則 | `src/kstock/obs/`、`rules/` | WP0 | 每個分類寫到正確檔；遮罩測試（token 在 URL query 也遮）；告警去重與恢復；故意 `print` 會被 lint 擋 |
| **WP-A1** 儲存擴充 | `adj_event`、`calendar` 表；`write_normalized` 來源優先序合併 | `models/schema.py`、`storage/` | WP0 | 新測試：FinMind 後寫不得蓋過 TWSE 同鍵；既有 248 測試全綠 |
| **WP-A2** 每日入庫 | `kstock.ingest`：上市櫃價量、指數、法人、融資券、日曆、閘門、隔離、audit 紀錄；每個工作是可被 daemon 呼叫的純函式入口。**代碼篩選須涵蓋 ETF**：現行 `SYMBOL_RE = ^\d{4}$` 會漏掉 5 碼 ETF（`00878`）與帶字母者（`00679B`），新篩選要納入它們並排除 6 碼權證 | `src/kstock/ingest/` | A0、A1、J | 錄製 fixture 端到端：一日全市場入庫冪等；閘門破壞測試會擋 |
| **WP-A3** 除權息與復權因子 | 事件抓取、因子計算（含減資）、與 qlab `$factor` 對照 | `src/kstock/ingest/corporate.py`、`src/kstock/serving/adjust.py` | A1 | 對照 qlab 現有 `$factor`：差異清單逐筆解釋；指定案例（現金股利、股票股利、減資）正確 |
| **WP-A4** 全市場回補 | `backfill` 改為官方逐日全市場回補（價量、法人、融資券、除權息；上市 ≤10 次/分、checkpoint 續跑、拿 collector 鎖）；逐日名單即成員（含下市、代碼重用裁切）；FinMind 只補 2008～2014-11 上櫃法人 | `src/kstock/backfill.py` | A1、A2（共用 adapter） | dry-run 列出請求數；真實執行後覆蓋率報告（S1） |
| **WP-B** 服務層 | KBR1 寫入器、tail/hist 切分、meta、symbols、增量重建 | `src/kstock/serving/` | WP0、A1 | 解碼後與 DuckDB 逐列相同；位元組樣本互測；全市場重建時間 |
| **WP-C** 指標（後端） | `kstock.indicators`，目錄內全部指標 | `src/kstock/indicators/` | WP0 | 黃金樣本全數通過（≤1e-9） |
| **WP-K** 常駐採集服務 | `kstock.daemon`：排程器、工作註冊（讀 `contracts/jobs.json`）、狀態機、啟動補跑、flock、sd_notify、優雅停機、`ops` 維運狀態；`kstock.ops` CLI | `src/kstock/daemon/`、`src/kstock/ops/` | WP0、J（先用假工作開發，A2 完成後接上） | 假時鐘測試：補跑、重試窗、截止判 failed、休市略過、SIGTERM 停機；鎖競爭時手動 rerun 會排隊 |
| **WP-D** API v2 | `kstock.server` app factory、各路由（含 system／metrics／logs）、request_id middleware、OpenAPI 產生、token 認證 | `src/kstock/server/` | B、C、E、J | TestClient 覆蓋所有端點；每個回應以 `contracts/api/` 的 Schema 驗證；`openapi.v2.json` 與產生結果一致 |
| **WP-E** 使用者狀態 | `app` schema 與存取層 | `src/kstock/userstate/` | WP0 | CRUD 與 schema_version 遷移測試 |
| **WP-F1** 前端骨架 | Vite/Preact 專案、資料層（KBR1 解碼、IndexedDB、meta 流程）、型別產生 | `web/src/data/`、`web/` 設定 | WP0 | 解碼器通過位元組樣本；首屏預算 |
| **WP-F2** 圖表與繪圖 | `ChartPort` 包裝 KLineChart、週月重採樣、復權切換、繪圖工具、部位規劃工具、線條存取 | `web/src/chart/` | F1 | Playwright：畫線→重整→線條還原；復權切換線條不漂移（D7） |
| **WP-F3** 前端指標 | TS 指標實作、參數面板 | `web/src/indicators/` | WP0 | 黃金樣本全數通過；5,000 根 ≤16 ms |
| **WP-F4** 殼層 UI | 搜尋、自選、版面、狀態列燈號、系統頁（工作／告警／日誌） | `web/src/ui/` | F1、D | Playwright 情境 §2.1 第 1、2、6 項；模擬紅燈時狀態列與系統頁正確顯示 |
| **WP-G** 部署與演練 | collector／api 兩個 systemd service（Restart、Watchdog）、安裝腳本、`operations.md`（含除錯 SOP） | `deploy/`、`docs/guides/operations.md` | K、A2、D | 演練：`kill -9` collector ≤ 30 s 恢復（S7）；停機跨 2 個交易日後重啟自動補齊；注入格式變更依 SOP 追到 payload（S8） |
| **WP-H** 回測（M2） | 模板註冊、工作佇列、結果模型、前端回測頁、K 線進出場標記、qlab 結果檢視 | `src/kstock/backtest/templates/`、`src/kstock/server/routers/backtest.py`、`web/src/backtest/` | C、D | 同 spec 兩次結果逐位相同；淨績效為主數字；與 `engine.py` 直接呼叫結果一致；成本依 `cost_schedule.json` 按類別與成交日查表（`pending_legislation` 區段列入 limitations） |
| **WP-I** Shioaji（M3） | adapter、自選清單分K、跨來源校驗、新聞面板 | `src/kstock/adapters/shioaji.py`、`src/kstock/validation/` | 使用者憑證與依賴同意 | mock 測試；真實環境盤中實測紀錄 |

### 10.3 依賴與並行

```mermaid
flowchart TD
    Wp0["WP0 契約"]
    J["WP-J 可觀測性"]
    K["WP-K 常駐採集"]
    A0["WP-A0 端點探勘"]
    A1["WP-A1 儲存擴充"]
    A2["WP-A2 每日入庫"]
    A3["WP-A3 復權因子"]
    A4["WP-A4 全市場回補"]
    B["WP-B 服務層"]
    C["WP-C 後端指標"]
    E["WP-E 使用者狀態"]
    D["WP-D API v2"]
    F1["WP-F1 前端骨架"]
    F2["WP-F2 圖表繪圖"]
    F3["WP-F3 前端指標"]
    F4["WP-F4 殼層 UI"]
    G["WP-G 部署"]
    H["WP-H 回測 M2"]

    Wp0 --> A1
    Wp0 --> J
    J --> A2
    J --> K
    J --> D
    A2 --> K
    A0 --> A2
    A1 --> A2
    A1 --> A3
    A1 --> A4
    A2 --> A4
    A1 --> B
    Wp0 --> C
    Wp0 --> E
    Wp0 --> F1
    Wp0 --> F3
    B --> D
    C --> D
    E --> D
    F1 --> F2
    F1 --> F4
    D --> F4
    K --> G
    D --> G
    C --> H
    D --> H
```

第一波可同時開工（WP0 完成後）：A0（可與 WP0 並行）、**J**、A1、C、E、F1、F3；第二波：A2、A3、B、F2、**K**（先接假工作），A4 在 A2 的 adapter 可用後接著開工（與每日入庫共用官方 adapter，ADR 0008）；第三波：D、F4、G（含 S7／S8 演練）；M2：H。

---

## 11. 里程碑

| 里程碑 | 完成定義 |
|---|---|
| **M0 定案** | 本檔 §13 拍板、ADR 0004、WP0 契約合併 |
| **M1 看盤 MVP** | S1～S5、S7、S8 達成；§2.1 情境 1～6 可在瀏覽器操作；collector 連續 5 個交易日無人工介入、燈號全綠 |
| **M2 回測** | §2.1 情境 7、8；S6 達成 |
| **M3 Shioaji 與盤中** | 自選清單分K、跨來源校驗週報、新聞面板 |
| M4（另案） | 即時推播、警示、投組回測 UI |

---

## 12. 風險與待驗證假設

| # | 假設／風險 | 影響 | 驗證或對策 |
|---|---|---|---|
| R1 | ~~TPEx 每日行情可穩定取得~~ **已解（2026-12-21）**：`dailyQuotes` 免金鑰、成交股數為股；殘餘風險是約 2 MB 回應偶爾讀到一半斷線 | 上櫃當日延遲 | 重試；連續失敗由 OpenAPI 最新一天備援 |
| R2 | TWSE 突發限流（HTTP 428，或 HTTP 200 加 HTML 封鎖頁） | 每日排程延遲；回補中斷 | 每日只需少量請求；回補 ≤10 次/分；沿用 60/180/420 s 退避；非 JSON 回應歸 `rate_limited` |
| R3 | 官方歷史表版式差異（上櫃 17／19 欄、早期 `0.00` 無成交、T86 2012-05 前分三表） | 回補解析錯誤或寫入假價 | WP-A0 錄製各時期樣本；以成交股數 0 判無成交；欄名對不上即 `upstream_schema_changed`（原「FinMind 整段請求上限」因 ADR 0008 不再是關鍵路徑） |
| R4 | 除權息參考價與減資事件的官方來源完整度 | 復權跳動 | WP-A3 以 qlab `$factor` 對照，差異逐筆列出 |
| R5 | KLineChart 繪圖工具涵蓋度（部位規劃工具大概需自訂 overlay） | F2 工期 | WP-F2 第一步先做 spike，不足處以自訂 overlay 補 |
| R6 | Shioaji 歷史分K起點（印象為 2020 年 3 月）與新聞能力 | M3 範圍 | WP-I 開工前依官方文件確認 |
| R7 | 2008 年前資料（官方上市 2004-02-11、上櫃 2007-04-23 起；FinMind 約 2003-08） | 「越多越好」的上限 | v1 定 2008 起；2004-02-11～2007 上市可由官方選配回補，不影響架構 |
| R8 | 全市場擴大後 qlab 既有報告的宇宙口徑 | 研究結論混淆 | 回測宇宙仍由 `UniverseSpec` 定義（AGENTS 規則），採集範圍擴大不改既有口徑 |
| R9 | 常駐程序記憶體緩慢增長（Polars／DuckDB 大物件） | 長時間運行後 OOM | 重的工作在子程序跑、跑完即釋放；`MemoryMax` 交給 systemd 設上限，超過就重啟並告警 |
| R10 | 時區與時鐘 | 排程觸發錯時 | 一律以 `Asia/Taipei` 計算；主機需開 NTP，`maintenance` 檢查時鐘偏移 |
| R11 | 日誌量（DEBUG 長開） | 磁碟耗盡 | 分類保留期 + gzip + 磁碟燈號；DEBUG 僅分類短期開啟 |
| R12 | 交易制度變更（2026-12-07 盤中零股 9:00 開盤；2026-08-10 處置股改約每 2 分鐘撮合、處置期 5 日；**2027-07-05 千元以上股票升降單位 5 元 → 1 元**、盤中零股撮合 5 秒 → 1 秒） | 升降單位、成交可行性相關邏輯若寫死會在生效日後出錯 | 升降單位、漲跌幅、處置規則一律做成「生效區間」表；KBR1 以「分」存價不受影響（最小跳動仍 ≥ 0.01 元）。制度時間軸維護在 skill `tw-market-quant` |
| R13 | 稅制期限（當沖減半至 2027-12-31；債券 ETF 停徵至 2036-12-31） | 成本模型過期 | `cost_schedule.json` 帶生效區間；每年底由 `weekly_refresh` 提醒查證 |
| R14 | 官方值發布後更正（成交量已證實分段補齊；三大法人疑似更正，2026-12-17 抽樣 24／299 檔與 FinMind 不同） | 正本留下早期版本 | `prices_final` 與 `cross_check` 次日重抓覆寫並記 `audit`；WP-A0 監測法人表更正時點 |

---

## 13. 已拍板（2026-12-21，全部採建議值）

| # | 決策 | 決定 |
|---|---|---|
| Q1 | 圖表函式庫 | KLineChart（內建繪圖）；`ChartPort` 保留替換空間 |
| Q2 | 前端框架 | Preact + Signals + Vite + TS |
| Q3 | 宇宙範圍 | 上市 + 上櫃普通股 + ETF + 兩大指數（含已下市）；不含權證、興櫃 |
| Q4 | 歷史起點 | 2008-01-01（≥ 18 年，滿足 10 年基準）；2004-02-11～2007 上市選配（官方，ADR 0008） |
| Q5 | 圖表預設價格 | 原始價，可切前復權；回測固定復權 |
| Q6 | 部署 | 單機自架，uvicorn + systemd，預設只綁本機；2026-12-25 起 API 直接送出前端並負責登入（ADR 0014） |
| Q7 | Shioaji | M3 才接；需你自行填 `.env` 憑證並同意加入 `shioaji` 依賴 |
| Q8 | 新聞來源 | 公開資訊觀測站重大訊息（官方，`ajax_t51sb10`／OpenAPI `t187ap04_L`）；媒體新聞無官方來源，FinMind 新聞資料集選配、只存標題與連結；Shioaji 經確認有新聞 API 再併入 |
| Q9 | 回測 v1 範圍 | 單標的模板回測 + qlab 結果檢視；投組參數化延至 M4 |
| Q10 | 採集服務形態（使用者追加） | 常駐 daemon + 內建排程 + 啟動補跑 + systemd 看門狗（D10）；監控燈號與告警（D11） |
| Q11 | 日誌（使用者追加） | 分類 JSONL、依日切檔與保留期、`run_id` 串連、錯誤分類、現場保存、`kstock.ops` 除錯 CLI（D12） |
