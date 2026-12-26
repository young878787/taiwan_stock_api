# TWSE／TPEx 端點清單

最後更新：2026-12-22（WP-A0 錄製）。欄位層級的對照與各年代版式見設計附錄 [trading_terminal_endpoints.md](../../../../docs/design/trading_terminal_endpoints.md)，錄製樣本在 `tests/fixtures/http/<source>/<endpoint>/`。端點升級時（實測 → 已驗證、候選 → 實測）同步更新本檔，並附上錄製檔路徑。為什麼歷史回補走官方，見 [ADR 0008](../../../../docs/decisions/0008-official-history-sources.md)。

`RWD` = `https://www.twse.com.tw/rwd/zh`，`TPEX` = `https://www.tpex.org.tw/www/zh-tw`。所有 rwd／TPEX 端點都加 `response=json`；`stat` 為 `OK`（TWSE）或 `ok`（TPEx）才有資料，TPEx 無資料時通常是 `stat=ok` 加空 `tables`。

## 一、已驗證（repo 內有程式與測試）

| 用途 | 端點與參數 | 回應 | 單位與備註 | 使用處 |
|---|---|---|---|---|
| 單檔月日K | `GET https://www.twse.com.tw/exchangeReport/STOCK_DAY?response=json&date=YYYYMM01&stockNo=2330` | `{stat, fields, data}`；`data` 每列對應 `fields`：日期、成交股數、成交金額、開盤價、最高價、最低價、收盤價、漲跌價差、成交筆數 | 日期為民國 `'112/08/28'`；成交股數為**股**；一次一個月；**只到 2010-01-04**（更早回「查詢日期小於99年1月4日」），不適合回補 | `kstock.adapters.twse.TWSEAdapter.get_daily_bars` |
| 一日全市場行情 | `GET {RWD}/afterTrading/MI_INDEX?date=YYYYMMDD&type=ALLBUT0999&response=json`；失敗時退回 `https://www.twse.com.tw/exchangeReport/MI_INDEX`（參數相同） | 新版：`tables[]`（2026-12-17 共 9 張：價格指數 3 張、報酬指數 3 張、大盤統計、漲跌家數、每日收盤行情）；挑 `fields[0]=="證券代號"` 的表；舊版：頂層 `fields`／`data` | 行情表 16 欄：證券代號、證券名稱、成交股數、成交筆數、成交金額、開盤價、最高價、最低價、收盤價、漲跌(+/-)、漲跌價差、最後揭示買價／買量／賣價／賣量、本益比。成交股數為**股**（`groups` 標「(元,股)」），最後揭示量為交易單位。notes 明載「含一般、零股、盤後定價、鉅額交易」（最終版）。**歷史起點 2004-02-11**；2026-12-17 有 1,401 列，混有 ETF、ETN、特別股（2881A）、TDR；**僅上市** | `kstock.universe.twse_whole_market.WholeMarketQuotes.fetch_day`、`kstock.universe_history` |
| 最新交易日全市場 | `GET https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL` | JSON 陣列，每筆 `{Date, Code, Name, TradeVolume, TradeValue, OpeningPrice, HighestPrice, LowestPrice, ClosingPrice, Change, Transaction}` | `Date` 為 7 碼民國 `'1150924'`；`TradeVolume` 為**股**；**只有最新一天**；第三方監測：當天 21:00 前常還沒換成當日，不適合當每日主來源 | `kstock.adapters.twse.normalize_daily_snapshot`、`kstock.pipeline.opendata` |
| 終止上市公司清單 | `GET https://www.twse.com.tw/company/suspendListingCsvAndHtml?lang=zh&startYear=&type=csv` | **Big5** CSV（含擴充字，解碼要用 `cp950`） | 民國年；權威下市日（含先停牌後下市者）；也含上市轉上櫃者（要剔除仍活躍的代碼） | `kstock.universe_history.fetch_terminated_list`、`parse_terminated_csv` |
| 上市發行股數 | `GET {RWD}/fund/MI_QFIIS?date=YYYYMMDD&selectType=ALLBUT0999&response=json` | `{stat, date, fields, data}`；依欄名取「證券代號」「發行股數」（2008 年 11 欄、2011 年起的樣本 12 欄） | 單位**股**。2008-01-02 可查；休市日 `stat=OK` 加空 `data`；尚未公布回「查詢日期大於可查詢最大日期」（2026-12-22 20:33 查當日仍未公布） | `kstock.adapters.twse.parse_mi_qfiis` |
| 上櫃發行股數 | `GET {TPEX}/afterTrading/dailyQuotes?date=YYYY/MM/DD&response=json` | 與每日收盤行情同一份回應，取「代號」「發行股數」（見第二節上櫃表） | 單位**股**；2007-04-23 起 | `kstock.adapters.tpex.parse_issued_shares` |
| 股票清單（標的主檔） | `GET https://isin.twse.com.tw/isin/C_public.jsp?strMode=2`（上市）、`4`（上櫃）、`5`（興櫃） | **cp950 HTML 表格**，7 欄：有價證券代號及名稱（以全形空白分隔）、ISIN Code、上市日、市場別、產業別、CFICode、備註；上市、上櫃頁以整列標題分段（股票、上市認購(售)權證、ETF…） | 只列現行標的（下市隔天就消失）；上市頁約 10 MB，多為權證；2026-12-25 扣掉權證 2,814 檔。上市日以正式公告為準，只供顯示 | `kstock.adapters.isin`、`kstock.instruments`；樣本 `tests/fixtures/http/twse/isin/` |

