# 流程：盤中即時行情

流程檔，箭頭＝執行順序。只有 `KSTOCK_LIVE_SOURCE=mis` 時啟動，限家中成員登入後使用，不公開、不轉送外人；分K 只供看盤，不得用於回測。

## F. 盤中行情到圖表

階段：上半是 API 程序內的背景執行緒（`LiveService`），會連網與寫留檔；下半在收盤後由 collector 執行。
決策見 [0012](../decisions/0012-intraday-in-api-process.md)、[0014](../decisions/0014-single-release-postgres.md)、[0020](../decisions/0020-mis-on-demand.md)、[0021](../decisions/0021-view-backfill.md)。

![盤中行情流程](images/intraday_live-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Start{"來源是 mis<br/>且拿到 live.lock？"}
  Off["⏭️ 這個程序不查詢"]
  Session{"交易日 08:59–13:35，或到 16:00<br/>官方日K 還沒入庫；未達每日上限？"}
  Idle["⏭️ 30 秒後再看"]
  Watched{"有人正在看？<br/>live/demand.py"}
  Quiet["⏭️ 不查詢<br/>有人開始看就提早醒來"]
  Plan["排這一批：正在看的先排<br/>剩餘名額給使用中的自選<br/>live/demand.py"]
  Fetch[["證交所 MIS<br/>adapters/intraday/mis.py"]]
  Ok{"查詢成功？"}
  Slow["⚠️ 放慢或暫停<br/>live/throttle.py"]
  After{"收盤後補查？<br/>13:35 起，每檔成功一次"}
  Quote["只更新報價，不組分K<br/>live/bars.py"]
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
  Session -- "是" --> Watched
  Watched -- "否" --> Quiet
  Quiet -.-> Session
  Watched -- "是" --> Plan
  Plan --> Fetch
  Fetch --> Ok
  Ok -- "否" --> Slow
  Slow -.-> Session
  Ok -- "是" --> After
  After -- "否" --> Book
  After -- "是" --> Quote
  Quote --> Raw
  Quote --> Sse
  Book --> Raw
  Book --> Sse
  Sse -.-> Feed
  Feed --> Chart
  Raw -. "prices 成功後" .-> Settle
  Settle -- "否" --> Reject
  Settle -- "是" --> Bars
```

</details>

- **有人看才查**：看盤頁可見時，每 30 秒以 `POST /api/v2/live/focus` 回報正在看的標的與使用中的自選清單；切股、切清單立刻回報。90 秒沒有回報就失效，全部失效時不送請求，也不讀自選。
- **沒動作就停**：30 分鐘沒有滑鼠、鍵盤、捲動或觸控（`web/src/ui/live/feed.ts` 的 `IDLE_MS`），這個分頁停止回報，狀態列顯示「已暫停更新，動一下就恢復」；有動作或回到前景立刻恢復。別的分頁還在看時照常更新。
- **收盤後才打開**：13:35～16:00、那個市場的官方日K 還沒入庫時，每檔補查成功一次就不再查。日K 與自選清單顯示當日暫值，狀態維持「行情已收盤」。這類查詢只更新報價；留檔加註 `closed`，重播與收盤入庫都不轉成分K，寫完就關檔。
- 只查正在看的標的與使用中清單的成員，同一檔只查一次；不再用市值前段補滿，也不掃描其他清單。
- 對來源只有一條輪詢，結果推給所有已登入的分頁；人數變多不會多打請求。排不下時正在看的先排，其餘按帳號輪流，一輪一輪換。
- 切股會提早排進下一批，但不能突破間隔、退避、暫停與每日上限。
- `covered` 是每一檔各自確認到的時刻；還沒查到的標的，狀態列顯示「行情更新中」，不拿別檔的時間代替。
- 沒人看的時段沒有分K，之後也不補造；官方日K 照常由盤後工作更新。
- 切到 15 分、1 時、4 時才呼叫 `GET /api/v2/bars/{symbol}/intraday`：正本 `bars_15m` 加上記憶體中的今天；1 時與 4 時由前端合成。
- 留檔每行記這一批的檔數與失敗分類，不記帳號與清單；每日報告 `data/quality/` 由它算出每批檔數與新焦點的等待秒數。
- 查詢間隔預設 15 秒（`KSTOCK_LIVE_INTERVAL_S`），每日上限 4,000 次（`KSTOCK_LIVE_DAILY_REQUESTS`）。
