# 台股公開資料 API 指南（TWSE / TPEx）

> 這份原是開工前的端點探索筆記，2026-12-25 依現行程式與文件對齊。資料只來自官方端點（[ADR 0015](../../decisions/0015-official-only-sources.md)）。下列內容有自己的正本，有出入時以正本為準：
>
> - 端點參數、欄位、單位、歷史深度：skill `twse-api` 的[端點清單](../../../.claude/skills/twse-api/references/endpoints.md)
> - 排程時間、重試與截止：[`contracts/jobs.json`](../../../contracts/jobs.json)
> - 盤中即時行情的決定：[ADR 0012](../../decisions/0012-intraday-in-api-process.md)、[0014](../../decisions/0014-single-release-postgres.md)
> - 回補操作：[回補操作說明](../../guides/backfill.md)

## 總覽：`openapi.twse.com.tw` 的定位與限制

`openapi.twse.com.tw` 的本質是**「每日盤後靜態快照（Snapshot）」**，免金鑰、直接 `GET` 即可回傳全市場 JSON，但有以下先天限制：
- 端點**不接受日期參數**（帶 `?date=` 無效），無法回溯歷史日 K。
- **不提供**盤中即時報價（盤中查詢仍為前一交易日收盤資料）。
- **不提供**上市三大法人逐檔買賣超明細。
- 部分端點（如融資融券 `MI_MARGN`）未標示資料日期。
- `STOCK_DAY_ALL` 當天晚上常還沒換成當日資料，不適合當每日主來源。

缺口由另外三套官方公開介面補齊：**RWD 報表 API**（歷史日 K、三大法人、融資融券，上櫃為櫃買新版網站）、**ISIN 一覽表**（股票清單）與 **MIS 即時行情介面**（盤中報價）。

---

## 一、官方公開端點對照表

下表只列主要需求；完整清單（除權息、減資、指數、休市日、下市清單、重大訊息等）見 skill `twse-api`。

### 1. 上市（TWSE）

| 需求項目 | 官方端點（皆為 `GET`，免 Key） | 關鍵參數 | 說明 |
| :--- | :--- | :--- | :--- |
| **歷史日 K（全市場單日）** | `https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX` | `date=YYYYMMDD`<br>`type=ALLBUT0999`<br>`response=json` | **每日入庫與回補的主來源**。1 個請求拿當天全上市個股 OHLCV 與大盤指數。起點 2004-02-11。 |
| **歷史日 K（單檔整月）** | `https://www.twse.com.tw/exchangeReport/STOCK_DAY` | `date=YYYYMM01`<br>`stockNo=2330`<br>`response=json` | 單檔補漏或驗證用。最早只到 2010-01-04，不適合回補。 |
| **三大法人**（逐檔） | `https://www.twse.com.tw/rwd/zh/fund/T86` | `date=YYYYMMDD`<br>`selectType=ALLBUT0999`<br>`response=json` | 單日全市場（不含權證）。起點 2012-05-02；更早用 `TWT38U`／`TWT44U`／`TWT43U`。 |
| **融資融券（含日期）** | `https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN` | `date=YYYYMMDD`<br>`selectType=ALL`<br>`response=json` | 單位是**張**。`selectType=MS` 只取大盤信用交易彙總。 |
| **發行股數**（市值排名用） | `https://www.twse.com.tw/rwd/zh/fund/MI_QFIIS` | `date=YYYYMMDD`<br>`selectType=ALLBUT0999`<br>`response=json` | 單位是股。 |

### 2. 上櫃（TPEx）

櫃買中心有「OpenAPI 快照」與「網站歷史查詢 API」兩套。**本專案用後者**（`https://www.tpex.org.tw/www/zh-tw/`，免金鑰，`date=YYYY/MM/DD&response=json`，日期需 URL encode）：