## 二、已實測（2026-12-21～22 實際打過並錄製樣本、尚無程式；寫好 adapter 後升到第一節）

歷史深度欄的「起點」是實測可查到資料的最早日期；「可查」是實測那天有資料，但沒有往前找邊界。

### 上市（TWSE）

| 用途 | 端點與參數 | 歷史深度 | 欄位與單位 | 對應 schema |
|---|---|---|---|---|
| 三大法人（個股） | `{RWD}/fund/T86?date=YYYYMMDD&selectType=ALLBUT0999` | **起點 2012-05-02**（更早回「查詢日期小於101年05月02日」） | 版式三種：2012-05-02 起 12 欄、2014-12-01 起 16 欄、2017-12-18 起 19 欄。19 欄版皆為**股**：外陸資買進／賣出／買賣超（不含外資自營商）、外資自營商 ×3、投信 ×3、自營商買賣超、自營商（自行買賣）×3、自營商（避險）×3、三大法人買賣超 | `foreign_*` = 外陸資（**不含外資自營商**，與庫內舊列口徑一致）；`dealer_*` = 自行買賣 + 避險。2026-08-26 與庫內 300 檔逐筆 0 差異 |
| 三大法人（2012-05 前） | `{RWD}/fund/TWT38U?date=`（外資）、`TWT44U`（投信）、`TWT43U`（自營商） | 2008-01-02 可查 | 各表：證券代號、證券名稱、買進股數、賣出股數、買賣超股數（TWT38U／TWT44U 第 1 欄為空白序號欄）；TWT43U 含權證（2008-01-02 有 2,132 列） | 三表以代號合併成一列；缺席代表當天該法人無交易，填 0 前先確認三表都抓到 |
| 融資融券 | `{RWD}/marginTrading/MI_MARGN?date=YYYYMMDD&selectType=ALL` | 2008-01-02 可查 | `tables[]`：「信用交易統計」與「融資融券彙總」16 欄（欄名重複，依位置）：代號、名稱、融資［買進、賣出、現金償還、前日餘額、今日餘額、次一營業日限額］、融券［買進、賣出、現券償還、前日餘額、今日餘額、次一營業日限額］、資券互抵、註記。單位**張**（交易單位） | `margin_balance`=位置 6、`margin_buy`=2、`margin_sell`=3、`short_balance`=12、`short_sell`=9、`short_cover`=8（融券買進），皆 ×1000。2026-08-26 與庫內 298 檔 0 差異 |
| 除權除息計算結果 | `{RWD}/exRight/TWT49U?startDate=YYYYMMDD&endDate=YYYYMMDD` | 可一次查一年（2008 年 609 筆）；CDN 無快取時可能超過 60 秒才回應（2026-12-22 實測），逾時應重試；notes：股利資料 2003-05-05 起 | 2025 年起 15 欄（2008 年 17 欄，多「權值」「息值」且為 JSON 數字）：資料日期（民國「115年12月01日」）、股票代號、股票名稱、除權息前收盤價、除權息參考價、權值+息值、權/息、漲停價格、跌停價格、開盤競價基準、減除股利參考價、詳細資料（`代號,YYYYMMDD`，可再查 `exRight/TWT49UDetail`）、最近一次申報季別、每股淨值、每股盈餘 | 復權事件（D3）：`prev_close`、`ref_price`；不含減資（見下） |
| 含息報酬指數 | `{RWD}/TAIEX/MFI94U?date=YYYYMM01` | **起點 2003-01-02**（更早回「查詢日期小於92年1月」） | 按月；2 欄：日期（民國 `' 92/01/02'`，前有空白）、發行量加權股價報酬指數 | 回測基準（AGENTS） |
| 加權指數 OHLC | `{RWD}/TAIEX/MI_5MINS_HIST?date=YYYYMM01` | 2008-01 可查 | 按月；日期、開盤指數、最高指數、最低指數、收盤指數 | 指數日K |
| 鉅額交易明細 | `{RWD}/block/BFIAUU?date=YYYYMMDD`（`selectType=S` 單一證券、`M` 股票組合） | 未找邊界（2026-12-17、12-21 可查） | **尚未公告時回 `stat=OK` 加空 `data`**，要檢查列數；第三方：約 17:08～17:14 公布 | `prices_final` 的「已公布」防護（D10） |
| 休市日 | `{RWD}/holidaySchedule/holidaySchedule?date=YYYY0101` | 2025、2026、2027 可查 | 日期（ISO）、名稱、說明。**不帶 `date` 回傳次一年度**；清單混有交易日（「開始交易日」「最後交易日」） | `calendar` |
| 減資 | `{RWD}/reducation/TWTAUU?startDate=&endDate=` | **2011-01-01 起** | 恢復買賣日期、股票代號、停止買賣前收盤價格、恢復買賣參考價…、減資原因 | `adj_event` |
| 股價升降幅度（恢復買賣日的平盤基準） | `{RWD}/variation/TWT84U?date=YYYYMMDD&selectType=ALL` | 2008-02 可查（2026-12-25 實測） | 證券代號、證券名稱、本日漲停價、**前日收盤價**、本日跌停價、最近成交日、可否零股交易；含權證，約 2,500～5,100 列。恢復買賣日的「前日收盤價」是官方算好的平盤基準（2357 於 2010-06-24 為 225.00，停牌前收盤 50.40），可補減資表起點以前的調整 | `adj_event`（`backfill --repair-events`） |
| 變更面額 | `{RWD}/change/TWTB8U?startDate=&endDate=` | 最早一筆 2020-08-17 | 同上（無減資原因） | `adj_event` |
| ETF 分割／反分割 | `{RWD}/split/TWTCAU?startDate=&endDate=` | 最早一筆 2024-12-11 | 恢復買賣日期、ETF代號、分割(反分割)、前收、參考價 | `adj_event` |

