# 流程：盤中即時行情

流程檔，箭頭＝執行順序。只有 `KSTOCK_LIVE_SOURCE=mis` 時啟動，限家中成員登入後使用，不公開、不轉送外人；分K 只供看盤，不得用於回測。

## F. 盤中行情到圖表

階段：上半是 API 程序內的背景執行緒（`LiveService`），會連網與寫留檔；下半在收盤後由 collector 執行。
決策見 [0012](../decisions/0012-intraday-in-api-process.md)、[0014](../decisions/0014-single-release-postgres.md)。

![盤中行情流程](images/intraday_live-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Start{"來源是 mis<br/>且拿到 live.lock？"}
  Off["⏭️ 這個程序不查詢"]
  Session{"交易日 08:59–13:35<br/>且未達每日上限？"}
  Idle["⏭️ 30 秒後再看"]
  Plan["排名單：所有人正在看 → 各人自選輪流 → 市值前段<br/>live/universe.py"]
  Fetch[["證交所 MIS<br/>adapters/intraday/mis.py"]]
  Ok{"查詢成功？"}
  Slow["⚠️ 放慢或暫停<br/>live/throttle.py"]
  Book["記憶體組 15 分K<br/>live/bars.py"]
  Raw[("data/raw/mis/<br/>live/journal.py")]
  Sse["SSE 推送 quote<br/>server/routers/user/events.py"]
  Feed["前端接收<br/>web/src/data/events.ts<br/>web/src/ui/live/feed.ts"]
  Chart["✅ 更新最後一根 K 棒<br/>web/src/ui/workspace/controller.ts"]
  Settle{"收盤後：與官方日K 相符？<br/>live/settle.py"}
  Reject["❌ 該檔該日不入庫<br/>列在 data/quality/"]
  Bars[("bars_15m<br/>PostgreSQL ＋ 快取檔")]

  Start -- "否" --> Off
  Start -- "是" --> Session
  Session -- "否" --> Idle
  Idle -.-> Session
  Session -- "是" --> Plan
  Plan --> Fetch
  Fetch --> Ok
  Ok -- "否" --> Slow
  Slow -.-> Session
  Ok -- "是" --> Book
  Book --> Raw
  Book --> Sse
  Sse -.-> Feed
  Feed --> Chart
  Raw -. "prices 成功後" .-> Settle
  Settle -- "否" --> Reject
  Settle -- "是" --> Bars
```

</details>

- 對來源只有一條輪詢，結果推給所有已登入的分頁；人數變多不會多打請求。超過 100 檔時，每個人的自選都輪流分到名額，排不進去的顯示盤後資料。
- 前端每 30 秒以 `POST /api/v2/live/focus` 回報正在看哪一檔，後端據此優先查詢。
- 切到 15 分、1 時、4 時才呼叫 `GET /api/v2/bars/{symbol}/intraday`：正本 `bars_15m` 加上記憶體中的今天；1 時與 4 時由前端合成。
- 查詢間隔預設 15 秒（`KSTOCK_LIVE_INTERVAL_S`），每日上限 4,000 次（`KSTOCK_LIVE_DAILY_REQUESTS`）。
