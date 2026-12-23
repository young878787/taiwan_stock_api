# 看盤終端動工計畫：工作包分波、步驟、閘門與驗收（M1 看盤 MVP → M2 回測）

狀態：**已結案（2026-12-22）**：程式全部完成並合併到 `feat/trading-terminal`（2026-12-23 隨[看盤前端改版](2026-12-22-terminal-ui-drawing-upgrade.md)一起併入 `main`），決策見 [ADR 0004](../../decisions/0004-trading-terminal-architecture.md)、[ADR 0008](../../decisions/0008-official-history-sources.md)、[ADR 0009](../../decisions/0009-market-cap-universe.md)。**M1、M2 尚未驗收**：全市場回補、正式部署、5 個交易日觀察與 H-* 人工確認都還沒做，清單見 §6.5。使用者確認：2026-12-21 §4 P1～P7 全部採建議；2026-12-22 指示開工、拍板 §6.3 所列事項，並指示先結案。建立於 2026-12-21，基準 commit `ad28ca7`。前置已完成：WP0 契約（[ADR 0007](../../decisions/0007-wp0-contracts.md)）、歷史回補改以官方來源為主（[ADR 0008](../../decisions/0008-official-history-sources.md)）。使用者 2026-12-21 指示：「詳細把動工計劃、細節、階段、驗證寫成計劃書放在 docs/plans/active 紀錄，先不實作」。

目標與架構以[設計文件](../../design/trading_terminal_architecture.md)為準（§2 成功標準 S1–S8、§5 決策 D1–D12、§6 契約、§10 工作包、§11 里程碑）。本計畫只補設計文件沒寫的部分：**執行順序、每一步的驗證指令、波次之間的閘門、需要使用者拍板的事項**。工作包的內容與擁有路徑不在這裡重複；有衝突時以設計文件為準，並回頭修正本檔。

## 0. 現況（2026-12-21，`ad28ca7`）

- **資料**：
  - `daily`：444 檔，全是上市（`market='TSE'`），來源全是 FinMind，2008-01-02 ～ 2026-12-17，約 126 萬列。
  - `institutional`／`margin`：約 300 檔，2021 年起。
  - 沒有任何上櫃列，也沒有 `adj_event`、`calendar`、指數表。
  - `data/normalized` 41 MB，磁碟剩 278 GB。
- **程式**：
  - 服務層 `kstock.{obs,ingest,serving,indicators,server,userstate,daemon}` 與 `kstock.ops`、`web/` 都還不存在。
  - 既有可用：`adapters/twse.py`、`universe/twse_whole_market.py`（MI_INDEX）、`backtest/engine.py`（已含證交稅，Sharpe 用全部交易日）、`kstock.api`（v1，不動）、`quality/checks.py`、`backfill.py`、`update.py`。
- **已知缺口**（設計文件已記載，這裡列為動工時必修）：
  - `ParquetStore.write_normalized` 是 `keep="last"`：FinMind 後寫會蓋掉官方值（WP-A1）。
  - `SYMBOL_RE = ^\d{4}$` 會漏掉 5 碼 ETF（`00878`）和帶字母的代碼（`00679B`）（WP-A2）。
  - 指標契約規定輸入不得含缺值，所以價量入庫不能寫空的成交量（ADR 0008 第 3 條）。
- **工具鏈**：
  - Python 3.12 + uv；FastAPI／uvicorn／httpx／polars／duckdb 已在依賴裡；jsonschema 在 dev 群組。
  - Node v24.21.0、npm 11.19.0 已安裝；**pnpm 未安裝**（可用 corepack 啟用）。
  - **Caddy 未安裝**；有 systemctl。
- **契約**：`contracts/` 已定案。`jobs.json` 含 9 個工作（`prices` 14:30、`prices_final` 18:00、`serving_rebuild` 在兩者之後各跑一次）；`api/` 有 18 份 Schema；黃金樣本可重產。
- **驗證基線**：`uv run pytest` 404 passed；lint 全套 0 違規；CI 只跑 lint（pytest 進 CI 規劃中、暫不實作）。

## 1. 執行設計

### 1.1 分波與閘門

工作包依設計文件 §10.3 的依賴分成五波。每一波結束時過一道閘門（G1–G5）：閘門的驗收全部通過、經使用者確認後，下一波才開工。同一波內的工作包可以平行。

- **第 1 波（基礎，全離線為主）**：WP-A0 端點探勘（唯一需要連網的）、WP-J 可觀測性、WP-A1 儲存擴充、WP-C 後端指標、WP-E 使用者狀態、WP-F1 前端骨架、WP-F3 前端指標。
- **第 2 波（資料與畫面主體）**：WP-A2 每日入庫、WP-A3 除權息與復權、WP-B 服務層、WP-K 常駐採集（先接假工作）、WP-F2 圖表與繪圖。
- **第 3 波（全量資料與 API）**：WP-A4 全市場回補（長時間真實執行）、WP-D API v2。
- **第 4 波（整合與上線）**：WP-F4 殼層 UI、WP-G 部署與演練、M1 驗收（連續 5 個交易日無人工介入）。
- **第 5 波（M2）**：WP-H 回測。

M3（WP-I Shioaji）與 M4 不在本計畫內（見 §1.4）。

### 1.2 分支與整合

