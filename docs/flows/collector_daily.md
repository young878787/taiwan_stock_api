# 流程：盤後採集與服務層重建

流程檔，箭頭＝執行順序。入口是 `python -m kstock.daemon`，排程表是 [`contracts/jobs.json`](../../contracts/jobs.json)。

## D. 盤後採集

階段：主迴圈單執行緒（`Service.step`，最多每 5 秒一輪）；工作本體在另一條執行緒，會連網與寫檔；同時只有一個會寫資料的工作。
決策見 [0008](../decisions/0008-official-history-sources.md)、[0014](../decisions/0014-single-release-postgres.md)、[0018](../decisions/0018-monthly-revenue.md)。

![盤後採集流程](images/collector_daily-1.png)

<details><summary>圖的原始碼</summary>

```mermaid
flowchart TD
  Jobs[("contracts/jobs.json<br/>排程、重試、截止")]
  Rerun["ops rerun 手動重跑<br/>ops/rerun.py"]
  Step["主迴圈 Service.step<br/>daemon/service.py、scheduler.py"]
  Open{"到點且是<br/>交易日？"}
  Skip["⏭️ 等待，休市記 skipped_holiday"]
  Work["工作本體<br/>daemon/registry.py → ingest/"]
  Official[["證交所、櫃買<br/>adapters/twse.py、tpex.py"]]
  Fetched{"抓取與解析<br/>成功？"}
  Retry{"暫時性錯誤<br/>且未過截止？"}
  Failed["❌ failed，紅燈與告警"]
  Gate{"品質檢查通過？<br/>ingest/gate.py"}
  Quarantine["❌ data/quarantine/<br/>整批隔離，正本不動"]
  Write["合併寫入並記 audit<br/>ingest/audit.py<br/>storage/market.py"]
  Market[("PostgreSQL market 正本<br/>＋ data/normalized/ 快取檔")]
  Chain{"有下游工作？"}
  Done["✅ success"]
  Rebuild["serving_rebuild<br/>serving/build.py"]
  Serve[("data/serve/")]
  Settle["intraday_bars<br/>live/settle.py（見 F）"]

  Jobs --> Step
  Rerun -.-> Step
  Step --> Open
  Open -- "否" --> Skip
  Open -- "是" --> Work
  Work --> Official
  Official --> Fetched
  Fetched -- "否" --> Retry
  Retry -. "是，隔一段時間" .-> Step
  Retry -- "否" --> Failed
  Fetched -- "是" --> Gate
  Gate -- "否" --> Quarantine
  Gate -- "是" --> Write
  Write --> Market
  Market --> Chain
  Chain -- "沒有" --> Done
  Chain -- "價量、除權息、校驗後" --> Rebuild
  Chain -- "prices 後" --> Settle
  Rebuild --> Serve
```

</details>

| 時間 | 工作 | 程式 | 寫入的表 |
|---|---|---|---|
| 14:30 | `prices` | `ingest/daily_prices.py` | `daily`、`index_daily` |
| 接在 `prices` 後 | `intraday_bars` | `live/settle.py` | `bars_15m` |
| 16:30 | `institutional` | `ingest/chips.py` | `institutional` |
| 18:00 | `prices_final` | `ingest/daily_prices.py` | `daily`（最終成交量） |
| 20:30 | `monthly_revenue` | `ingest/revenue.py` | `monthly_revenue`（上個月的營收） |
| 21:30 | `margin` | `ingest/chips.py` | `margin` |
| 21:45 | `corporate` | `ingest/corporate.py` | `adj_event` |
| 次一交易日 08:00 | `cross_check` | `ingest/reconcile.py` | 重抓官方表覆寫更正 |
| 次一交易日 08:20 | `issued_shares` | `ingest/chips.py` | `issued_shares` |
| 週日 10:00 | `weekly_refresh` | `universe/weekly_refresh.py` | 標的主檔、下市清單、日曆 |
| 每天 03:00 | `maintenance` | `daemon/registry.py` | 不寫正本；壓縮與清理日誌 |
| 每天 03:30 | `database_backup` | `db/backup.py` | 不寫正本；以 `pg_dump` 備份 PostgreSQL |
| 接在 `prices`、`prices_final`、`corporate`、`cross_check` 後 | `serving_rebuild` | `serving/build.py` | `data/serve/` |

- 圖中的品質檢查是價量與籌碼的路徑；`corporate` 直接經 `ingest/audit.py` 寫入，`intraday_bars` 有自己的核對。
- `monthly_revenue` 的來源是公開資訊觀測站（`adapters/monthly_revenue.py`），欄值檢查在 `ingest/revenue.py`。申報期限以前家數少是正常的；期限日之後仍少於前一個月的 0.95 倍，已抓到的照樣寫入，工作重試到截止後失敗並告警。
- 被隔離與失敗的工作不會觸發下游。
- 寫入行情的順序（`MarketStore.write_normalized`）：算出新增與更新列 → 寫好 Parquet 暫存檔並算雜湊 → 一個交易寫入資料列與雜湊 → 暫存檔換成正式檔。中斷時兩邊的雜湊對不上，collector 啟動與每次寫入前會發現並由資料庫重建；`weekly_refresh` 另外逐表逐年核對內容。
