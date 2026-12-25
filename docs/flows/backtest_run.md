# 流程：一件回測

流程檔，箭頭＝執行順序。策略回測與參數最佳化走同一條路，差別只在計算那一步。網頁見 I，命令列工具見 J；兩邊用同一份引擎。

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

## J. 命令列工具 kbt

階段：全部在 `kbt` 自己的程序；讀 Parquet 檔與策略檔，寫 `data/backtests/`，不連資料庫。
決策見 [0017](../decisions/0017-backtest-cli.md)。

![命令列回測流程](images/backtest_run-2.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Command["kbt run／optimize<br/>backtest/cli/main.py"]
  Files[("strategy/名稱/<br/>strategy.py、config.toml")]
  Config{"設定與參數合法？<br/>backtest/cli/config.py"}
  Wrong["❌ 結束碼 2：<br/>指出檔案與欄位或行號"]
  Panel["資料面板<br/>backtest/panel/"]
  Known{"策略、設定與資料<br/>都檢查過？"}
  Guard["截到較早的日期重算<br/>backtest/strategy/guard.py"]
  Peek{"過去的訊號都相同，<br/>成交時點不早於資料可得？"}
  Convert["轉成積木，寫進暫存的積木目錄<br/>backtest/strategy/convert.py"]
  Engine["計算，與網頁同一份引擎<br/>backtest/worker/engine.py"]
  Fresh{"計算途中<br/>行情更新了？"}
  Best{"最佳化：選出的參數<br/>也通過檢查？"}
  Save[("data/backtests/編號/<br/>寫完才改名")]
  Shown["✅ 摘要與限制<br/>backtest/cli/report.py"]

  Files --> Command
  Command --> Config
  Config -- "否" --> Wrong
  Config -- "是" --> Panel
  Panel --> Known
  Known -- "是" --> Convert
  Known -- "否" --> Guard
  Guard --> Peek
  Peek -- "否" --> Wrong
  Peek -- "是" --> Convert
  Convert --> Engine
  Engine --> Fresh
  Fresh -- "是" --> Panel
  Fresh -- "否" --> Best
  Best -- "否" --> Wrong
  Best -- "是，或只是回測" --> Save
  Save --> Shown
```

</details>

- 最佳化途中按 Ctrl-C：不再開始新的組合，已完成的照常整理、保存並標明未跑完，結束碼 130；再按一次就直接放棄。
- 結果資料夾裡有當時的 `strategy.py` 與完整設定，用 `kbt run data/backtests/<編號>` 就能重跑。
