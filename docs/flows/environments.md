# 執行環境：正式版與改前端用的開發伺服器

結構檔。**箭頭＝請求或資料的流向**（箭頭指向被呼叫、被寫入的一方；標「讀」的是讀取）。

正式版只有一個。改前端時另外開 Vite 開發伺服器，它**連到同一個正式 API**，不是另一個版本。

## A. 正式版

階段：三個使用者層 systemd 服務（API、collector、回測）加系統的 PostgreSQL。
決策見 [0014](../decisions/0014-single-release-postgres.md)；安裝步驟見[維運手冊](../guides/operations.md)。

![正式版架構](images/environments-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Browser[["瀏覽器<br/>http://localhost:8010"]]
  Guard{"API：Host 正確、<br/>已登入？<br/>server/auth/guard.py"}
  Denied["❌ 401／403"]
  Route{"API：路徑？<br/>server/app.py"}
  Dist[("web/dist<br/>前端成品（install.sh 建置）")]
  Api["API v2　127.0.0.1:8010<br/>kstock-api.service<br/>python -m kstock.server"]
  Collector["collector 排程採集<br/>kstock-collector.service<br/>python -m kstock.daemon"]
  Backtest["回測計算，一次一件<br/>kstock-backtest.service<br/>python -m kstock.backtest.worker"]
  Official[["證交所、櫃買<br/>FinMind（只校驗）"]]
  Mis[["證交所 MIS<br/>盤中行情（預設關閉）"]]
  App[("PostgreSQL app<br/>帳號、自選、版面、線條、回測")]
  Ops[("PostgreSQL ops<br/>工作、心跳、告警")]
  Market[("PostgreSQL market<br/>行情正本")]
  Normalized[("data/normalized/<br/>Parquet 快取")]
  Serve[("data/serve/<br/>K 線分塊、meta、目錄")]
  RawMis[("data/raw/mis/<br/>盤中留檔")]
  Backup[("KSTOCK_BACKUP_DIR<br/>每日 pg_dump")]

  Browser --> Guard
  Guard -- "前端與登入端點不必登入" --> Route
  Guard -- "是" --> Route
  Guard -- "否" --> Denied
  Route -- "其餘路徑" --> Dist
  Route -- "/serve/bars/daily/" --> Serve
  Route -- "/api/v2、/metrics" --> Api
  Api -- "讀寫" --> App
  Api -- "讀" --> Ops
  Api -- "讀" --> Market
  Api -- "讀" --> Normalized
  Api -- "寫" --> RawMis
  Api -. "盤中輪詢" .-> Mis
  Backtest -- "認領佇列、寫回結果" --> App
  Backtest -- "讀" --> Normalized
  Collector -. "依排程抓取" .-> Official
  Collector -- "寫" --> Ops
  Collector -- "寫（持有鎖）" --> Market
  Collector -- "同一次寫入更新" --> Normalized
  Collector -- "重建" --> Serve
  Collector -. "每日 03:30" .-> Backup
```

</details>

## B. 改前端用的開發伺服器

階段：手動啟動的前景行程；後端、資料與登入都是正式版的。

![開發伺服器](images/environments-2.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Browser[["瀏覽器<br/>http://localhost:5173"]]
  Vite{"Vite 開發伺服器：路徑？<br/>pnpm -C web dev<br/>web/vite.config.ts"}
  Src[("web/src<br/>即時編譯，存檔即更新")]
  Guard{"正式 API：已登入？<br/>127.0.0.1:8010"}
  Denied["❌ 401 回登入畫面"]
  Api["正式 API v2<br/>server/app.py"]
  Data[("正式資料<br/>PostgreSQL、data/")]

  Browser --> Vite
  Vite -- "其餘路徑" --> Src
  Vite -- "/api、/serve 轉發" --> Guard
  Guard -- "否" --> Denied
  Guard -- "是" --> Api
  Api -- "讀寫" --> Data
```

</details>

## C. 對照與注意事項

階段：無執行流程，只有對照表。

| 項目 | 正式版 | 開發伺服器 |
|---|---|---|
| 網址 | `http://localhost:8010` | `http://localhost:5173` |
| 前端來源 | `web/dist`（建置、壓縮過） | `web/src`（即時編譯） |
| 登入 | 每人一個帳號 | 同一個瀏覽器共用登入（Cookie 不分埠號）：在這裡換人登入，8010 的分頁也會跟著換 |
| 瀏覽器本機資料（行情快取、偏好副本、待送線條） | 各自一份 | 各自一份，與 8010 不互通 |
| 更新程式後 | `deploy/install.sh` | 前端自動更新；後端仍要重啟正式服務 |

現況的查法：

```bash
systemctl --user cat kstock-api kstock-collector kstock-backtest  # unit 內容與啟動參數
ss -ltnp | grep -E ':(5173|8010|5432)\b'              # 哪些埠有服務
```

- **開發伺服器改到的是正式資料**：在 5173 畫線、改自選股，都寫進登入者的正式帳號。要試驗就另建一個帳號，並用無痕視窗登入，才不會把正式版的分頁一起換掉。
- **5173 不得開放到區網**：上面的開發工具能在這台電腦執行任何指令。
- **服務直接跑工作目錄的程式**：切換分支不影響執行中的行程，但下次重啟（包含當掉自動重啟）就會載入當時的程式。改程式用獨立的 worktree。
- 另有 E2E 環境（`pnpm -C web test:e2e`）：`vite preview` 4317 ＋ 真實 API 4318 ＋ 拋棄式 PostgreSQL，見 `web/tests/e2e/playwright.config.ts` 與 `backend.py`；資料每次清空，碰不到正式的。