| 需求項目 | 路徑 | 歷史起點與備註 |
| :--- | :--- | :--- |
| **歷史日 K（含發行股數）** | `afterTrading/dailyQuotes` | 2007-04-23。含權證，要依股票清單篩選。 |
| **三大法人** | `insti/dailyTrade`（另帶 `type=Daily&sect=EW`） | 2014-12-01。更早官方沒有資料。 |
| **融資融券** | `margin/balance` | 2008-01-02 可查。單位是張。 |

OpenAPI 快照（`https://www.tpex.org.tw/openapi/v1/` 下的 `tpex_mainboard_daily_close_quotes`、`tpex_3insti_daily_trading`、`tpex_mainboard_margin_balance`）只有最新一個交易日，只作備援。

### 3. 股票清單（ISIN 一覽表）

`https://isin.twse.com.tw/isin/C_public.jsp?strMode=2`（上市）、`4`（上櫃）、`5`（興櫃）：代碼、名稱、上市日、市場、產業別。

- **cp950 的 HTML 表格**，不是 JSON；上市頁約 10 MB，大多是權證（略過）。
- ETF、ETN、存託憑證、受益證券的**產業別是空的**，要依分段標題列補上，否則證交稅率會算錯。
- 只列現行標的，下市股保留庫內舊列；上市日只供顯示，不得用於回測宇宙。
- 三個市場都抓到、且各不少於近期列數的 95% 才寫入，否則保留舊表並告警。

### 4. 盤中即時行情（上市、上櫃共用）

`https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_2330.tw|otc_8299.tw&json=1&delay=0`

官方基本市況報導的底層介面，沒有官方文件。`ex_ch` 用 `|` 串接多檔上市（`tse_`）、上櫃（`otc_`），大盤指數是 `tse_t00.tw`。

#### 常用請求範例
```text
# 全上市單日行情（2026-12-18）
https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=20261218&type=ALLBUT0999&response=json

# 上市三大法人（2026-12-18）
https://www.twse.com.tw/rwd/zh/fund/T86?date=20261218&selectType=ALLBUT0999&response=json

# 上市融資融券（2026-12-18）
https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date=20261218&selectType=ALL&response=json

# 上櫃單日行情（2026-12-18）
https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date=2026%2F12%2F18&response=json

# 盤中即時行情（台積電 + 大盤指數 + 群聯）
https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_2330.tw|tse_t00.tw|otc_8299.tw&json=1&delay=0
```

---

## 二、實戰串接必踩的 5 個地雷

### 1. MIS 的 `z`（最新成交價）多半是 `"-"`
- `msgArray` 的主要欄位：
  - `trade`：最近一筆成交（`z` 價、`t` 時間），**成交價從這裡取**
  - `o` / `h` / `l`：當日開 / 高 / 低
  - `v`：累計成交**張**數
  - `y`：昨收（除權息當天為參考價）
  - `d` / `t`：快照日期與時間；`tlong` 收盤後會跳到 14:30，不使用
- **地雷**：頂層的 `z` 常是 `"-"`。本專案改取 `trade.z`，**不用買賣中價**（會畫出沒成交過的價格）。`ts=1` 是試撮，價格不算成交。
- **批次上限**：一次最多 50 檔。
- 來源有快取，同一份或較舊的快照會重複出現，要比時間與累計量後丟棄。

### 2. 限流與封鎖
- TWSE 是**突發式限流**：批次請求累積到一定量回 HTTP 428（也見過 429／403），整批封鎖數分鐘；也可能回 HTTP 200 但內容是 HTML 封鎖頁。**兩者都不是「沒資料」**，不得當成空回應寫入。
- **本專案做法**（`kstock.adapters.official`）：每個主機間隔 6 秒（每分鐘不超過 10 次）；大量回補遇限流退避 60／180／420 秒。2008 年起全量回補的估算時間見[回補操作說明](../../guides/backfill.md)（天數級，不是分鐘級）。
- **MIS 盤中輪詢**（`kstock.live`）：預設關閉（`KSTOCK_LIVE_SOURCE=mis` 才開）；基本間隔 15 秒、逾時 20 秒，失敗加倍到 60 秒、連續 10 次失敗停 5 分鐘；任 5 秒最多 2 次、每日最多 4,000 次、最多 100 檔。
- **使用範圍**：證交所使用條款禁止未經同意以自動程式下載。MIS 限家中成員登入後使用，不得公開或轉送外人；商用要改走已授權的開放資料或取得書面同意。
- 全市場即時串流免費官方端點負荷不了。券商 API（永豐 Shioaji、富邦 Fugle）是日後的選項：Shioaji 尚未實作；Fugle 目前只用於選配的 15 分K 歷史回補。