### 上櫃（TPEx 新版網站，免金鑰）

| 用途 | 端點與參數 | 歷史深度 | 欄位與單位 | 對應 schema |
|---|---|---|---|---|
| 每日收盤行情 | `{TPEX}/afterTrading/dailyQuotes?date=YYYY/MM/DD` | **起點 2007-04-23**（更早 `stat=ok` 但表為空） | 表「上櫃股票行情」，早期另有「管理股票」表，**要合併**。2026 年 19 欄：代號、名稱、收盤、漲跌、開盤、最高、最低、均價、成交股數、成交金額(元)、成交筆數、最後買價、最後買量(張數)、最後賣價、最後賣量(張數)、發行股數、次日參考價、次日漲停價、次日跌停價。2007 年 17 欄（沒有最後買量／賣量）。成交股數為**股** | 依欄名解析，兩種版式都接。恢復買賣日的 收盤−漲跌＝官方平盤基準（除權息日的漲跌欄是文字）。2026-12-17 有 13,771 列，**含權證**，依 instrument 篩選 |
| 三大法人（個股） | `{TPEX}/insti/dailyTrade?type=Daily&sect=EW&date=YYYY/MM/DD` | **起點 2014-12-01**（2014-11-28 以前表為空；2008～2014-11 庫內是舊資料商停用前補的列，官方補不回來） | 版式兩種：2014-12-01～2018-01-12 為 16 欄（欄名唯一），**2018-01-15 起** 24 欄。24 欄版皆為**股**，**欄名重複**、沒有 `groups`，依位置分 7 組 ×（買進、賣出、買賣超）：外資及陸資（不含外資自營商）、外資自營商、外資及陸資合計、投信、自營商（自行買賣）、自營商（避險）、自營商合計，最後一欄為三大法人合計 | `foreign_*`=第 1 組；`investment_trust_*`=第 4 組；`dealer_*`=第 7 組。解析後自我檢查：第 3 組 = 第 1 + 2 組、合計欄 = 外資 + 投信 + 自營商買賣超（2026-12-17 樣本成立） |
| 融資融券 | `{TPEX}/margin/balance?date=YYYY/MM/DD` | 2008-01-02 可查 | 20 欄，單位**張**：代號、名稱、前資餘額(張)、資買、資賣、現償、資餘額、資屬證金、資使用率(%)、資限額、前券餘額(張)、券賣、券買、券償、券餘額、券屬證金、券使用率(%)、券限額、資券相抵(張)、備註；另有 `summary` 合計列 | ×1000 |
| 除權除息計算結果 | `{TPEX}/bulletin/exDailyQ?startDate=YYYY/MM/DD&endDate=YYYY/MM/DD` | 可一次查一年（2008 年 396 筆） | 2025 年起 21 欄（2008 年 22 欄，多「員工紅利轉增資」）：除權息日期（民國 `115/12/01`）、代號、名稱（尾端補空白）、除權息前收盤價、除權息參考價、權值、息值、權值+息值、權/息、漲停價、跌停價、開始交易基準價、減除股利參考價、現金股利、每仟股無償配股、現金增資股數、現金增資認購價、公開承銷股數、員工認購股數、原股東認購股數、按持股比例仟股認購 | 復權事件 |
| 減資 | `{TPEX}/bulletin/revivt?startDate=&endDate=` | 2013-01 起 | 恢復買賣日期（7 碼民國）、股票代號、最後交易日之收盤價格、減資恢復買賣開始日參考價格、減資原因 | `adj_event` |
| 變更面額 | `{TPEX}/bulletin/pvChgRslt?startDate=&endDate=` | 最早一筆 2025-03-31 | 恢復買賣日期、證券代號、最後交易日之收盤價格、恢復買賣開始參考價 | `adj_event` |
| ETF 分割／反分割 | `{TPEX}/bulletin/etfSplitRslt`、`etfRvsRslt`（參數同上） | 2008～2026 查無資料（只確認欄名） | 同變更面額 | `adj_event` |
| 終止上櫃 | `{TPEX}/company/deListed?date=YYYY` | 2008 可查（34 筆） | 預設只回 10 筆；加 `paging-table=0&paging-size=500&paging-offset=0&paging-order=0&paging-dir=asc` 取全部，回應改為頂層 `{data,totalCount}` | 下市日 |
| 鉅額交易（OpenAPI） | `https://www.tpex.org.tw/openapi/v1/tpex_daily_qutoes_block`（官方拼字） | 只有最新一天 | `Code`、`TradePrice`、`NumberOfSharesTraded`（股） | — |
| 櫃買指數 | `{TPEX}/indexInfo/inx?date=YYYY/MM/01` | 2008-01 可查 | 按月；日期、開市、最高、最低、收市 | 指數日K |
| 每日收盤（OpenAPI） | `https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes` | 只有最新一天 | 2026-12-21 實測**免金鑰**可用（2026-09-11 紀錄為需 apikey，已過時）；`Date` 為 7 碼民國 | 備援 |