- 每個工作包一個分支 `wp/<id>-<slug>`，在獨立 worktree 開發（`.claude/worktrees/` 已加入 gitignore）。主控 session 負責整合、跑全套驗證、寫回本檔的「實作結果」。
- 合併順序：同一波內，先合併「被依賴的」（例如第 1 波先合 A1、J，再合 C／E／F 系列）。每次合併後在 main 跑一次全套（§3.1 V-ALL）。
- 共用檔的所有權依設計文件 §10.1 第 2 條，這裡補兩處設計文件沒說清楚的切分：
  - `data/run/ops.sqlite3`：WP-J 擁有 `alert` 表的 DDL 與存取（`kstock.obs.alerts`，只用標準庫 sqlite3，符合 HB-10）；WP-K 擁有 `job_run` 表與其餘維運狀態。版本記在 `schema_version(component, version)` 表，各自遷移（2026-12-22 修正：單一 `user_version` 無法表達兩個元件）。
  - `rules/`：WP-J 擁有。其他工作包需要新規則時在自己的分支提出，由主控在整合時合併，並同步 `hard-boundaries.md`。
- `AGENTS.md`、`ARCHITECTURE.md`、`README.md`、設計文件：只由主控在閘門時同步，工作包分支不改。

### 1.3 每個工作包的固定流程

1. 讀設計文件中該工作包的那一列、§6 契約、skill（`kstock-project`、`twse-api`、`tw-market-quant`）。
2. **先寫會失敗的測試**（錄製樣本或黃金樣本驅動），確認失敗原因正確，再實作。
3. 新加的檢查要暫時破壞一次，證明它會擋，再還原（V2，`docs/plans/README.md`）。
4. 驗證全套：`uv run pytest`、hard-boundaries 列出的 lint 全套、個人 lint；前端另跑 `pnpm -C web lint test build`。
5. 回報實際數字（測試數、效能量測、比對差異數），寫進本檔 §5。commit 訊息不署名 Claude。

### 1.4 不在範圍

- WP-I Shioaji（分K、跨來源校驗、新聞面板）：需要使用者憑證與依賴同意，屬 M3。
- M4（即時推播、警示、投組回測 UI）。
- qlab 基準改為官方報酬指數（ADR 0008 第 6 條，另案）、qlab 既有報告與宇宙口徑（AGENTS 規則不動）。
- 2004-02-11 ～ 2007 的上市選配回補（R7）。
- pytest 與前端測試加入 CI（使用者已決定暫不實作）。
- 既有 `kstock.api`（v1）、`features/technical.py`（qlab 依賴）不修改。

## 2. 實作步驟

每個工作包列出：交付、步驟（箭頭後為驗證指令）、完成定義。路徑依設計文件 §10.2 的擁有路徑。

### 第 1 波

#### WP-A0 端點探勘（需要連網；時段與頻率依 §4 P4）

交付：`tests/fixtures/http/<source>/<endpoint>/<case>.{json,csv}` 錄製樣本；設計文件附錄「官方端點欄位對照」（新檔 `docs/design/trading_terminal_endpoints.md`，由設計文件 §6 連結）。

1. 一次性錄製腳本放 scratchpad，不入 repo。請求間隔 ≥ 6 秒（≤ 10 次/分），總量約 150～200 次。要錄製的案例：
   - **上市行情 MI_INDEX**：2004-02-11（首日）、2008-01-02、2015-06-01（漲跌幅改 10% 首日）、2026-12-17，各一份；休市日 2026-01-01 一份；另錄 14:10、14:50、17:40 三個時點的當日版本（成交量分段補齊）。
   - **上櫃行情 dailyQuotes**：17 欄與 19 欄兩種版式各一日；含 `0.00` 無成交列的早期日一份；2007-04-23（首日）一份。
   - **三大法人**：T86 2012-05-02、2026-12-17；TWT38U／TWT44U／TWT43U 2008-01-02；上櫃 insti/dailyTrade 2014-12-01，以及 2014-11-28 的空表。
   - **融資券**：MI_MARGN 與 margin/balance，2008-01-02 與最近一日。
   - **其他**：TWT49U、exDailyQ 各一整年；MFI94U 一個月；休市日公告；鉅額交易 BFIAUU 一日；公開資訊觀測站 t51sb10 分頁兩頁。
   - **限流封鎖頁**：HTTP 200 的 HTML 封鎖頁，遇到就保存；沒遇到則依第三方描述合成一份，並標註為合成。
   → 每個檔案都能解析，`stat`／欄名與 skill `twse-api` 端點清單一致。
2. 樣本脫敏：不得含 token、cookie。→ `grep -rniE "token|authorization|cookie" tests/fixtures/http` 為 0 筆。
3. 欄位對照表：逐欄寫出官方欄名 → Normalized Schema 欄位、單位（股／張／元）、民國年與千分位處理方式、無成交與停牌的表示法。
4. 與庫內 FinMind 值比對（上市 2015-06-01、2026-12-17 的價量；2026-08-26 的法人與融資券）→ 差異數寫進附錄；ADR 0008 已知 2026-12-17 法人 24 檔不同，要列出明細。
5. **法人更正監測**：連續 3 個交易日，分別在 16:30、18:00、21:00 與次日 08:00 抓 T86 與 insti/dailyTrade，比對版本差異，找出最終值的穩定時點。→ 附錄記錄時點；若與 `jobs.json` 的 `institutional`（16:30 觸發、19:00 截止）不符，提出契約修改。

完成定義：每個 WP-A2／A3／A4 會用到的端點都有錄製樣本與欄位對照；比對差異逐筆有解釋。

#### WP-J 可觀測性基礎（`src/kstock/obs/`）

