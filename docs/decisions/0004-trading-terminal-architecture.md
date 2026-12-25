# 0004 看盤／繪圖／回測 Web 終端的目標架構

- 狀態：採用（後果段「新增 ast-grep 規則（禁止 print）由 WP-J 實作」已由 [0005](0005-hard-boundaries.md) 提前落地；第 7 條的成本口徑由 [0006](0006-cost-by-security-type.md) 補充為依證券類別計）；契約由 [0007](0007-wp0-contracts.md) 定案；第 1 條「舊資料商只做歷史回補」被 [0008](0008-official-history-sources.md) 修改為歷史回補也以官方為主、舊資料商校驗與補洞，第 9 條的價量工作由 0008 補充為兩段；分K 與盤中行情的來源、程序位置與推播方式被 [0012](0012-intraday-in-api-process.md) 修改；第 2 條的儲存、設計文件 D2 與 D9 的認證被 [0014](0014-single-release-postgres.md) 修改；第 7 條被 [0016](0016-backtest-v2.md) 修改
- 日期：2026-12-21
- 來源：[設計文件](../design/trading_terminal_architecture.md)；使用者 2026-12-21 的決定（§13 全部採建議值，另追加常駐採集服務與日誌除錯架構）

## 背景

要做一個可看盤、畫線、即時重算指標、規劃交易、檢視回測的自架 Web 終端，要求載入極快、全市場至少 10 年資料，資料由伺服器每日自動從官方端點入庫，Shioaji 為輔，以 FastAPI 統一對外，之後交給多個 agent 平行實作。

2026-12-21 盤點：daily 1,260,047 列、444 檔、2008-01-02 ~ 2026-12-17，全部來自舊資料商（非全市場）；TPEx 每日端點未解；`features/technical.py` 的 RSI 以 ewm 近似並補 50，與看盤慣例不同；既有 FastAPI 只有作業用 SQLite CRUD；無前端、無排程、無結構化日誌（`src/kstock` 有 45 處 `print`／`logging`，混用）；repo 的 `log/` 被 RD-Agent 執行期產物佔用。

## 決定

1. **資料來源**：每日主路徑改走官方全市場端點（TWSE MI_INDEX＋TPEx），舊資料商只做歷史回補（改成整段區間一次請求），Shioaji 留到 M3 做分K與跨來源校驗。同鍵優先序 `twse = tpex > 舊資料商 > shioaji`，取代現行 `keep="last"`。理由：舊資料商免費額度撐不起全市場 × 3 表的每日更新；後寫蓋前寫會讓回補蓋掉官方值。
2. **儲存**：Parquet 仍是唯一正本；給前端的服務分塊是衍生物；使用者狀態（`app.sqlite3`）與維運狀態（`ops.sqlite3`）各自單一寫入者。不引入 PostgreSQL。
3. **復權**：正本只存原始價，因子分開送；圖表預設原始價、可切前復權；回測一律復權。線條以原始價座標儲存。理由：前復權序列每逢除息整段改變，存復權值會讓快取失效、線條漂移。
4. **傳輸**：自訂欄式二進位格式 KBR1（價格以 int32 存「分」），每檔切 `tail`／`hist` 兩塊，檔名含內容雜湊、永久快取。不採用 Arrow IPC，因為 JS 端函式庫體積和「最快載入」衝突。
5. **前端**：Vite＋TypeScript＋Preact＋KLineChart（Apache-2.0，內建繪圖工具），以 `ChartPort` 包一層。不採用 Lightweight Charts（無繪圖工具），也不用需要申請授權的商用圖表庫。
6. **指標**：前端 TS 與後端新模組 `kstock.indicators` 各實作一份，以 `contracts/indicators.json` 加黃金樣本鎖定一致（≤1e-9）；不改既有 `features/technical.py`，因為 qlab 依賴它現在的行為。
7. **回測**：v1 只開放 JSON 參數的單標的模板回測，加上 qlab 結果檢視；評估規則完全沿用 AGENTS（淨績效為主、TAIEX 含息報酬指數為基準、t+1 生效）。
8. **API**：另起 `kstock.server`（`/api/v2`），作業用 v1 不動；OpenAPI 產生物提交到 `contracts/`。
9. **常駐採集服務**（使用者追加）：`kstock-collector` 常駐 daemon，內建依交易日曆的排程、重試窗與截止時間、啟動補跑、單一寫入者鎖、systemd `Restart=always`＋看門狗。不用 systemd timer 一個個觸發（每次冷啟動，難統一補跑與狀態），也不用 Airflow/Prefect/Celery（單機用太重）。
10. **監控**：燈號規則單一定義（`kstock.obs.health`），同時用於狀態頁、`/metrics` 與告警；告警去重並發送恢復通知；webhook 選配。
11. **日誌**（使用者追加）：標準庫 logging 加 JSON formatter，依分類（scheduler／ingest／quality／serving／api／backtest／shioaji／audit／alert）、依日切檔放在 `data/logs/`，各分類有保留期；以 `run_id`／`request_id` 串連；每個例外都要歸入 `error_type` 並對應處置；失敗時保存原始回應；寫入正本時記稽核紀錄；金鑰遮罩；新模組禁止 `print`；查詢工具 `kstock.ops` 以 DuckDB 直接查 JSONL。不用 structlog、ELK、Loki。
12. **協作**：契約（`contracts/`）先行；每個 WP 只改自己擁有的路徑；改契約須同步改設計文件 §6 與兩端測試，同一個 commit 完成。

## 後果

- `ParquetStore.write_normalized` 的合併語意會改變（WP-A1），既有測試需補上「低優先序不得覆蓋高優先序」的案例。
- repo 新增頂層 `contracts/`、`web/`、`deploy/`，以及前端工具鏈（pnpm、Node）；目前的 lint（ruff、ast-grep、行數／檔數上限）只涵蓋部分前端檔，前端的 lint 設定由 WP-F1 提案。
- 常駐服務需要主機開 NTP、開機自啟；長時間運行的記憶體增長靠「重工作在子程序跑」＋ systemd `MemoryMax` 控制。
- TPEx 端點、除權息官方資料完整度、Shioaji 新聞與分K起點仍是未驗證的假設（設計文件 §12），由 WP-A0、A3、I 驗證；結果可能修改本 ADR 第 1 條。
- 新增 ast-grep 規則（禁止 `print`）屬於 lint 規則變更，由 WP-J 實作時補上強制方式欄。
