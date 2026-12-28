# 前端模組與前後端對應

結構檔。**箭頭＝建立或呼叫**。程式都在 `web/src/`。

## G. 前端模組

階段：全部在瀏覽器執行；只有 `data/` 會連網與存取 IndexedDB。
決策見 [0010](../decisions/0010-terminal-ui-upgrade.md)、[0011](../decisions/0011-terminal-ux-phase2.md)、[0014](../decisions/0014-single-release-postgres.md)。

![前端模組](images/frontend_modules-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Main["main.tsx 入口"]
  Gate["ui/account/<br/>登入畫面、帳號選單"]
  Account["data/account/<br/>每人一份的本機資料、偏好同步"]
  Services["ui/services.ts<br/>全部狀態與服務"]
  App["ui/app.tsx<br/>版面骨架、快捷鍵"]
  Panels["畫面元件<br/>ui/topbar、watchlist、rail、<br/>legend、drawing、indicators"]
  BacktestPage["backtest/、research/<br/>回測頁、量化研究頁<br/>（開啟時才下載）"]
  SystemPage["ui/system/<br/>燈號、工作、日誌"]
  Controller["ui/workspace/controller.ts<br/>圖表與資料的協調"]
  Chart["chart/<br/>圖表、線條、重播<br/>（KLineChart，延後載入）"]
  Indicators["indicators/<br/>指標在瀏覽器計算"]
  Loader["data/loader.ts、kbr1.ts<br/>載入與解碼分塊"]
  Outbox["data/outbox.ts<br/>線條待送佇列"]
  Events["data/events.ts<br/>SSE 接收"]
  ApiClient["data/api.ts、http.ts<br/>型別化 API 用戶端"]
  Idb[("IndexedDB<br/>行情快取共用、待送線條每人一份")]
  Types["data/types/<br/>由 contracts/ 產生"]
  Backend[["後端 /api/v2、/serve"]]

  Main --> Gate
  Gate --> Account
  Gate -- "登入後" --> Services
  Gate -- "登入後" --> App
  Services --> Account
  Account --> ApiClient
  App --> Panels
  App --> BacktestPage
  App --> SystemPage
  Panels --> Services
  Services --> Controller
  Services --> Events
  Controller --> Chart
  Controller --> Loader
  Chart --> Indicators
  Chart --> Outbox
  Loader --> Idb
  Outbox --> Idb
  Loader --> ApiClient
  Chart -- "線條同步" --> ApiClient
  BacktestPage --> ApiClient
  SystemPage --> ApiClient
  ApiClient --> Types
  ApiClient --> Backend
  Events --> Backend
```

</details>

### 功能對應表

前端路徑省略 `web/src/`，後端省略 `src/kstock/`，資料省略 `data/`（`app.`、`ops.`、`market` 是 PostgreSQL 的 schema），API 省略 `/api/v2`。

| 功能 | 前端程式 | API | 後端程式 | 資料 |
|---|---|---|---|---|
| 搜尋標的 | `data/loader.ts`、`ui/topbar/` | `GET /symbols` | `server/routers/market.py` | `serve/symbols.json` |
| 日、週、月 K | `data/loader.ts`、`data/kbr1.ts`、`chart/` | `GET /symbols/{symbol}/meta`、`/serve/bars/daily/*.kbr` | `server/routers/market.py`；分塊由 `server/static/chunks.py` 送 | `serve/meta/`、`serve/bars/daily/` |
| 登入、帳號選單、改密碼 | `ui/account/`、`data/account/remembered.ts` | `/auth/login`、`logout`、`password`、`me` | `server/auth/`、`userstate/accounts.py` | `app.users`、`app.sessions` |
| 個人偏好（指標樣版與收藏、最近看過、清單顯示、線條預設、主題） | `data/account/preferences.ts` | `/user/preferences/{key}` | `server/routers/user/documents.py` | `app.preferences` |
| 跨標的查詢與 CSV 下載 | 沒有畫面，只有 API | `GET /query/bars`、`/query/chips` | `server/routers/query.py`、`storage/market_read.py` | `market` schema |
| 15 分、1 時、4 時 K | `ui/live/intraday.ts` | `GET /bars/{symbol}/intraday` | `server/routers/live.py` | `normalized/bars_15m`（快取）＋記憶體 |
| 盤中報價（看盤頁可見才訂閱） | `ui/live/feed.ts`、`data/events.ts` | `GET /live/quotes`、`POST /live/focus`、`GET /user/events` | `live/service.py`、`live/demand.py` | 記憶體、`raw/mis/` |
| 指標 | `indicators/`、`chart/kline/indicator_layer.ts` | 不呼叫 | 後端另有 `indicators/`，供 API 使用者 | — |
| 法人、融資券疊圖 | `ui/extras/feed.ts` | `GET /chips/{symbol}` | `server/routers/market.py` | `market.institutional`、`margin` |
| 自選清單的價格 | `ui/watchlist/quotes.ts` | `GET /quotes` | `serving/quotes.py` | `serve/` |
| 市值 | `ui/watchlist/use_detail.ts` | `GET /universe/market-cap` | `universe/market_cap.py` | `normalized/issued_shares`、`daily`（快取） |
| 自選清單、版面 | `ui/state/collection.ts` | `/user/watchlists`、`/user/layouts` | `server/routers/user/documents.py` | `app.watchlists`、`app.layouts` |
| 畫線 | `chart/model/drawing/store.ts`、`data/outbox.ts` | `/user/drawings/{symbol}`、`…/ops` | `server/routers/user/drawings.py`、`userstate/drawing_ops.py` | `app.drawing_items` |
| 策略回測、歷史紀錄 | `backtest/`：`form/`（依積木目錄產生表單）、`result/`（結果與 K 線進出場）、`history/`、`use_job.ts`（送出與輪詢） | `GET /strategies`、`/backtests`（含 `…/trades`、`…/cancel`） | `server/routers/backtest.py`、`backtest/worker/` | `normalized/`；結果存 `app.backtest_runs` |
| 參數最佳化 | `backtest/optimize/`（搜尋範圍表單、樣本內外對照、參數熱圖、排行）；策略設定與進度沿用策略回測 | `POST /optimizations`，其餘同上 | `server/routers/backtest.py`、`backtest/optimize/`、`backtest/worker/optimization.py` | 同上 |
| 量化研究（qlab 報告，唯讀） | `research/` | `GET /research/reports` | `server/routers/research.py` | `qlab/*.md`、CSV |
| 燈號與系統頁 | `ui/state/status.ts`、`ui/system/` | `GET /system/status`、`jobs`、`alerts`、`logs` | `server/routers/system.py`、`obs/health.py` | `ops` schema、`logs/` |

**何時重讀**

- 定時讀取一律用 `data/reading/polling.ts`：分頁隱藏時暫停，回前景立即補讀，讀完才開始算下一次。寫入不受影響。
- 回前景、伺服器恢復、資料換版由 `ui/workspace/refresh.ts` 合成一次判斷，每種資料最多重讀一次；不在看盤頁時先記著，切回來才讀。
- 主圖、比較圖與回測的 K 線以 `data/reading/share.ts` 共用進行中的 meta 與分塊讀取；完成或失敗即釋放，換版後不加入先前送出的請求。

前後端的共同依據是 `contracts/`：`web/scripts/gen-types.mjs` 由它產生 `data/types/`，後端以測試驗證回應符合同一份 Schema。