1. 模組（直接底下 ≤ 10 個程式檔）：
   - `logging_setup`：設定入口與分類 handler。
   - `formatter`：JSON 一行一事件、遮罩。
   - `context`：contextvars，自動帶 `run_id`／`job`／`request_id`。
   - `errors`：`error_type` 列舉，以及例外 → 分類的對照，未歸類一律 `bug`。
   - `alerts`：去重、恢復、選配 webhook。
   - `health`：D11 燈號判定，freshness 截止時間讀 `contracts/jobs.json`。
   - `metrics`：Prometheus 文字格式。
   - `retention`：7 天後 gzip、依分類保留期刪除。
   - `clock`：注入式台北時鐘，給假時鐘測試用。
2. 先寫測試（`tests/obs/`）：
   - 每個分類寫到 `data/logs/<category>/<category>-YYYY-MM-DD.jsonl`；用假時鐘跨午夜時要切檔。
   - 每筆事件都要通過 `contracts/log_event.schema.json`（以 jsonschema 驗證），且 logger 第二段等於 category。
   - 遮罩：FinMind token 出現在 URL query、`Authorization` header、webhook URL、例外訊息裡，都必須遮掉。
   - stdout 只收 WARNING 以上。
   - 告警以 `(rule, key)` 去重；解除時發一則恢復；webhook 送達失敗只記日誌、不拋例外。
   - 燈號：D11 每一列至少各有一個綠／黃／紅案例（表格驅動），包括 16:00、19:00、23:30 截止前後各一分鐘。
   → `uv run pytest tests/obs`
3. V2：暫時在 `src/kstock/obs/` 放一個 `print` → `rule:service-no-print` 擋下；暫時讓 formatter 不遮罩 → 遮罩測試失敗；兩者都還原。

完成定義：其他工作包只要 `from kstock.obs import get_logger, run_context` 就能用，不需自行設定 handler（HB-07）。

#### WP-A1 儲存擴充（`models/schema.py`、`storage/`）

1. 新增三張表，同步 `TABLES`、`TABLE_DTYPES` 與 `DuckStore.register_views` 的預設 tuple（AGENTS 規則）：
   - `adj_event`：`symbol, ex_date, prev_close, ref_price, kind, source`，鍵為 `(symbol, ex_date)`。
   - `calendar`：`date, is_trading_day, market, note, source`。
   - `index_daily`：`index_id, date, close, source`。ADR 0008 第 6 條要入庫的報酬指數需要這張表，設計文件 D2 未列，閘門 G1 時補進設計文件。
2. `write_normalized` 依 `source` 優先序合併：`twse = tpex > finmind > shioaji`；同優先序才 last-wins；低優先序只能補洞，不能覆寫。回傳寫入統計（新增／更新／因優先序被擋），供 audit 使用。
   - 先寫的真值表測試：官方先寫再 FinMind 後寫；FinMind 先寫再官方後寫；同為官方時重寫；FinMind 補官方缺的鍵；混合批次。
   → `uv run pytest tests/storage`
3. 既有資料零變動：對現有 `data/normalized/daily` 的一個年度檔，以相同內容重寫一次，sha256 不變（在 tmp 複本上做）。→ R-A1
4. V2：暫時把優先序改回 `keep="last"` → 真值表測試失敗，再還原。

完成定義：既有 404 個測試全綠，新增測試涵蓋真值表的每一格。

#### WP-C 後端指標（`src/kstock/indicators/`）

1. 每個指標一個 Polars 實作，依 `contracts/indicators.json` 的 id 註冊；輸入含 null／NaN 時 raise；遞迴式（EMA、RSI、KD）以 numpy-free 的 Polars 表達式或逐根迴圈實作，自行選擇，只要對上樣本。
2. 測試讀 `contracts/fixtures/indicators/*.json` 全部比對，容許誤差 `1e-9·max(1,|b|)`；null 必須對 null。→ `uv run pytest tests/indicators`
3. 參數驗證：超出 `min`／`max` 或違反 `constraints`（`fast < slow`）時 raise，供 WP-D 回 422。
4. V2：暫時改動一個樣本值 → 失敗，再還原；`rule:contract-tools-not-imported` 已防止 import 參考實作。

完成定義：3 份樣本、全部參數組（共約 60 組輸出）都通過。

#### WP-E 使用者狀態（`src/kstock/userstate/`）

1. `data/app.sqlite3`（WAL）四張表：watchlists、layouts、drawings（每檔一列，存 `drawing.schema.json` 本體）、backtest_runs（M2 使用，先建表）；`user_version` 遷移。
2. 存取層在寫入前以契約 Schema 驗證；layout 的指標 id 必須存在於指標目錄。測試用 jsonschema 驗證輸出。
3. 測試：CRUD、以 `id` 冪等 upsert、遷移從 v0 → v1、兩個連線同時寫不損毀資料。→ `uv run pytest tests/userstate`

#### WP-F1 前端骨架（`web/`；工具鏈依 §4 P2）

1. 以 corepack 啟用 pnpm，建立 Vite + TypeScript（strict）+ Preact + Signals 專案；ESLint 規則：禁 `console.log`；資料只能經 `web/src/data` 取得（`no-restricted-imports`）。
2. `web/src/data`：
   - KBR1 解碼器（DataView／TypedArray，零拷貝）。
   - 復權因子計算。
   - meta → tail → hist 載入流程。
   - IndexedDB 快取。
   - 型別：OpenAPI 在第 3 波才會產生，先以 `json-schema-to-typescript` 從 `contracts/api/*.schema.json` 產生，WP-D 完成後改為由 OpenAPI 產生，兩者須一致。