### 公開資訊觀測站

| 用途 | 端點與參數 | 歷史深度 | 備註 |
|---|---|---|---|
| 全市場重大訊息（依日期） | `GET https://mopsov.twse.com.tw/mops/web/ajax_t51sb10?encodeURIComponent=1&firstin=true&id=&key=&TYPEK=&Stp=4&go=false&COMPANY_ID=&r1=1&KIND=L&CODE=&keyWord=&year=<民國年>&month1=<月>&begin_day=<日>&end_day=<日>` | 2001、2008、2024 年都查得到 | HTML，不是 JSON；`KIND=L` 上市、`O` 上櫃；結果分頁：**加 `PCount=100` 與 `pagenum=N`，抓到列數 < `PCount` 為止**（2026-12-22 實測）；每筆有「詳細資料」可再查全文（`ajax_t05st01`） |
| 月營收彙總報表（2008～2012） | `GET https://mopsov.twse.com.tw/nas/t21/{sii,otc}/t21sc03_<民國年>_<月>.html` | 2008-01 起 | HTML（cp950）；電子業在大類與細類各列一次；少數列漏 `</tr>`；單位**千元**；`kstock.adapters.monthly_revenue` |
| 月營收彙總報表（2013 起） | `GET https://mopsov.twse.com.tw/server-java/FileDownLoad?step=9&functionName=show_file2&filePath=/t21/{sii,otc}/&fileName=t21sc03_<民國年>_<月>.csv` | 2013-01 起 | CSV（UTF-8，14 欄）；單位**千元**；沒有資料的月份只有欄名；**歷史報表會拿掉後來下市的公司，也沒有各公司公告日**（2026-12-26 實測）；限流時回 HTTP 200 的 HTML 頁、開頭帶 BOM；同上 |
| 當日上市重大訊息 | `GET https://openapi.twse.com.tw/v1/opendata/t187ap04_L` | 只有當日 | JSON：出表日期、發言日期、發言時間、公司代號、公司名稱、`主旨 `（**欄名尾端有空白**）、符合條款、事實發生日、說明 |

