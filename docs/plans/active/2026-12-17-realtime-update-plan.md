# 長期自動更新與盤中資料計畫

建立日期：2026-12-17。狀態：盤後缺口補齊已實作；盤中 tick／分鐘級待處理。

> 文中的 `kstock.update` 與 FinMind 已移除（[ADR 0015](../../decisions/0015-official-only-sources.md)），每日更新改由 collector 執行。

## 一、2026-12-17 盤點結論

| 表 | 列數 | 檔數 | 區間（盤點時） |
|---|---|---|---|
| daily | 1,237,267 | 444 | 2008-01-02 ~ 2026-08-26（原始價，未復權） |
| institutional | 393,755 | 300 | 2021-01-04 ~ 2026-08-26 |
| margin | 386,072 | 298 | 2021-01-04 ~ 2026-08-26 |
| hourly | 46,117 | 20 | 2024-09 ~ 2026-08-27（Yahoo，量能不可靠） |
| instrument | 3,148 | 3,148 | 快照 |

資料停在 2026-08-26，約 16 週未更新；`kstock` 沒有增量更新入口，也沒有排程。

## 二、已完成（本次）

- `src/kstock/update.py`：增量更新 CLI。以各檔「既有最大日期 +1」為起點補到今天，重跑冪等；402 額度耗盡即中止，重跑從斷點續補。
- `src/kstock/storage/parquet.py`：寫入改為暫存檔 + `os.replace` 原子寫入。
- `tests/pipeline/test_update.py`：2 個測試；全部測試 202 個通過。
- 缺口補齊：背景執行 `uv run python -m kstock.update`（300 檔 × daily/institutional/margin，約 900 請求，預估 1～2 小時）。**結果需另行確認**：重跑 `uv run python -m kstock.update --dry-run` 看各表是否還有待補檔數；失敗項重跑即續補。

```bash
uv run python -m kstock.update --dry-run   # 只列各表待補檔數
uv run python -m kstock.update             # 補到今天（可重複執行）
```

## 三、待辦（依優先順序）

### A. 盤中 tick／分鐘級（卡在憑證）

> 2026-12-23：本節由[分K＋盤中即時行情計畫](../completed/2026-12-23-intraday-realtime.md)取代（2026-12-25 結案，盤中驗收未通過）；以下保留為需求來源。

阻塞項：
1. `.env` 的 `SHIOAJI_KEY`、`SHIOAJI_SECRET` 為空，需自行填入（勿貼到對話或 commit）。
2. 環境未安裝 `shioaji`，需同意加入依賴。
3. 決定關注標的（建議先 20～50 檔，不收全市場 tick）。

實作計畫：
1. 新增 `ShioajiAdapter`（tick、1 分 K），輸出符合 `models/schema.py` 的 `tick`、`minute`。
2. 盤中收集器常駐訂閱關注清單，先寫 `raw/shioaji/`，收盤後轉 `normalized/minute`、`normalized/tick`。
3. ~~systemd timer：08:50 啟動、13:35 收尾。~~ 改為 collector daemon 管理的子程序（ADR 0004 第 9 條、設計文件 D10「隔離」列），盤中時段由排程器啟停。
4. 先用模擬模式與 mock 測試，再於下個交易日盤中實測（盤後無法驗證即時訂閱）。

### B. 盤後自動化（不需憑證，可先做）

> 2026-12-21：本節的「systemd timer＋flock」做法已由 [ADR 0004](../../decisions/0004-trading-terminal-architecture.md) 第 9 條（常駐 collector daemon）取代，實作依 `docs/design/trading_terminal_architecture.md` D10–D12 與 WP-A2／J／K／G；以下條列僅保留為需求來源。

1. 以 TWSE MI_INDEX 全市場單日行情（`WholeMarketQuotes.fetch_day`）當每日增量主路徑，一次請求取全市場；上櫃（TPEX）端點尚未解。
2. systemd timer 於盤後約 14:30 後執行 `kstock.update`；寫入狀態與品質報告到 log。
3. 檔案鎖（flock），避免排程重疊。
4. 交易日曆：區分休市日與抓取失敗。
5. 品質檢查（`check_daily_quality`）接上落地與告警。
6. 宇宙與 instrument 定期刷新（目前固定 300 檔快照；新上市、下市不會自動納入）。

### C. 其他已知缺口

- 復權只在 `qlab export-h5` 計算，資料庫層無復權價或除權息事件表。
- 目前只更新 `top_liquidity_300` 宇宙；其餘 144 檔多為下市回補，不在增量範圍。
- FinMind 免費額度約 600 請求/小時；每日 300 檔 × 3 表約 900 請求，超過額度，需靠 MI_INDEX 或分批。

## 四、驗證備忘

- 離線測試：`uv run pytest`（202 通過）。
- 增量更新冒煙測試：2330、2317 補到 2026-12-17，各 76 列。
- 尚未驗證：全量補齊結果、任何 Shioaji 功能。
