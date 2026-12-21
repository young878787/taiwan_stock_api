# TWSE／TPEx 端點清單

最後更新：2026-12-21。端點從「候選」改為「已驗證」時，同步更新本檔並附上錄製檔路徑。

## 一、已驗證（repo 內有程式與測試）

| 用途 | 端點與參數 | 回應 | 單位與備註 | 使用處 |
|---|---|---|---|---|
| 單檔月日K | `GET https://www.twse.com.tw/exchangeReport/STOCK_DAY?response=json&date=YYYYMM01&stockNo=2330` | `{stat, fields, data}`；`data` 每列對應 `fields`：日期、成交股數、成交金額、開盤價、最高價、最低價、收盤價、漲跌價差、成交筆數 | 日期為民國 `'112/08/28'`；成交股數為**股**；一次請求一個月 | `kstock.adapters.twse.TWSEAdapter.get_daily_bars` |
| 一日全市場行情 | `GET https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=YYYYMMDD&type=ALLBUT0999&response=json`；失敗時退回 `GET https://www.twse.com.tw/exchangeReport/MI_INDEX`（參數相同） | 新版：`tables[]`，挑 `fields` 含「證券代號」的表；舊版：頂層 `fields`／`data` | 欄位含證券代號、證券名稱、成交股數（股）、成交金額、收盤價等；歷史可回溯（實測 2008-01-04 → 717 檔，2026-09 → 1,379 檔）；**僅上市** | `kstock.universe.twse_whole_market.WholeMarketQuotes.fetch_day`、`kstock.universe_history` |
| 最新交易日全市場 | `GET https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL` | JSON 陣列，每筆 `{Date, Code, Name, TradeVolume, TradeValue, OpeningPrice, HighestPrice, LowestPrice, ClosingPrice, Change, Transaction}` | `Date` 為 7 碼民國 `'1150924'`；`TradeVolume` 為**股**；**只有最新一個交易日**，不能查歷史 | `kstock.adapters.twse.normalize_daily_snapshot`、`kstock.pipeline.opendata` |
| 終止上市公司清單 | `GET https://www.twse.com.tw/company/suspendListingCsvAndHtml?lang=zh&startYear=&type=csv` | **Big5** CSV | 民國年日期；權威的下市日（含先停牌後下市者）；也包含上市轉上櫃者（需剔除仍活躍的代碼） | `kstock.universe_history.fetch_terminated_list`、`parse_terminated_csv` |

## 二、候選（尚未實測，WP-A0 負責；路徑與欄位僅供起點）

| 用途 | 候選端點 | 待確認 |
|---|---|---|
| 三大法人買賣超（上市） | `https://www.twse.com.tw/rwd/zh/fund/T86?date=YYYYMMDD&selectType=ALLBUT0999&response=json` | 欄位、單位（股）、發布時間 |
| 融資融券（上市） | `https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date=YYYYMMDD&selectType=ALL&response=json` | 單位（預期為張）、表結構（`tables[]`）、發布時間 |
| 除權除息計算結果 | `https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate=YYYYMMDD&endDate=YYYYMMDD&response=json` | 是否含參考價、現金／股票股利、減資是否另表 |
| 休市日 | `https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule` | 年度範圍、是否含補班日 |
| 上櫃每日收盤行情 | `https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes` | 2026-09-11 實測 OpenAPI 需 apikey；web 端點回 404/302。需申請 apikey 或另覓端點 |
| 上櫃法人、融資券、除權息 | TPEx 對應報表 | 全部未解 |

## 三、實測紀錄格式

每個端點實測後，在設計文件附錄（WP-A0）寫下：

```
端點：<URL 與參數>
實測日：YYYY-MM-DD（台北）    樣本交易日：YYYY-MM-DD
回應：HTTP <碼>，stat=<值>，列數=<N>
欄位對照：<官方欄名> → <schema 欄名>（單位）
發布時間：<最早可取得的時間>
歷史深度：<最早可查日期>
錄製檔：tests/fixtures/http/<source>/<file>
異常：<休市回應、缺值樣式、限流觀察>
```