3. Vitest：
   - 解碼 `contracts/fixtures/kbr/` 全部合規樣本，與 `manifest.json` 的 columns 逐值相同；違規樣本回傳相同錯誤代碼。
   - 復權結果與 `contracts/fixtures/adjust/` 一致（≤ 1e-9）。
   - meta 流程用 fake-indexeddb 測試。
   → `pnpm -C web test`
4. 建置預算：`pnpm -C web build` 後，首屏 JS+CSS gzip ≤ 200 KB；寫一支量測腳本輸出數字。

#### WP-F3 前端指標（`web/src/indicators/`）

1. TS 實作全部 7 個指標，讀同一批黃金樣本比對（≤ 1e-9）。→ `pnpm -C web test indicators`
2. 效能：5,000 根改參數重算 ≤ 16 ms（Vitest bench，取中位數；附機器規格）。

#### 閘門 G1

- 主控補上 P5 的重採樣契約（第 2 波開工的前提）。
- §3.1 V-ALL 全綠；A1、J、C、E、F1、F3 各自的完成定義達成。
- WP-A0 附錄完成，比對差異逐筆有解釋，使用者確認（H-A0）。
- 設計文件補上 `index_daily` 表與 `ops.sqlite3` 的切分。

### 第 2 波

#### WP-A2 每日入庫（`src/kstock/ingest/`、官方 adapter）

1. Adapter（`adapters/`）：
   - 擴充 `twse.py`：MI_INDEX 價量與指數、T86 與三張分表、MI_MARGN、休市日、BFIAUU。
   - 新增 `tpex.py`：dailyQuotes、insti/dailyTrade、margin/balance。
   - 張→股只在 adapter 層換算。
   - 代碼篩選：納入 4 碼股、5～6 碼 ETF（含尾碼 B／L／R／U 等）；排除權證與牛熊證（6 碼純數字或特定前綴，以 A0 對照表為準）。
2. 工作入口（可被 daemon 呼叫的純函式，參數為交易日）：`prices`、`prices_final`、`institutional`、`margin`、`calendar`、`index`。
   - `prices_final` 的採用條件：證交所端相隔 ≥ 1 分鐘抓兩次、內容相同，且 BFIAUU 已公布。
3. 品質閘門（§8）：筆數 ≥ 前一交易日 × 0.95、價格關係、量 ≥ 0、同鍵唯一。不通過 → 寫入 `data/quarantine/`、告警、正本不動。解析失敗時保存現場檔 `data/logs/payloads/<run_id>/`。
4. 錯誤分類：HTTP 200 非 JSON → `rate_limited`；欄名對不上 → `upstream_schema_changed`；交易日回空表 → `upstream_not_ready`；休市 → `holiday`。
5. 測試（以 A0 錄製樣本經 httpx MockTransport 端到端）：
   - 一日全市場入庫，重跑一次正本 sha256 不變（冪等）。
   - 上櫃 `0.00` 列寫成 null 價、0 量。
   - 17 欄與 19 欄版式都能解析。
   - ETF 有入庫、權證被排除。
   - 閘門破壞測試會擋。
   - 每次寫入都有 audit 事件。
   → `uv run pytest tests/ingest`
6. R-A2：在暫存資料目錄（`KSTOCK_DATA_DIR=<scratch>`）對最近一個交易日真實執行全部工作一次，與庫內 FinMind 列比對差異數。上市價量預期 0 差異；法人差異需逐筆歸因。

#### WP-A3 除權息與復權（`ingest/corporate.py`、`serving/adjust.py`）

1. TWT49U／exDailyQ（一次一年）→ `adj_event`。減資、分割的官方來源由 A0 確認；查不到時列為已知限制，不硬湊。
2. `serving/adjust.py`：前／向後復權因子（自行實作，對 `contracts/fixtures/adjust/` 驗證）。
3. 與 qlab `$factor` 對照：對庫內 444 檔，以向後復權因子比值和 `daily_pv.h5` 的 `$factor` 比對，相對差 > 1e-6 的事件列成清單、逐筆解釋。→ R-A3 + 使用者確認（H-A3）。
4. 指定案例測試：現金股利、股票股利、現金加股票、減資，各至少一個真實案例（由 A0 樣本挑選）。

#### WP-B 服務層（`src/kstock/serving/`）

1. KBR1 寫入器（自行實作，對位元組樣本互測）；tail／hist 切分（tail＝去年 1/1 至今）；檔名帶內容雜湊；meta 含 `provisional_volume_date`；symbols 清單；增量重建，只重建受影響的檔。
2. 預壓縮 `.br`：以 Python `brotli` 產生（§4 P3），檔名同未壓縮檔加 `.br`。
3. 測試：
   - 全部分塊解碼後與 DuckDB 查詢逐列相同（用測試資料）。
   - meta 與 symbols 通過 `contracts/api` 的 Schema。
   - 雜湊檔名穩定：同內容同名。
   → `uv run pytest tests/serving`
4. R-B：以真實正本全量重建一次，量測重建時間（預算 ≤ 5 分鐘）與單檔 18 年分塊大小（br 後 ≤ 60 KB），並列出最大的 10 檔。

#### WP-K 常駐採集服務（`src/kstock/daemon/`、`src/kstock/ops/`）