## 三、候選（尚未實測；路徑與欄位僅供起點）

| 用途 | 候選端點 | 待確認 |
|---|---|---|
| 上櫃當日公告（注意、處置） | `{TPEX}/bulletin/attention`、`{TPEX}/bulletin/disposal` | 參數 `startDate`、`endDate`、`type=all` 取自第三方程式 |
| 櫃買報酬指數 | 未知 | 未探勘 |

## 四、發布時點（第三方 2026-12-02～04 逐分鐘監測，本專案未重測）

| 端點 | 首次出現 | 之後的變動 |
|---|---|---|
| TWSE `MI_INDEX` | 13:51～14:00（只含整股一般交易） | 14:37～14:56 加入盤中零股、盤後定價、盤後零股；17:21～17:36 加入鉅額交易（最終）。**開高低收不變**；補量期間新舊版本交替回傳 |
| TWSE `BFIAUU` | 17:08～17:14 | 不變 |
| TPEx `dailyQuotes` | 14:52（已含零股與盤後定價） | 17:46 加入鉅額交易（唯一一次變動） |
| TPEx OpenAPI 每日收盤 | 約 16:00 | 18:00 再更新一次 |
| TWSE OpenAPI `STOCK_DAY_ALL` | 三天都到 21:00 還沒換成當日 | — |

來源：[FPI-TW/findb#832](https://github.com/FPI-TW/findb/issues/832)。

## 五、實測紀錄格式

每個端點實測後，在設計文件附錄（WP-A0）寫下：

```
端點：<URL 與參數>
實測日：YYYY-MM-DD（台北）    樣本交易日：YYYY-MM-DD
回應：HTTP <碼>，stat=<值>，列數=<N>
欄位對照：<官方欄名> → <schema 欄名>（單位）
發布時間：<最早可取得的時間>；之後是否更正、何時
歷史深度：<最早可查日期>；版式變化（欄數、缺值寫法）
錄製檔：tests/fixtures/http/<source>/<file>
異常：<休市回應、缺值樣式、限流觀察>
與既有資料比對：<抽樣日、檔數、差異數>
```
