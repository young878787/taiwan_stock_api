# 前端模組與前後端對應

結構檔。**箭頭＝建立或呼叫**。程式都在 `web/src/`。

## G. 前端模組

階段：全部在瀏覽器執行；只有 `data/` 會連網與存取 IndexedDB。
決策見 [0010](../decisions/0010-terminal-ui-upgrade.md)、[0011](../decisions/0011-terminal-ux-phase2.md)。

![前端模組](images/frontend_modules-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Main["main.tsx 入口"]
  Services["ui/services.ts<br/>全部狀態與服務"]
  App["ui/app.tsx<br/>版面骨架、快捷鍵"]
  Panels["畫面元件<br/>ui/topbar、watchlist、rail、<br/>legend、drawing、indicators"]
  BacktestPage["backtest/<br/>回測頁、研究報告"]
  SystemPage["ui/system/<br/>燈號、工作、日誌"]
  Controller["ui/workspace/controller.ts<br/>圖表與資料的協調"]
  Chart["chart/<br/>圖表、線條、重播<br/>（KLineChart，延後載入）"]
  Indicators["indicators/<br/>指標在瀏覽器計算"]
  Loader["data/loader.ts、kbr1.ts<br/>載入與解碼分塊"]
  Outbox["data/outbox.ts<br/>線條待送佇列"]
  Events["data/events.ts<br/>SSE 接收"]
  ApiClient["data/api.ts、http.ts<br/>型別化 API 用戶端"]
  Idb[("IndexedDB<br/>kstock-data、kstock-outbox")]
  Types["data/types/<br/>由 contracts/ 產生"]
  Backend[["後端 /api/v2、/serve"]]

  Main --> Services
  Main --> App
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

前端路徑省略 `web/src/`，後端省略 `src/kstock/`，資料省略 `data/`，API 省略 `/api/v2`。

| 功能 | 前端程式 | API | 後端程式 | 資料 |
|---|---|---|---|---|
| 搜尋標的 | `data/loader.ts`、`ui/topbar/` | `GET /symbols` | `server/routers/market.py` | `serve/symbols.json` |
| 日、週、月 K | `data/loader.ts`、`data/kbr1.ts`、`chart/` | `GET /symbols/{symbol}/meta`、`/serve/bars/daily/*.kbr` | `server/routers/market.py`；分塊由 Caddy 或 `server/routers/serve.py` 送 | `serve/meta/`、`serve/bars/daily/` |
| 15 分、1 時、4 時 K | `ui/live/intraday.ts` | `GET /bars/{symbol}/intraday` | `server/routers/live.py` | `normalized/bars_15m`＋記憶體 |
| 盤中報價 | `ui/live/feed.ts`、`data/events.ts` | `GET /live/quotes`、`POST /live/focus`、`GET /user/events` | `live/service.py` | 記憶體、`raw/mis/` |
| 指標 | `indicators/`、`chart/kline/indicator_layer.ts` | 不呼叫 | 後端另有 `indicators/`，供 API 使用者 | — |
| 法人、融資券疊圖 | `ui/extras/feed.ts` | `GET /chips/{symbol}` | `server/routers/market.py` | `normalized/institutional`、`margin` |
| 自選清單的價格 | `ui/watchlist/quotes.ts` | `GET /quotes` | `serving/quotes.py` | `serve/` |
| 市值 | `ui/watchlist/use_detail.ts` | `GET /universe/market-cap` | `universe/market_cap.py` | `normalized/issued_shares`、`daily` |
| 自選清單、版面 | `ui/state/collection.ts` | `/user/watchlists`、`/user/layouts` | `server/routers/user/documents.py` | `app.sqlite3` |
| 畫線 | `chart/model/drawing/store.ts`、`data/outbox.ts` | `/user/drawings/{symbol}`、`…/ops` | `server/routers/user/drawings.py`、`userstate/drawing_ops.py` | `app.sqlite3` |
| 回測 | `backtest/job.ts`、`backtest/BacktestPage.tsx` | `GET /strategies`、`/backtests` | `backtest/jobs.py`、`backtest/run.py` | `normalized/`；結果存 `app.sqlite3` |
| 研究報告 | `backtest/report/` | `GET /research/reports` | `server/routers/research.py` | `qlab/*.md`、CSV |
| 燈號與系統頁 | `ui/state/status.ts`、`ui/system/` | `GET /system/status`、`jobs`、`alerts`、`logs` | `server/routers/system.py`、`obs/health.py` | `run/ops.sqlite3`、`logs/` |

前後端的共同依據是 `contracts/`：`web/scripts/gen-types.mjs` 由它產生 `data/types/`，後端以測試驗證回應符合同一份 Schema。