1. asyncio 單執行緒排程器：
   - 工作註冊讀 `contracts/jobs.json`。
   - 狀態機 `scheduled → running → success`，另有 `retry_wait`、`failed`、`quarantined`、`skipped_holiday`。
   - 啟動補跑、flock `data/run/collector.lock`、sd_notify 心跳（標準庫 socket）。
   - SIGTERM 優雅停機（上限 60 秒）、每個工作 timeout。
2. `kstock.ops` CLI：`status`、`jobs`、`logs`（DuckDB 讀 JSONL）、`payload`、`rerun`（拿鎖、冪等）、`alerts`。
3. 假時鐘測試（先用假工作）：
   - 補跑缺漏的 3 個交易日，依日期順序。
   - 重試窗內 `upstream_not_ready` 不告警；過截止 → `failed` 並告警。
   - 休市略過。
   - `prices` 與 `prices_final` 各觸發一次 `serving_rebuild`。
   - 鎖被占用時 `ops rerun` 排隊。
   - SIGTERM 時進行中的工作完成後才退出。
   - sd_notify 以假 socket 驗證心跳間隔。
   → `uv run pytest tests/daemon tests/ops`
4. 接上 A2 的真實工作後，R-K：在暫存資料目錄以前景模式跑一個完整交易日（14:30 → 次日 08:00），所有工作 `success`，燈號綠。

#### WP-F2 圖表與繪圖（`web/src/chart/`）

1. **先做 spike（R5）**：確認 KLineChart 內建 overlay 涵蓋 `drawing.schema.json` 的 9 種工具；不足的（預期是多空部位規劃）列出自訂 overlay 的工作量，回報後再繼續。
2. `ChartPort` 介面包住 KLineChart。功能：
   - 週／月重採樣：依 §4 P5 已補進契約的規則，對 `contracts/fixtures/resample/` 驗證。
   - 原始價／前復權切換：線條錨點依 D7 換算，不漂移。
   - 9 種繪圖工具；部位規劃（進場、停損、目標、風險報酬比、以張計的部位與金額）。
3. 線條存取：WP-D 完成前以 mock API 開發。
4. Playwright：
   - 畫線 → 重整 → 線條還原。
   - 切換前復權後，錨點顯示價等於樣本 `anchors_forward`。
   - 5,000 根拖曳縮放 60 fps（trace）。

#### 閘門 G2

- V-ALL 全綠；R-A2、R-A3（H-A3 已確認）、R-B、R-K 數字寫入 §5；F2 spike 結論已確認。

### 第 3 波

#### WP-A4 全市場回補（`src/kstock/backfill.py`；長時間真實執行，時段依 §4 P4）

1. 官方逐日回補：
   - 上市 MI_INDEX／T86（2012-05-02 前用三張分表）／MI_MARGN／TWT49U；上櫃對應四表。
   - 上市 ≤ 10 次/分；checkpoint 續跑；拿 collector 鎖。
   - 逐日名單即成員；下市日以官方終止上市清單為準；代碼重用依存在區間裁切。
   - 2008-01 ～ 2014-11 的上櫃法人由 FinMind 補，保留 `source='finmind'`。
2. `--dry-run` 列出各表、各市場的請求數與預估時間。→ 數字與 ADR 0008 的估算（上市約 31 小時）相符。
3. 執行前：備份 `data/normalized`（約 41 MB），記錄每個年度檔的 sha256 當基準。
4. 真實執行（背景、可中斷續跑）。結束後：
   - 覆蓋率報告：各市場 × 各年，應有／實有檔數，對照下市 manifest（S1）。
   - audit 統計：被官方覆寫的 FinMind 列數。
   - 抽樣 10 個交易日，官方與 FinMind 的收盤價、成交股數 0 差異（S3）。
5. qlab 不受影響：`uv run python -m qlab verify-data` 通過。以回補前的 commit 為基準重跑 `qlab backtest`（預設參數），報告除產出時間外逐行相同；若不同，停下回報。

#### WP-D API v2（`src/kstock/server/`）

1. App factory、路由分檔（§6.1 全部端點）。其他：
   - request_id middleware，回傳 `X-Request-ID`。
   - Bearer token：只在對外綁定時啟用。
   - 快取標頭：ETag、immutable、no-store。
   - 開發模式以 StaticFiles 送 `/serve`。
   - `/metrics`。
2. 每個回應在測試裡以 `contracts/api/` 的 Schema 驗證（TestClient，覆蓋全部端點與錯誤路徑 404／422）。
3. 產生 `contracts/openapi.v2.json` 並提交；測試檢查「程式產生的結果＝提交版」。前端型別改為由 OpenAPI 產生，並與 F1 先前由 Schema 產生的型別比對一致。
4. → `uv run pytest tests/server`；V2：暫時讓一個路由回傳缺欄位 → Schema 驗證測試失敗。

#### 閘門 G3

- S1、S3 的覆蓋率與比對報告完成，經使用者確認（H-A4）；qlab 報告不變；V-ALL 全綠。

### 第 4 波

#### WP-F4 殼層 UI（`web/src/ui/`）

1. 搜尋（代碼、名稱、注音以外的中文前綴）、自選、多版面、狀態列燈號與「資料至 YYYY-MM-DD」、系統頁（工作、告警、日誌，可點 `run_id`）。
2. Playwright 情境：§2.1 第 1、2、6 項；以 mock 讓 `/system/status` 回紅燈，確認狀態列與系統頁正確顯示。
3. 效能量測（§7）：冷啟動 ≤ 1.0 秒、熱切換 ≤ 150 毫秒、冷切換 ≤ 300 毫秒（區網、Playwright + `performance.mark`）。

#### WP-G 部署與演練（`deploy/`、`docs/guides/operations.md`）