### 3. `MI_INDEX` 的 JSON 結構會隨年份變動
- 回傳的不是單一陣列，而是包在 `tables` 裡的多張報表（指數表、大盤統計、漲跌家數、每日收盤行情）；舊版則在頂層 `fields`／`data`。
- **切勿寫死 `tables[8]` 等固定索引**；依 `fields` 欄名定位（行情表第一欄是「證券代號」），欄位也依欄名找位置。

### 4. 數字格式與日期格式混雜
- 數字多為含千分位的字串（如 `"1,085.00"`），漲跌符號與數值分開（有時夾帶 HTML tag），空值是 `"--"`、`"---"` 或 `""`。缺值轉 null，**不得補 0**。
- OpenAPI 與部分 TPEx 端點用民國年（如 `1151223`）。**交易日一律取回應內的日期**，不用請求日或下載日。
- 張／股單位因端點而異：日行情與三大法人是股，融資融券是張（×1000 只在 adapter 層做）。

### 5. 盤後資料分段補齊
開高低收首次公告就是最終值，**成交量、金額、筆數不是**（第三方 2026-12-02～04 監測，本專案未重測）：

| 端點 | 首次出現 | 之後的變動 |
| :--- | :--- | :--- |
| `MI_INDEX`（上市） | 約 14:00，只含整股一般交易 | 約 14:45 加入零股與盤後定價；約 17:30 加入鉅額交易（最終） |
| `dailyQuotes`（上櫃） | 約 14:52，已含零股與盤後定價 | 約 17:46 加入鉅額交易（最終） |

三大法人約 15:00～16:00、融資融券約 20:30～21:30 上架（開工前的觀察值）。排程抓太早會拿到空資料。

---

## 三、資料管線分工（現行）

### 1. 歷史回補（一次性／補漏）
`uv run python -m kstock.backfill`：走 TWSE `rwd/zh/` 與 TPEx `www/zh-tw/`，以「日」為單位循序抓取，可中斷續跑。見[回補操作說明](../../guides/backfill.md)。

### 2. 每日排程（`kstock.daemon`，台北時間）

| 觸發 | 工作 | 內容 |
| :--- | :--- | :--- |
| 14:30 | `prices` | 上市櫃開高低收與指數；成交量先寫暫值 |
| 16:30 | `institutional` | 三大法人 |
| 18:00 | `prices_final` | 最終成交量、金額、筆數覆寫暫值 |
| 21:30 | `margin` | 融資融券 |
| 21:45 | `corporate` | 除權息、減資事件，重建復權因子 |
| 次一交易日 08:00 | `cross_check` | 重抓前一日價量、法人、融資券，官方有更正就覆寫 |
| 次一交易日 08:20 | `issued_shares` | 發行股數 |
| 週日 10:00 | `weekly_refresh` | 股票清單（ISIN）、下市清單、覆蓋率 |

### 3. 盤中即時更新（09:00～13:30）
正式 API 程序內的背景執行緒輪詢 MIS（08:59～13:35），經 SSE 推給看盤頁；盤中快照只附加到 `data/raw/mis/`，收盤後由 collector 合成 15 分K，與官方日 K 核對後入庫。分K 只供看盤，**不得用於回測或因子**。細節見[盤中行情流程](../../flows/intraday_live.md)。
