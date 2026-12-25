# 流程：一件回測

流程檔，箭頭＝執行順序。策略回測與參數最佳化走同一條路，差別只在計算那一步。

## I. 送出到看到結果

階段：送出在 API 的 threadpool，只寫資料庫；計算在另一個行程（`kstock-backtest.service`）的工作執行緒，會讀 Parquet 檔。
決策見 [0016](../decisions/0016-backtest-v2.md)、[0009](../decisions/0009-market-cap-universe.md)。

![回測流程](images/backtest_run-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Submit["送出設定<br/>server/routers/backtest.py"]
  Valid{"設定合法、<br/>成交時點不早於資料可得？<br/>backtest/blocks/check.py"}
  Bad["❌ 422：指出哪一欄"]
  Same{"同設定、同資料版本<br/>已有結果或已在排隊？"}
  Reuse["✅ 200：直接回那一件"]
  Quota{"本人未完成的<br/>少於 5 件？"}
  Full["❌ 429"]
  Queue[("app.backtest_runs<br/>佇列兼紀錄")]
  Claim["一次認領一件<br/>backtest/worker/service.py"]
  Panel["資料面板：版本沒變就沿用<br/>backtest/panel/"]
  Kind{"最佳化？"}
  Signals["積木算訊號<br/>backtest/blocks/"]
  Sim["逐日撮合與記帳<br/>backtest/sim/"]
  Search["保留期以外搜尋參數，<br/>再驗證樣本外<br/>backtest/optimize/"]
  Report["整理結果、限制與異常<br/>backtest/worker/report.py"]
  Halt{"取消、逾時<br/>或服務停止？"}
  Stopped["⚠️ 標為已取消或失敗；<br/>最佳化保留已完成的組合"]
  Page["✅ 前端輪詢取得結果<br/>web/src/backtest/use_job.ts"]

  Submit --> Valid
  Valid -- "否" --> Bad
  Valid -- "是" --> Same
  Same -- "是" --> Reuse
  Same -- "否" --> Quota
  Quota -- "否" --> Full
  Quota -- "是" --> Queue
  Queue -.-> Claim
  Claim --> Panel
  Panel --> Kind
  Kind -- "否" --> Signals
  Signals --> Sim
  Sim --> Report
  Kind -- "是" --> Search
  Search --> Report
  Claim -. "每秒回報進度" .-> Halt
  Halt -- "是" --> Stopped
  Report --> Queue
  Queue -.-> Page
```

</details>

- 全服務一次只算一件，其他人的排隊；全市場面板只有一份，不隨人數增加。
- 逾時：策略回測 3 分鐘、最佳化 60 分鐘（`worker/service.py` 的 `TIMEOUT_S`）。要求停下 60 秒後還停不下來，程序會結束並由 systemd 重啟。
- 計算途中行情更新，就用新版本重做，最多 3 次；結果的 `data_version` 一定對得上實際用的資料。
- 程序被強制結束（例如超過記憶體上限）時，由 unit 的 `ExecStopPost` 立刻把那件標為失敗並寫明原因；處理方法見[維運手冊 §8.11](../guides/operations.md)。