1. `deploy/`：
   - systemd unit 範本兩個：`kstock-collector`（`Restart=always`、`WatchdogSec=120`、`MemoryMax`）、`kstock-api`。
   - Caddyfile 範本：靜態送 `web/dist` 與 `data/serve`、`/api` 反向代理。
   - 安裝需要 sudo，由使用者執行（§4 P6）。
2. `operations.md`：安裝、升級、除錯 SOP（D12）、燈號對照、常見 `error_type` 處置。
3. 演練（R-G，每項記錄時間戳）：
   - `kill -9` collector，≤ 30 秒被拉起（S7）。
   - 停機跨 2 個交易日後重啟，自動補齊（S7）。
   - 注入上游格式變更（以 mock 端點回傳改名欄位），依 SOP 從燈號追到 payload，全程 ≤ 5 分鐘出現在狀態頁（S7、S8）。

#### M1 驗收

- §2.1 情境 1～6 在瀏覽器可操作（H-M1，附錄影或截圖）。
- S1～S5、S7、S8 全部有量測數字。
- collector 連續 5 個交易日無人工介入、燈號全綠；S2 的時間戳逐日列出：開高低收 15:00 前、最終量 18:30 前、法人 17:00 前、融資券 22:00 前。

### 第 5 波（M2）

#### WP-H 回測

1. 模板：`ema_cross`、`macd_cross`、`rsi_band`、`breakout`。訊號以 `kstock.indicators` 計算，依 `strategy_spec.schema.json` 的 `$defs` 定義（含有狀態的 `rsi_band`、`breakout`）；每個模板先以手算小序列寫測試。
2. 成本依 `cost_schedule.json` 按類別與成交日查表。需擴充 `engine.run_backtest`，讓 `fee_rate`／`tax_rate` 可接受逐根序列，並保持純量用法向下相容（§4 P7）。`pending_legislation` 區段要列入結果的 limitations。
3. 程序內工作佇列（`ProcessPoolExecutor`，1～2 個）、狀態存 `app.sqlite3`。結果符合 `backtest_result.schema.json`，含 `data_version`、`spec_hash`、淨／毛／基準三組指標、交易明細（成交價為原始價）。
4. 前端回測頁：表單由 Schema 產生；淨值 vs TAIEX 含息報酬指數；K 線進出場標記；qlab 報告檢視（唯讀）。
5. 驗收：
   - S6：同 spec＋同資料版本兩次結果逐位相同。
   - 與直接呼叫 `engine.py` 的結果一致。
   - 淨績效為主數字。
   - 一個債券 ETF 案例跨 2017-01-01，稅率切換正確。

## 3. 驗收計畫

### 3.1 自動化（離線）

| 項目 | 指令 | 通過標準 | 失敗時 |
|---|---|---|---|
| V-ALL 全套 | `uv run pytest`；`uvx ruff@0.17.5 check .`；`uvx --from ast-grep-cli@0.51.2 ast-grep test && … scan`；`python3 scripts/check_file_lines.py && python3 scripts/check_dir_files.py && python3 scripts/check_lint_sync.py`；個人 lint | 0 failed、0 違規；測試數只增不減（基線 404） | 修到通過，不放寬規則 |
| V-WEB 前端 | `pnpm -C web lint && pnpm -C web test && pnpm -C web build` | 0 error；建置預算報告 ≤ 200 KB | 修程式 |
| V-CONTRACT 契約 | `uv run pytest tests/contracts`；`uv run python contracts/tools/gen_fixtures.py --check` | 全過；樣本無差異 | 改契約須依變更流程（`contracts/README.md`） |
| V-GOLDEN 雙實作一致 | 後端 `tests/indicators`、前端 Vitest 指標與 KBR 測試 | 全部樣本 ≤ 1e-9；KBR 逐值相同、錯誤代碼一致（S5） | 以參考實作為準修正式實作 |
| V2 檢查會咬人 | 每個工作包至少一項（列在各工作包步驟中） | 破壞時 FAIL、還原後 PASS，`git diff` 不含暫時修改 | 測試寫錯，修測試 |

### 3.2 真實環境

| 項目 | 操作 | 通過標準 | 失敗時 |
|---|---|---|---|
| R-A0 | 錄製樣本並與 FinMind 比對 | 差異逐筆有解釋 | 停下回報 |
| R-A1 | 以相同內容重寫既有年度檔（tmp 複本） | sha256 不變 | 停下回報 |
| R-A2 | 暫存資料目錄真實跑一日全部工作 | 上市價量與 FinMind 0 差異；其他差異逐筆歸因 | 停下回報 |
| R-A3 | 復權因子 vs qlab `$factor` | 相對差 > 1e-6 的事件逐筆解釋 | 停下回報 |
| R-B | 全量重建服務層 | ≤ 5 分鐘；單檔分塊 br 後 ≤ 60 KB | 量測找瓶頸，不跳過 |
| R-K | 前景跑完整一個交易日 | 全部工作 success、燈號綠 | 依 SOP 追 `run_id` |
| R-A4 | 全市場回補 | 覆蓋率報告；抽樣 10 日 0 差異；qlab 報告與基準逐行相同 | 停下回報 |
| R-G | S7／S8 演練 | 每項在預算時間內完成，附時間戳 | 修部署或程式 |
| R-M1 | 連續 5 個交易日無人工介入 | 燈號全綠；S2 時間戳逐日達標 | 記錄事故、修正後重新計日 |

### 3.3 人工（使用者判斷）

