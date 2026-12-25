# 流程：API 請求

流程檔，箭頭＝執行順序。入口是 `python -m kstock.server`，組裝在 `src/kstock/server/app.py` 的 `create_app`。

## E. 一個 API 請求

階段：守門在事件迴圈、不碰檔案；路由在 threadpool，可以讀檔；回測另開子程序。

![API 請求流程](images/api_request-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Web[["前端 web/src/data/api.ts"]]
  Guard{"token／Host、同源、<br/>Content-Type 正確？<br/>server/middleware.py"}
  Denied["❌ 401／403／415"]
  Body{"本體 ≤ 1 MiB？"}
  TooLarge["❌ 413"]
  Router{"哪一組路由？<br/>server/routers/"}
  Market["market.py、universe.py<br/>indicators.py"]
  Live["live.py<br/>→ live/service.py（見 F）"]
  User["user/<br/>→ userstate/store.py"]
  Backtest["backtest.py<br/>→ backtest/jobs.py（子程序）"]
  System["system.py<br/>→ server/sources.py"]
  Research["research.py"]
  Hub["EventHub 推送 SSE<br/>user/events.py"]
  Serve[("data/serve/")]
  Normalized[("data/normalized/")]
  AppDb[("data/app.sqlite3")]
  OpsDb[("data/run/ops.sqlite3<br/>data/logs/")]
  Qlab[("data/qlab/<br/>研究報告")]

  Web --> Guard
  Guard -- "否" --> Denied
  Guard -- "是" --> Body
  Body -- "否" --> TooLarge
  Body -- "是" --> Router
  Router -- "行情、籌碼、市值" --> Market
  Router -- "盤中、分K" --> Live
  Router -- "自選、版面、線條" --> User
  Router -- "回測" --> Backtest
  Router -- "燈號、日誌" --> System
  Router -- "研究報告" --> Research
  Market --> Serve
  Market --> Normalized
  Live --> Normalized
  Live -.-> Hub
  User --> AppDb
  User -.-> Hub
  Backtest --> AppDb
  Backtest --> Normalized
  System --> OpsDb
  System --> Normalized
  Research --> Qlab
```

</details>

API 對 `data/normalized/` 與 `data/serve/` 只讀；會寫的只有 `app.sqlite3`、`raw/mis/`、日誌，以及盤中請求達每日上限時寫進 `ops.sqlite3` 的告警。

前端功能與後端程式的對應見 [G](frontend_modules.md)。
