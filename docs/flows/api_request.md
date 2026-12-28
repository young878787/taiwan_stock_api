# 流程：API 請求

流程檔，箭頭＝執行順序。入口是 `python -m kstock.server`，組裝在 `src/kstock/server/app.py` 的 `create_app`。

## E. 一個 API 請求

階段：守門在事件迴圈，只有查登入狀態會到 threadpool 讀資料庫；路由在 threadpool，可以讀資料庫與檔案；回測只寫進佇列，由獨立的回測服務計算。
決策見 [0014](../decisions/0014-single-release-postgres.md)。

![API 請求流程](images/api_request-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Web[["前端 web/src/data/api.ts"]]
  Guard{"Host、同源、<br/>Content-Type 正確？<br/>server/auth/guard.py"}
  Denied["❌ 403／415"]
  Public{"登入端點或<br/>前端靜態檔？"}
  Open["✅ 登入、index.html、assets<br/>server/auth/、server/static/"]
  Signed{"Cookie 有效，且和<br/>這一頁是同一人？"}
  Unsigned["❌ 401 回登入畫面"]
  Router{"哪一組路由？<br/>server/routers/"}
  Market["行情、籌碼、跨標的查詢、市值<br/>market.py、query.py、universe.py<br/>→ server/data.py（依資料版本快取）"]
  Chunk["K 線分塊<br/>server/static/chunks.py"]
  Live["live.py<br/>→ live/service.py（見 F）"]
  User["user/、auth/<br/>→ userstate/（綁定使用者）"]
  Backtest["backtest.py：檢查設定、寫入佇列<br/>→ userstate/backtests/runs.py"]
  Worker["回測服務（獨立行程）<br/>backtest/worker/"]
  System["system.py（明細限管理者）<br/>→ server/sources.py"]
  Hub["EventHub 推送 SSE<br/>user/events.py（線條只送本人）"]
  Pg[("PostgreSQL<br/>market、app、ops")]
  Serve[("data/serve/")]
  Normalized[("data/normalized/<br/>Parquet 快取")]

  Web --> Guard
  Guard -- "否" --> Denied
  Guard -- "是" --> Public
  Public -- "是" --> Open
  Public -- "否" --> Signed
  Signed -- "否" --> Unsigned
  Signed -- "是" --> Router
  Router -- "行情、籌碼、查詢、meta" --> Market
  Router -- "分塊" --> Chunk
  Router -- "盤中、分K" --> Live
  Router -- "自選、版面、線條、偏好" --> User
  Router -- "回測" --> Backtest
  Router -- "燈號、日誌" --> System
  Market --> Pg
  Market -- "meta、報價" --> Serve
  Chunk --> Serve
  Live --> Normalized
  Live -.-> Hub
  User --> Pg
  User -.-> Hub
  Backtest --> Pg
  Pg -. "認領一件" .-> Worker
  Worker -. "進度與結果" .-> Pg
  Worker --> Normalized
  System --> Pg
```

</details>

- API 對行情（`market` schema、`data/normalized/`）與 `data/serve/` 只讀；會寫的只有 `app` schema、`raw/mis/`、日誌，以及盤中請求達每日上限時寫進 `ops` schema 的告警。
- 回測與參數最佳化（`POST /optimizations`）走同一條路：同一張佇列表、同一個服務，全服務一次一件。
- 圖中省略：本體超過 1 MiB 回 413、一般使用者讀管理者端點回 403、別人的資料回 404、資料庫連不上回 503；`research.py` 讀 `data/qlab/` 的報告，`indicators.py` 讀 `contracts/`。
- 同時到達的燈號查詢各自驗證登入，共用一份正在建立的健康快照；完成或失敗即釋放，下一個請求重新計算。
- 路由預設要登入：新路由放在 `/api`、`/serve`、`/metrics` 底下就受保護，不靠各自宣告。

前端功能與後端程式的對應見 [G](frontend_modules.md)。