| 項目 | 做法 | 通過標準 |
|---|---|---|
| H-A0 | 回報端點附錄、比對差異、法人更正時點 | 使用者接受，或指定調整 `jobs.json` |
| H-A3 | 回報復權差異清單 | 使用者接受解釋 |
| H-A4 | 回報覆蓋率報告與 audit 統計 | 使用者接受 |
| H-F2 | 回報 KLineChart spike 結論 | 使用者接受自訂 overlay 範圍 |
| H-M1 | 附情境 1～6 的錄影或截圖、效能數字 | 使用者確認 M1 |
| H-M2 | 附回測頁截圖、S6 重現紀錄 | 使用者確認 M2 |

### 3.4 不在本次範圍

- 跨瀏覽器相容性：只驗 Chromium（Playwright）；其他瀏覽器留待 M1 後人工抽查。
- 對外網路部署的資安稽核：v1 只綁本機或內網（D9）。
- 盤中資料與分K（M3）。

## 4. 已拍板事項（使用者 2026-12-21：全部採建議）

- **P1 執行方式**：每個工作包一個 worktree 平行開發，由主控 session 依 §1.2 整合。
- **P2 前端工具鏈**：以 corepack 啟用 pnpm，新增以下依賴（WP-F1 開工時加入，版本鎖在 `web/pnpm-lock.yaml`）：
  - 執行期：preact、@preact/signals、klinecharts、idb-keyval。
  - 開發：vite、typescript、eslint、vitest、fake-indexeddb、json-schema-to-typescript、openapi-typescript、@playwright/test（只裝 Chromium）。
- **P3 預壓縮**：服務層以 Python `brotli` 預壓 `.br`，WP-B 開工時加入執行期依賴；Caddy 只送預壓檔，不做即時壓縮。
- **P4 真實網路作業**：
  - 一律 ≤ 10 次/分；避開 14:00–19:30（官方發布時段，也是 `prices`／`prices_final` 執行時段），以免與每日工作搶限流額度。
  - A0 錄製：約 150～200 次請求。法人更正監測必須在發布時段抓取，但只抓 T86 與 insti/dailyTrade，每個時點 2 次請求，不受上一點限制。
  - A2 真實一日：盤後 19:30 之後執行。
  - A4 全量回補：夜間與週末分批，checkpoint 續跑。
- **P5 週／月 K 重採樣規則**：第 2 波開工前，由主控補進契約（`contracts/fixtures/resample/` 與參考實作，依契約變更流程同步設計文件 §6）。規則：
  - 週＝同一 ISO 週的交易日，月＝同一曆月。
  - 開＝第一根開、高＝最高、低＝最低、收＝最後一根收；量與金額加總。
  - 先復權再重採樣；暫值量照樣加總並標示。
- **P6 部署**：Caddy 的安裝（apt 或官方套件庫，由使用者選）與 systemd unit 的啟用，由使用者以 sudo 執行；`deploy/` 只提供範本與指令。
- **P7 引擎擴充**：WP-H 讓 `run_backtest` 的 `fee_rate`／`tax_rate` 可接受逐根序列，純量用法向下相容。改動前後以 `qlab backtest` 預設參數比對，報告須逐行相同。

## 5. 風險與假設

- **平行合併衝突**：`models/schema.py`、`rules/`、設計文件是熱點。由 §1.2 的所有權切分與「主控在閘門同步文件」降低風險；衝突時以先合併者為準，後合併者 rebase。
- **TWSE 限流**（R2）：回補中斷時 checkpoint 續跑；若每分鐘 10 次仍被封鎖，降到 6 次並回報，回補時間會拉長。
- **官方版式差異**（R3）：只能靠 A0 的樣本涵蓋率。回補時遇到新版式，一律歸為 `upstream_schema_changed` 並停下，不猜測解析。
- **KLineChart 涵蓋度**（R5）：spike 結果可能讓 F2 工期加倍；部位規劃工具預期要自訂 overlay。
- **2027 年休市日**：官方通常在年底公告。若 calendar 工作抓不到，以「實際有無成交」判斷，並記 `upstream_not_ready`。
- **連續 5 個交易日驗收**會遇到年底、春節長假（2027-02），實際所需的日曆時間可能超過 1 週。
- **成本假設**：債券 ETF 2027 年起的稅率（`pending_legislation`）與受益證券稅率仍待查證；WP-H 開工時重新查證。
- **工期**：本計畫不承諾時間，各工作包回報實際耗時，閘門時更新。

## 6. 實作結果

2026-12-22 填寫，整合分支 `feat/trading-terminal`（未 push）。工作包 A0、A1、A2、A3、A4、B、C、D、E、F1～F4、G、H、J、K 的**程式**全部合併；
真實全市場回補、正式部署與 5 個交易日觀察**尚未執行**，因此 M1、M2 都還沒有驗收；使用者 2026-12-22 指示先結案，未完成項目見 §6.5。

### 6.1 自動化

| 項目 | 結果（2026-12-22） |
|---|---|
| V-ALL | pytest 2,274 passed／收集 2,274（基線 404）；ruff、ast-grep test＋scan、行數／檔數／同步檔檢查 0 違規 |
| V-WEB | lint 0 error；Vitest 341 passed；首屏 JS+CSS 37.86 KB gzip（上限 200） |
| E2E（Playwright Chromium，本機＋假 API） | 36／36；冷切換 51 ms、熱切換 42 ms（中位數）。**不是區網量測** |

### 6.2 真實環境

