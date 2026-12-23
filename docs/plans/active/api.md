# 台股公開資料 API 探索與實作指南（TWSE / TPEx）

## 總覽：`openapi.twse.com.tw` 的定位與限制

`openapi.twse.com.tw` 的本質是**「每日盤後靜態快照（Snapshot）」**，免金鑰、直接 `GET` 即可回傳全市場 JSON，但有以下先天限制：
- 全站端點皆**不接受日期參數**（帶 `?date=` 無效），無法回溯歷史日 K。
- **不提供**盤中即時報價（盤中查詢仍為前一交易日收盤資料）。
- **不提供**上市三大法人逐檔買賣超明細。
- 部分端點（如融資融券 `MI_MARGN`）未標示資料日期。

若要在不購買付費 API 的前提下補齊所有缺口，可直接搭配證交所（TWSE）與櫃買中心（TPEx）的另外兩套官方公開介面：**RWD 報表 API**（歷史日 K、三大法人、含日期的融資融券）與 **MIS 即時行情介面**（盤中報價）。

---

## 一、官方公開端點完整對照表

### 1. 上市（TWSE）對應端點

| 需求項目 | 官方端點（皆為 `GET`，免 Key） | 關鍵參數 | 說明與優勢 |
| :--- | :--- | :--- | :--- |
| **上市三大法人**（逐檔） | `https://www.twse.com.tw/rwd/zh/fund/T86` | `date=YYYYMMDD`<br>`selectType=ALLBUT0999`<br>`response=json` | **可指定歷史日期**。一次回傳單日全市場（不含權證）外資、投信、自營商買進/賣出/買賣超。 |
| **歷史日 K（全市場單日）** | `https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX` | `date=YYYYMMDD`<br>`type=ALLBUT0999`<br>`response=json` | **最推薦的歷史回補端點**。1 個請求拿當天全上市個股 OHLCV + 大盤各類指數，比逐檔抓快上百倍。 |
| **歷史日 K（單檔整月）** | `https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY` | `date=YYYYMM01`<br>`stockNo=2330`<br>`response=json` | 適合單檔補漏或驗證，一次回傳該月份所有交易日。 |
| **融資融券（含日期）** | `https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN` | `date=YYYYMMDD`<br>`selectType=ALL`<br>`response=json` | 比 OpenAPI 版多了明確日期與歷史回溯能力；`selectType=MS` 則只取大盤信用交易彙總。 |
| **盤中即時行情**（上市+上櫃） | `https://mis.twse.com.tw/stock/api/getStockInfo.jsp` | `ex_ch=tse_2330.tw\|otc_8299.tw`<br>`json=1&delay=0` | 官方基本市況報導底層介面，**約 5 秒快照更新**，支援用 `\|` 串接多檔上市（`tse_`）、上櫃（`otc_`）與大盤指數（`tse_t00.tw`）。 |

#### 常用請求範例
```text
# 上市三大法人（2026-12-18）
https://www.twse.com.tw/rwd/zh/fund/T86?date=20261218&selectType=ALLBUT0999&response=json

# 全上市歷史日 K（2026-12-18）
https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=20261218&type=ALLBUT0999&response=json

# 上市融資融券（2026-12-18）
https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date=20261218&selectType=ALL&response=json

# 盤中即時行情（台積電 + 大盤指數 + 群聯）
https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_2330.tw|tse_t00.tw|otc_8299.tw&json=1&delay=0
```

---

### 2. 上櫃（TPEx）對應端點

櫃買中心同樣具備「OpenAPI 快照」與「網站歷史查詢 API」兩套系統：

| 需求項目 | 官方端點 | 備註 |
| :--- | :--- | :--- |
| **上櫃最新快照（日 K）** | `https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes` | 僅提供最新一個交易日。 |
| **上櫃最新快照（三大法人）** | `https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading` | TPEx OpenAPI **有直接提供上櫃三大法人**。 |
| **上櫃最新快照（融資融券）** | `https://www.tpex.org.tw/openapi/v1/tpex_mainboard_margin_balance` | 僅提供最新一個交易日。 |
| **上櫃歷史日 K** | `https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes` | 帶 `date=YYYY/MM/DD&response=json`（日期需 URL encode，例如 `2026%2F12%2F18`），可回溯歷史全上櫃單日行情。 |

---

## 二、實戰串接必踩的 5 個地雷

### 1. MIS 即時報價的 `z`（最新成交價）常出現 `"-"`
- `getStockInfo.jsp` 回傳 JSON 的 `msgArray` 中：
  - `z`：最近成交價
  - `o` / `h` / `l`：當日開 / 高 / 低
  - `v`：累計成交張數
  - `y`：昨收
  - `b` / `a`：最佳五檔委買 / 委賣價（以 `_` 分隔）
