# 官方全市場回補操作說明

`python -m kstock.backfill` 用證交所／櫃買中心的逐日表回補 2008 年起的行情、法人、融資券、指數、除權息事件與發行股數（[ADR 0008](../decisions/0008-official-history-sources.md)），以及公開資訊觀測站的月營收（[ADR 0018](../decisions/0018-monthly-revenue.md)）。官方列覆寫同鍵的舊來源列；官方沒列出的舊列原樣保留。舊指令的 `--official` 仍可帶，效果相同。

上櫃法人 2008-01～2014-11 官方沒有資料，庫內是舊資料商停用前補的列，**刪掉就補不回來**（[ADR 0015](../decisions/0015-official-only-sources.md)）。

## 執行前檢查

- [ ] 回補完成前不要跑 `qlab export*`（見[已知影響](#已知影響qlab-的研究宇宙)）。
- [ ] 停掉採集服務。回補全程要持有 collector 鎖，daemon 執行中會直接結束（exit 4）。
  - systemd 部署：`systemctl --user stop kstock-collector`；前景執行就按 Ctrl-C。
- [ ] 磁碟可用 ≥ 3 GB（備份要正本大小加 2 GB 餘裕，不足會拒絕執行）。
- [ ] 這台主機沒有其他程式在大量打 `www.twse.com.tw`／`www.tpex.org.tw`／`mopsov.twse.com.tw`。
- [ ] 看一次計畫（不連網、不寫任何檔案）：

```bash
uv run python -m kstock.backfill --dry-run
```

2026-12-22 以現有正本實測：上市 17,189 次請求（約 28.6 小時）、上櫃 13,108 次（約 21.8 小時），其中發行股數兩市場各 228 次。各主機交錯並行，每主機 6 秒一次，所以總時間看上市；扣掉每天 14:00–19:30，不中斷執行約 1.5 個日曆天（未計限流退避）。

## 執行

```bash
mkdir -p data/logs
nohup .venv/bin/python -m kstock.backfill > data/logs/backfill.out 2>&1 &
echo $!                      # 停止時 kill -TERM <這個 PID>
tail -f data/logs/backfill.out
```

- 第一次寫入前自動備份行情到 `data/backups/normalized-<時間>/`：`normalized/` 的複本（附 `SHA256SUMS`，供比對）與資料庫的 `market.dump`（供還原）。續跑沿用同一份。
- 台北 **14:00–19:30 不發任何請求**：自動寫出資料、放掉 collector 鎖，19:30 取回鎖繼續。期間 daemon 若被啟動並拿走鎖，回補以 exit 4 結束。
- 只回補今天以前的資料；不改 `data/run/ingest_state.json`。
- 可縮小範圍：`--start`、`--end`、`--tables daily,institutional,margin,index,adj_event,issued_shares,monthly_revenue`、`--markets TSE,OTC`、`--max-requests N`、`--until HH:MM`。

### 發行股數（`issued_shares`）

市值排名（`GET /api/v2/universe/market-cap`）的股數來源。每市場每月只取一天＝該月**最後一個已知交易日**（上市 `MI_QFIIS`、上櫃 `dailyQuotes`），2008 起合計 456 次請求，只回補這張表約 0.4 小時：

```bash
uv run python -m kstock.backfill --tables issued_shares
```

- 「已知交易日」來自庫內行情與指數；行情還沒回補的年份以週一至週五推定。建議在行情回補完成後執行（預設 `--tables` 的順序即如此）。
- 未走完的當月用今天以前最後一個交易日，記 `partial`，下次執行會再抓。
- 該日查無資料一律記 `failed`（不當成休市），不會靜默跳過整個月。
- 排名另需快照日的行情：任一市場有行情的普通股不到 95%，該快照不用。

### 月營收（`monthly_revenue`）

2008-01 起每月上市、上櫃各一份報表，到 2026-11 共 454 次請求；兩市場在同一台主機，每 6 秒一次，至少 45 分鐘：

```bash
systemctl --user stop kstock-collector
uv run python -m kstock.backfill --tables monthly_revenue --dry-run   # 先看計畫
uv run python -m kstock.backfill --tables monthly_revenue
systemctl --user start kstock-collector
```

- 正式資料已在 2026-12-26 回補完成（375,185 列）；之後由每日工作接續，只有重建或補洞時才要再跑。各年缺漏見[計畫書 7.4](../plans/completed/2026-12-26-backtest-issues.md)。
- **越早回補越好**：官方重新產生歷史報表時，會拿掉後來下市的公司，補不回來。重抓時報表少了的公司，庫內舊列不刪。
- 只抓已經結束的月份。次月還沒走完的那個月記 `partial`，下次執行會再抓。
- 回補的列 `first_seen` 是空的；每日採集已經記下的日期不會被洗掉。
- 家數低於前一個月的 0.9 倍（沒有前一個月時用各年代下限）就隔離；已過期限卻沒有資料的月份記 `failed`。

### 分批建議

`--until HH:MM` 指「下一次」到達該時刻。

| 方式 | 做法 |
|---|---|
| 週末一次跑完 | 週五晚上當日工作都成功後停 daemon，直接跑（不加 `--until`），預估週日下午完成；週一 08:00 前啟動 daemon |
| 分四個平日夜 | 每晚 21:45 的工作成功後（約 23:45 前）停 daemon，跑 `--official --until 07:50`，結束後啟動 daemon（趕在 08:00 `cross_check` 之前）；重複到完成 |

daemon 重啟後會自行補跑停機期間漏掉的工作。週末一次跑完會蓋過週日 10:00 的 `weekly_refresh`，可事後用 `uv run python -m kstock.ops rerun weekly_refresh` 補跑。

## 中斷、續跑與進度

- Ctrl-C 或 `kill -TERM`：做完目前這個單位、寫出緩衝後結束。連按兩次立即中止（未寫出的部分下次重抓）。
- 續跑就是重下同一個指令：已 `done`／`holiday` 的（表, 市場, 期間）不再請求。
- `--refetch` 讓範圍內的單位全部重抓；被它開頭的那次執行中斷後，**續跑不要再帶 `--refetch`**。
- 進度（唯讀，回補執行中也可看）：

```bash
.venv/bin/python -m kstock.backfill --status
```

日誌在 `data/logs/`：`ingest/`（限流、失敗）、`quality/`（閘門）、`audit/`（每批寫入的列數與前後雜湊）。

| exit code | 意思 | 處理 |
|---|---|---|
| 0 | 完成（未走完的當月指數、當年除權息記 `partial`） | 做完成後驗證 |
| 3 | 還有未完成：停止條件、中斷、限流、失敗或隔離 | 看輸出與 `--status`，重下同一指令 |
| 4 | 拿不到 collector 鎖 | 停 daemon 後再跑 |
| 1 | 備份失敗，或官方版式改變 | 版式改變的現場在 `data/logs/payloads/`，修解析器後再跑；其他表照常完成 |

限流（HTTP 428 或封鎖頁；公開資訊觀測站是 HTTP 200 的「查詢過於頻繁」頁）時退避 60／180／420 秒，第四次仍限流就結束；過一陣子重下同一指令。

連線逾時時退避 5／15／45 秒，仍失敗就把該單位記 `failed`、繼續做其他單位；重下同一指令會補抓。除權息 `TWT49U` 較容易遇到（2026-12-22 晚間實測：CDN 有快取時 0.1 秒內回應，沒有快取時可能超過 60 秒）。

`failed`「庫內認為是交易日，官方表卻沒有資料」：先重跑。重跑仍失敗代表庫內日曆把臨時休市（颱風假）當交易日，這種單位可以留著不理。

## 放行隔離批次

列數低於下限（前一個官方日的 0.95 倍，法人為 0.7 倍；沒有前一日基準時用各年代下限）或欄值檢查不過的批次不寫正本，改存到 `data/quarantine/<表>/`。同一（表, 市場）連續 3 次隔離就停掉該串，其他表照常。

1. `--status` 看原因，到 `data/quarantine/` 打開該批 parquet 確認。
2. 列數下降若是下市潮、大批上櫃轉上市、長假前後的正常變化，放行；**不要**為此改下限。
3. 放行（不連網，停 daemon 後執行；欄值檢查仍會做，不過就不放行）：

```bash
.venv/bin/python -m kstock.backfill --accept-quarantine 2015-03-02
.venv/bin/python -m kstock.backfill --accept-quarantine margin:OTC:2016-01-04
```

4. 重下回補指令，讓停掉的那一串接著跑。

## 還原

備份是**第一次回補寫入前**的狀態；還原會一併丟掉之後 daemon 寫入的行情（重啟後它只補跑最近的缺日）。
正本在 PostgreSQL，**只換回 Parquet 檔沒有用**，會被資料庫重建蓋掉，所以要還原備份裡的 `market.dump`。

```bash
systemctl --user stop kstock-collector                       # 1. 停採集與回補
set -a; . ./.env; set +a                                     #    帶入資料庫連線設定
PGPASSWORD=$KSTOCK_DB_PASSWORD pg_restore --clean --if-exists --no-owner --exit-on-error \
  -h "$KSTOCK_DB_HOST" -p "$KSTOCK_DB_PORT" -U "$KSTOCK_DB_USER" -d "$KSTOCK_DB_NAME" \
  data/backups/normalized-<時間>/market.dump                 # 2. 還原資料庫的行情
mv data/normalized data/normalized.before-restore            # 3. 移開快取檔，由資料庫重建
.venv/bin/python -m kstock.ops rebuild-cache
PGPASSWORD=$KSTOCK_DB_PASSWORD psql -h "$KSTOCK_DB_HOST" -p "$KSTOCK_DB_PORT" -U "$KSTOCK_DB_USER" -d "$KSTOCK_DB_NAME" \
  -c 'DELETE FROM ops.backfill_unit'                         # 4. 清掉進度，之後重跑才會重抓
systemctl --user start kstock-collector
.venv/bin/python -m kstock.ops rerun serving_rebuild         # 5. 重建服務層
```

2026-12-25 改存 PostgreSQL **以前**的備份裡沒有 `market.dump`，只能拿來比對；要還原請用每週的行情備份（[維運手冊 §6](operations.md#6-備份與還原)）。

## 補回早期減資調整

官方減資表上市自 2011 年、上櫃自 2013 年才查得到。更早的減資在正本裡沒有事件，復權後會出現假的暴漲（2357 於 2010-06-24 單日 +377%）。這個指令改用恢復買賣日的官方平盤基準補進 `adj_event`，只需要跑一次：

```bash
systemctl --user stop kstock-collector                       # 單一寫入者：先停 collector
uv run python -m kstock.backfill --repair-events --dry-run   # 只列候選筆數與請求數
uv run python -m kstock.backfill --repair-events             # 每主機間隔 6 秒，約 15 分鐘；14:00–19:30 不執行
systemctl --user start kstock-collector
```

- 中途被限流會先寫入已取得的部分並以代碼 3 結束；稍後重跑同一指令，已補的不會重複。
- 影響：前復權 K 線、網頁回測，以及**之後重新匯出**的 qlab `$factor`（同樣讀 `adj_event`）；既有的 h5 與舊報告不變。
- 補不到的跳動由回測規則處理：普通股復權後仍超過漲跌幅上限的報酬以 0 計，並逐筆列在結果頁。

## 完成後驗證清單

- [ ] `--status`：沒有 `failed`／`quarantined`（或每一筆都有解釋）。
- [ ] 覆蓋率報告：

```bash
uv run python -m kstock.coverage --out data/quality/coverage_report.md   # 同名 .json 一併寫出
```

  - 各市場 × 各年的缺日數與缺日清單。
  - 「官方覆寫列數」，以及「回補前備份 vs 官方（抽樣 10 日）」：收盤與股數差異應為 0，不是 0 要逐筆查。
  - 「官方當日未列出的舊列」：分類是推定，**要不要刪或改由使用者決定**。
- [ ] 啟動 daemon，重建服務層：`uv run python -m kstock.ops rerun serving_rebuild`，再看 `uv run python -m kstock.ops status`。
- [ ] `uv run python -m qlab verify-data`（預期結果見下一節）。

## 已知影響：qlab 的研究宇宙

正式研究宇宙是市值前 100 名企業（逐時點，[ADR 0009](../decisions/0009-market-cap-universe.md)）。現有的 h5 檔不受回補與 daemon 影響；**重新匯出會覆蓋它們，而它們是舊報告唯一的重現依據，要先備份**。

- 回補之後 `daily` 的標的會從 444 檔變成兩千多檔。舊口徑 tw100＝`sorted(標的鍵)[:100]`，`OTC` 排在 `TSE` 之前，所以從新資料切出的 tw100 與原名單重疊 0 檔（2026-12-22 以 instrument 表試算）；程式會警告，但不會擋。
- 上櫃轉上市的股票：官方列的 `market` 是當時的市場，qlab 載入時統一成最新的市場別，所以一檔股票只有一個鍵（`export_h5.with_latest_market`）。
- `$factor` 改由正本 `adj_event` 計算（含減資、分割、現金增資）。`adj_event` 涵蓋不足時 `export-h5` 直接報錯。舊報告的數字因此不會重現在新資料上。

### 回補後重建 qlab 資料

```bash
cp -a data/qlab "data/qlab-before-mcap-$(date +%F)"     # 1. 備份舊 h5 與報告
uv run python -m qlab export-h5                          # 2. 全市場，官方復權
uv run python -m qlab verify-data                        # 3. 與正本對帳
uv run python -m qlab export-mcap100                     # 4. 市值前 100 的聯集與名單
uv run python -m qlab export                             # 5. Qlib bin 格式
uv run python -m qlab backtest --mcap-top-n 100 --oos 0.7    # 6. 新口徑的樣本外結果
```