| 項目 | 狀態 | 結果 |
|---|---|---|
| R-A0 | 完成 | 端點附錄 §8 |
| R-A3 | 完成 | 對照 4,726 事件：一致 2,269、差異 2,457，歸因見端點附錄 §5；**15 件無法歸因** |
| R-B | 部分 | 現有正本 444 檔 13.3 秒，最大分塊 54.3 KB。推估：2,000 檔約 58.5 秒；回補滿 18 年後 2330、2454 約 65～68 KB，**會超過 60 KB 預算** |
| R-A2 | 完成 | 2026-12-22 21:35 以正本副本對 12-22 真實執行 5 項每日工作（`prices`、`prices_final`、`institutional`、`margin`、`refresh_calendar`），18 次請求，無失敗、無隔離。與庫內 FinMind 比對（只有上市可比）：日K 12-17 共 299 檔、融資券 08-26 共 298 檔，逐欄 0 差異；法人 12-17 共 299 檔，24 檔有差異，分類為外資買賣同增 11、投信 9、兩者皆有 4。上櫃沒有 FinMind 列可比 |
| R-K | 進行中 | 2026-12-22 21:37～23:52 前景執行。`corporate` 三次補跑中兩次 `TWT49U` 逾時（進入 30 分鐘後重試）、一次成功（2,938 筆） |
| R-A4 | 已排程 | 使用者 2026-12-22 同意，當晚 23:55 開始。dry-run：上市 16,961 次（28.3 小時）、上櫃 12,880 次（21.5 小時），合計約 1.5 個日曆天。加入 `issued_shares` 後重算：合計 30,297 次、約 28.6 小時 |
| R-G | 完成 | 7 項全數通過（最終版，20:22～20:41）：`kill -9` 後 10.5 秒就緒（門檻 30 秒）；停機 2 個交易日後 2.1 秒補齊；上游改版 0.8 秒後紅燈，依 SOP 1.9 秒（腳本執行時間）查到原始回應。詳見[維運手冊](../../guides/operations.md) §9 |
| Caddy | 完成 | 2.11.9 實測認證、分塊、快取、跨站寫入與瀏覽器全流程（維運手冊 §2.3） |
| R-M1 | **未開始** | 需要先部署，再連續觀察 5 個交易日 |

### 6.3 需要使用者判斷

H-A0、H-A3、H-A4、H-F2、H-M1、H-M2 都還沒有確認。另有下列決定會影響後續：

1. 單檔分塊預算：使用者 2026-12-22 決定由 60 KB 放寬到 80 KB（設計文件 §7）；回補後以實際大小驗收。
2. `corporate` 是否提早執行（目前除權息當天 14:30～21:45 的前復權圖會有假跳空）：先觀察幾天再定。

使用者 2026-12-22 已拍板：研究宇宙改為市值前 100 名企業並提供 API（[ADR 0009](../../decisions/0009-market-cap-universe.md)）；執行全市場回補；qlab `$factor` 改用官方事件，修正減資與分割的 117 件假報酬（既有報告數字會改變）；回測頁加「同標的買進持有」對照；封閉式基金維持排除。

計畫外新增（使用者 2026-12-22 要求）：

| 工作 | 結果 |
|---|---|
| WP-M 市值排名與 `GET /api/v2/universe/market-cap` | 完成。以正本副本加真實 2026-12-21 官方資料驗證：1,962 檔普通股可排名，前 100 名上市 89、上櫃 11，全部有當日價格與股數。歷史名單等回補 |
| WP-R 回測頁「同標的買進持有」 | 完成。2330、EMA 12/26、2012-01-02～2026-12-17、資料版本 `2026-12-17+6cf478f6`、未含息：策略淨 +729.91%，買進持有 +2,682.73% |
| WP-Q qlab 市值宇宙與官方復權 | 程式完成。以三期真實快照（2026-05～07 月底）實跑 `backtest --mcap-top-n 100` 確認串接；**正式績效要等回補與重新匯出**。既有 h5 上的預設回測與 `--oos 0.7` 結果改動前後逐行相同 |

### 6.4 已知限制

- 正本目前沒有 `adj_event` 與 `index_daily`，因此回測頁的報酬**未含息**、也沒有大盤基準，頁面會標示。
- 官方端點查不到 2011 年以前的上市減資與 2013 年以前的上櫃減資。
- collector 死掉時不會自己發告警，只有 API 燈號會在約 300 秒後轉紅（維運手冊 §8.6）。

### 6.5 結案時未完成的項目

| 項目 | 狀態與下一步 |
|---|---|
| R-K 完整一日 | 演練執行到 2026-12-22 23:52，結果未填 |
| R-A4 全市場回補 | 排定 2026-12-22 23:55 開始；完成後照[回補操作說明](../../guides/backfill.md)的驗證清單檢查 |
| qlab 資料重建 | 回補完成後，依操作說明「回補後重建 qlab 資料」執行；在此之前沒有新宇宙的正式績效數字，`data/qlab/qlib_data` 也有 14 個被舊測試覆蓋的檔案待復原 |
| 正式部署 | 需要使用者以 sudo 安裝 Caddy 並啟用 systemd（[維運手冊](../../guides/operations.md)） |
| R-M1 | 部署後連續觀察 5 個交易日 |
| H-A0、H-A3、H-A4、H-F2、H-M1、H-M2 | 等使用者確認 |
| `corporate` 是否提早 | 等使用者決定（§6.3） |
| R-B 分塊大小 | 回補並重建服務層後，確認最大分塊 ≤ 80 KB |