- **地雷**：若該 5 秒區間內無撮合成交（冷門股或試撮階段），`z` 會直接回傳 `"-"`。實務上需做 fallback：當 `z == "-"` 時，可改取買賣五檔中價、上一筆快取價，或開盤前取 `y`（昨收）。
- **批次上限**：單次 `ex_ch` 建議控制在 **50～80 檔**以內，過長容易遇到 URL 長度限制或回傳空陣列。

### 2. 嚴格的 Rate Limit 與 IP 暫時封鎖
- `www.twse.com.tw/rwd/...` 與 `mis.twse.com.tw` 皆有嚴格的連線頻率限制（實測約每 5 秒超過 3 次請求，或高併發輪詢，容易觸發 `ConnectionResetError` 或暫時封鎖 IP 15～30 分鐘）。
- **建議解法**：
  - **歷史回補**：嚴格使用**單執行緒 + 每次請求 `sleep(3~5秒)`**。一天只需打 3 支全市場 API，回補 1 年（約 240 個交易日）僅需約 30～40 分鐘，無需多執行緒硬撞。
  - **即時報價**：監控自選股或熱門股（< 100 檔）時，每 5～10 秒批次輪詢一次即可；若需**全市場 1,800 檔即時串流**，免費官方端點無法負荷，應改接券商免費 API（如**永豐 Shioaji**、**富邦 Fugle MarketData**，開戶即可使用 WebSocket 推播）。

### 3. `MI_INDEX` 的 JSON 結構會隨年份變動
- `rwd/zh/afterTrading/MI_INDEX` 回傳的不是單一陣列，而是包在 `tables` 裡的多張報表（指數表、大盤統計、漲跌家數、每日收盤行情）。
- **切勿寫死 `tables[8]` 等固定索引**，不同日期的索引可能偏移；務必透過 `table["title"]` 包含 `"每日收盤行情"` 或檢查 `fields` 欄位名稱來動態定位。

### 4. 數字格式與日期格式混雜
- 數字多為含千分位逗號的字串（如 `"1,085.00"`），漲跌符號與數值分開（有時甚至夾帶 HTML tag），空值會給 `"--"` 或 `""`，清洗時需統一做字串替換與安全轉型。
- OpenAPI 與部分 TPEx 端點會出現民國年（如 `1151223`）或缺少日期欄位；入庫時建議統一改用 RWD 端點，或以 `STOCK_DAY_ALL` 的 `Date` 欄位作為當日基準交易日。

### 5. 盤後資料上架時間差
盤後資料並非 13:30 收盤即更新，排程抓太早會拿到前一日資料或空陣列。各類資料實際上架時間如下：
- **14:00 ~ 14:30**：`STOCK_DAY_ALL`、`MI_INDEX`（每日收盤行情）
- **15:00 ~ 16:00**：`T86`（三大法人買賣超）
- **20:30 ~ 21:30**：`MI_MARGN`（融資融券餘額，需等各授信機構與證金公司結算回傳）

---

## 三、建議的資料管線分工策略（三軌分離）

針對「即時更新 + 完整日 K / 籌碼」的目標，最穩定的免費官方架構如下：

1. **歷史回補（一次性 / 補漏）**
   - 統一走 `www.twse.com.tw/rwd/zh/`（`MI_INDEX` + `T86` + `MI_MARGN`）與 `www.tpex.org.tw/www/zh-tw/`。
   - 以「日」為單位單執行緒循序抓取，單日僅需 3～4 次請求即可取得上市櫃全市場資料。

2. **每日盤後定時更新（Cron Job）**
   - `14:40`：抓取 `MI_INDEX`（或 OpenAPI `STOCK_DAY_ALL`）寫入日 K 與大盤指數。
   - `16:10`：抓取 `T86` 寫入三大法人買賣超。
   - `21:30`：抓取 RWD 版 `MI_MARGN`（帶當日 `YYYYMMDD`）寫入融資融券，徹底避開 OpenAPI 無日期欄位的問題。

3. **盤中即時更新（09:00 ~ 13:30）**
   - **少數標的（< 100 檔）**：每 5～10 秒批次輪詢 `mis.twse.com.tw/stock/api/getStockInfo.jsp`，在記憶體內即時組裝當日 K 棒，收盤後再由盤後資料覆寫校正。
   - **全市場監控（> 500 檔）**：直接串接券商 API（Shioaji / Fugle）的即時 WebSocket。