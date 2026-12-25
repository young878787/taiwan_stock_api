# 執行環境：正式版與開發版

結構檔。**箭頭＝請求或資料的流向**（箭頭指向被呼叫、被寫入的一方；標「讀」的是讀取）。

兩版用**同一份後端與前端程式**，差別只在「誰送前端與 K 線分塊、誰負責認證、行程怎麼啟動」。
後端唯一的程式差異是 `--dev`：`src/kstock/server/app.py` 的 `create_app` 多掛 `src/kstock/server/routers/serve.py`。

## A. 正式版（`deploy/` 範本）

階段：三個常駐行程（Caddy、API、collector），由 systemd 管理。
決策見 [0004](../decisions/0004-trading-terminal-architecture.md)；安裝步驟見[維運手冊](../guides/operations.md)。

![正式版架構](images/environments-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Browser[["瀏覽器<br/>http://localhost:8080"]]
  Auth{"Caddy：帳密正確？<br/>deploy/Caddyfile"}
  Denied["❌ 401"]
  Route{"Caddy：路徑？"}
  Dist[("web/dist<br/>前端成品（pnpm build）")]
  Chunk{"是 bars/daily/<br/>的分塊檔名？"}
  NotFound["❌ 404"]
  Guard{"API：token 正確？<br/>server/middleware.py"}
  Api["API v2　127.0.0.1:8010<br/>kstock-api.service<br/>python -m kstock.server"]
  Collector["collector 排程採集<br/>kstock-collector.service<br/>python -m kstock.daemon"]
  Official[["證交所、櫃買<br/>FinMind（只校驗）"]]
  Mis[["證交所 MIS<br/>盤中行情（預設關閉）"]]
  AppDb[("data/app.sqlite3<br/>自選、版面、線條、回測")]
  RawMis[("data/raw/mis/<br/>盤中留檔")]
  OpsDb[("data/run/ops.sqlite3<br/>工作、心跳、告警")]
  Normalized[("data/normalized/<br/>正本 Parquet")]
  Serve[("data/serve/<br/>K 線分塊、meta、目錄")]

  Browser --> Auth
  Auth -- "否" --> Denied
  Auth -- "是" --> Route
  Route -- "其餘路徑" --> Dist
  Route -- "/serve/*" --> Chunk
  Route -- "/metrics" --> NotFound
  Route -- "/api/*（注入 token）" --> Guard
  Chunk -- "否" --> NotFound
  Chunk -- "是" --> Serve
  Guard -- "否" --> Denied
  Guard -- "是" --> Api
  Api -- "讀寫" --> AppDb
  Api -- "寫" --> RawMis
  Api -- "讀" --> OpsDb
  Api -- "讀" --> Normalized
  Api -- "讀" --> Serve
  Api -. "盤中輪詢" .-> Mis
  Collector -. "依排程抓取" .-> Official
  Collector -- "寫" --> OpsDb
  Collector -- "寫（持有鎖）" --> Normalized
  Collector -- "重建" --> Serve
```

</details>

## B. 開發版

階段：手動啟動的前景行程；沒有 Caddy，也沒有帳密。

![開發版架構](images/environments-2.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Browser[["瀏覽器<br/>http://localhost:5173"]]
  Vite{"Vite 開發伺服器：路徑？<br/>pnpm -C web dev<br/>web/vite.config.ts"}
  Src[("web/src<br/>即時編譯，存檔即更新")]
  Guard{"API：Host 是本機名稱？<br/>server/middleware.py"}
  Denied["❌ 403"]
  Api["API v2　127.0.0.1:8010<br/>python -m kstock.server --dev"]
  ServeRoute["代替 Caddy 送分塊<br/>server/routers/serve.py"]
  Collector["collector（需要新資料時才開）<br/>python -m kstock.daemon"]
  Lock{"拿到<br/>collector.lock？"}
  Wait["⏭️ 等待，不寫入"]
  Official[["證交所、櫃買<br/>FinMind（只校驗）"]]
  AppDb[("data/app.sqlite3")]
  OpsDb[("data/run/ops.sqlite3")]
  Normalized[("data/normalized/")]
  Serve[("data/serve/")]

  Browser --> Vite
  Vite -- "其餘路徑" --> Src
  Vite -- "/api、/serve 轉發" --> Guard
  Guard -- "否" --> Denied
  Guard -- "是" --> Api
  Api -- "/serve/bars/daily/" --> ServeRoute
  ServeRoute -- "讀" --> Serve
  Api -- "讀寫" --> AppDb
  Api -- "讀" --> OpsDb
  Api -- "讀" --> Normalized
  Api -- "讀" --> Serve
  Collector --> Lock
  Lock -- "否" --> Wait
  Lock -- "是，依排程抓取" --> Official
  Lock -- "是，寫" --> Normalized
  Lock -- "是，重建" --> Serve
  Lock -- "是，寫" --> OpsDb
```

</details>

## C. 對照與這台機器的現況

階段：無執行流程，只有對照表。

| 項目 | 正式版 | 開發版 | 這台機器（2026-12-24 22:35） |
|---|---|---|---|
| 網址 | `http://localhost:8080`（Caddy） | `http://localhost:5173`（Vite） | 只有 5173；8080 沒有服務 |
| 前端來源 | `web/dist`（建置、壓縮過） | `web/src`（即時編譯） | `web/src`；`web/dist` 有建置，但沒有行程送它 |
| K 線分塊 `/serve/*` | Caddy 直接送檔 | API 的 `serve.py`（`--dev`） | `serve.py`（`--dev`） |
| 認證 | Caddy 帳密 → 注入 `KSTOCK_API_TOKEN` | 無；API 只收本機 Host | 無；`.env` 沒有 token |
| 後端啟動 | 系統層 systemd（`deploy/*.service`） | 終端機手動 | **使用者層** systemd（`~/.config/systemd/user/`），API 帶 `--dev` |
| 盤中行情 | `.env` 設 `KSTOCK_LIVE_SOURCE=mis` 才開 | 保持 `off` | 開啟（寫在 unit 裡） |
| 資料夾 | `KSTOCK_DATA_DIR`，預設 `<repo>/data` | 同左 | 兩者共用 `<repo>/data` |
| 程式更新後 | 重新 build、重啟服務 | 前端自動更新；API 要重啟 | 前端自動更新；`systemctl --user restart kstock-api` |

**結論：這台機器目前是混合版**——後端是正式的常駐服務與正式資料，前端是開發伺服器；`deploy/` 設計的 Caddy 那一段還沒有裝。

現況的查法：

```bash
systemctl --user cat kstock-api kstock-collector      # unit 內容與啟動參數
ss -ltnp | grep -E ':(5173|8010|8080)\b'              # 哪些埠有服務
command -v caddy                                      # 沒有輸出＝沒裝
```

要注意的地方：

- **設了 token，開發版就不能用**：兩版讀同一個 `.env`。填 `KSTOCK_API_TOKEN` 後，Vite 不會代為注入，所有 `/api`、`/serve` 都回 401。
  開發時以 `KSTOCK_API_TOKEN= uv run python -m kstock.server --dev` 清空（環境變數優先於 `.env`）。
- **開發版改到的是同一份資料**：在 5173 畫線、改自選股，都寫進正式的 `data/app.sqlite3`。要隔離就另設 `KSTOCK_DATA_DIR`。
- **兩版的 API 都用 8010**，`web/vite.config.ts` 也寫死這個埠，同一台不能同時開兩個。
- **服務直接跑工作目錄的程式**：切換分支不影響執行中的行程，但下次重啟（包含當掉自動重啟）就會載入當時分支的程式。

另有兩個不屬於上面兩版的環境：

| 環境 | 組成 | 資料 |
|---|---|---|
| E2E（`pnpm -C web test:e2e`） | `vite preview` 4317 ＋ 真實 API 4318，見 `web/tests/e2e/playwright.config.ts` | 每次清空的 `web/node_modules/.e2e-data` |
| REST 作業 v1（`src/kstock/api/`） | 獨立的 FastAPI ＋ SQLite，路徑 `/api/v1/` | `data/kstock.sqlite3`；看盤終端不使用 |
