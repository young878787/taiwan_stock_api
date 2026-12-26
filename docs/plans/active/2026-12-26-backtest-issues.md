# 新增月營收資料，處理下游回測問題單 ISS-0003～0006、0008，並擴充 kbt 用法

狀態：**已定案，尚未實作**（2026-12-26 建立並定案）。使用者 2026-12-26 確認：漲跌停模擬預設關閉；新功能同步到網頁；營收放進本計畫並最先做；這次只定計畫，不實作。分批停利與加碼不做，依使用者「禁止會不會更好」的提問評估後採用，理由見 1.8。
來源：`quant-agent-org/docs/issues/backtest/open/` 的 8 張問題單，回報時的 `kbt` 版本為 `62f8338`，與本計畫的基準 commit 相同。

## 0. 問題

### 0.1 盤點結果

| 問題單 | 現況（程式位置） | 處理 | 階段 |
|---|---|---|---|
| ISS-0008 營收 | 沒有資料表、沒有採集 | 新增月營收採集、回補與回測欄位 | **1** |
| ISS-0008 大盤、產業 | 大盤：`Panel.benchmark` 已有 TAIEX 含息，只是沒開放給策略，下游靠改寫 `StrategyData` 補上。產業：`instrument.industry` 有值，但只有現行分類 | 開放給策略 | 2 |
| ISS-0004 進出場共用的參數不能最佳化 | `cli/optimize.py` 的 `_unsearchable()` 直接拒絕；`strategy/convert.py` 的 `paths()` 其實已列出全部位置 | 一個參數可對應多個位置 | 2 |
| ISS-0006 漲跌停成交模擬 | `sim/core.py:198-271` 只看有沒有價格 | 做成選項，預設關閉。對市值前 100 影響很小，對全市場很大（0.3） | 3 |
| ISS-0005 保本等內建出場 | `blocks/evaluate.py` 的 `prepare()` 與 `strategy/loader.py` 的 `SETTINGS` 只接受「一個出場、一個參數」 | 先擴充成多參數，再加六種出場 | 4 |
| ISS-0003 依波動調整單檔資金 | `sim/core.py:230`：`target = worth / slots` | 新增 `weight()` 與單檔上限 | 5 |
| ISS-0001 分批停利、ISS-0002 加碼 | `_close()` 一次賣掉整筆；`sim/core.py:187` 的 `busy` 擋下已持有的股票 | **不做**，維持一檔一次買、一次賣（1.8） | — |
| ISS-0007 放空 | 引擎只做多；沒有借券費率資料 | 不排入（1.9） | — |

### 0.2 重現紀錄

- ISS-0004：進場與出場共用 `n` 的最小策略執行 `kbt optimize --params n`，結束碼 2，訊息為「同時用在多個方法（例如進場與出場），引擎一次只能改一處；要搜尋請拆成兩個參數」。
- ISS-0003、0005、0006：由程式碼確認，上表已列位置。

### 0.3 漲跌停影響試算

2026-12-26 以 `sim/core.py` 的暫存修改版試算，沒有改 repo。期間 2016-01-04～2026-12-24，資料版本 `2026-12-24+04d48faf`，次日開盤成交，滑價 10 bps，成本依成本表。「不模擬」一欄可用 `uv run kbt run breakout_top100 [--symbols …]` 重現；「模擬」一欄要等階段 3 完成才能用正式指令重現。

| 策略／宇宙 | 買在漲停開盤 | 年化：不模擬 → 模擬 | Sharpe | 最大回撤 |
|---|---|---|---|---|
| `breakout_top100`／top100 | 3／1,399 筆 | 13.62% → 13.30% | 0.70 → 0.69 | 40.9% → 41.2% |
| `institutional_top100`／top100 | 0／1,444 筆 | 2.95% → 2.95% | 0.27 → 0.27 | 32.3% → 32.3% |
| `breakout_top100`／liquid100 | 6／1,660 筆 | −3.25% → −3.46% | 0.05 → 0.04 | 76.6% → 77.4% |
| `breakout_top100`／all | 90／2,074 筆（4.3%） | 5.10% → 3.42% | 0.33 → 0.28 | 73.8% → 73.7% |

- 選項關閉時，修改版與原核心的權益曲線、交易明細逐位元相同。
- 漲跌停價由前收、復權因子與檔位推算。開盤價超出推算範圍的格數：top100 為 1／820,615，全市場為 29／7,281,647，推算方法可用。
- 只有兩個策略，不能推論所有策略。追漲型策略用在小型股時影響最大。
- 下游的題目以 top100 為宇宙，已淘汰的 L0001～L0007 不太可能只因這一項翻案；仍以 R4 重跑為準。

### 0.4 月營收來源調查

2026-12-26 對公開資訊觀測站的月營收彙總報表（`mopsov.twse.com.tw`）抽查：

| 所屬月份 | 能用的格式 | 位置 |
|---|---|---|
| 民國 97～101 年（2008～2012） | 只有 HTML（cp950） | `/nas/t21/{sii,otc}/t21sc03_<年>_<月>.html`，國內外公司在同一份 |
| 民國 102 年起（2013～） | CSV（UTF-8，14 欄，整數，單位千元） | `/server-java/FileDownLoad?step=9&functionName=show_file2&filePath=/t21/{sii,otc}/&fileName=t21sc03_<年>_<月>.csv`；115 年 11 月上市 1,093 家，與 HTML 的國內、國外兩份合計相同 |

**歷史報表會重新產生，並拿掉後來下市的公司。** 用庫內當月有官方行情的普通股核對：

| 所屬月份 | 有行情 | 沒有營收 | 其中現已下市 | 當時市值前 100 名缺幾檔 |
|---|---|---|---|---|
| 2008-01 | 1,246 | 22 | 21 | 0 |
| 2009-01 | 1,247 | 6 | 6 | 0 |
| 2011-01 | 1,325 | 72 | 70 | 11 |
| 2013-01 | 1,441 | 136 | 135 | 8 |
| 2017-06 | 1,638 | 114 | 114 | 5 |
| 2026-11 | 1,986 | 1 | 0 | 0 |

- 缺的包括 2311、2325、2888 這類被合併或轉為控股的大型股，不只是經營失敗的公司，所以對績效的影響方向不一定。
- 改用單一公司查詢也補不回來：以已下市的 1704 測試，回覆「不繼續公開發行」。
- **報表沒有各公司的公告日**，只有報表產生日（例：101 年 12 月那份是 104/06/25）。
- 2013-01 起因改用 IFRSs 變成合併營收，和之前不能直接相比。例：2330 的 2012-01 當時報 34,053,091 千元，2013-01 報表的「去年當月」是 34,606,486 千元。所以年增率一律用報表自己的「去年當月」欄。

## 1. 設計

### 1.1 共同原則

| 項目 | 內容 |
|---|---|
| 舊策略不變 | 新功能一律預設關閉。沒用到時，權益曲線與既有交易欄位必須與 `62f8338` 逐位元相同 |
| 先改裁判 | 先改 `contracts/tools/backtest_ref.py` 與黃金樣本，再改 `sim/core.py`；隨機市場比對要涵蓋每個新選項與其組合 |
| 網頁與 CLI 同一份引擎 | 契約（`strategy_spec`、`optimize_spec`、`backtest_result`、`backtest_trades`）只新增選填欄位，不升 `schema_version`；讀舊結果時缺欄位要能顯示 |
| 規則版本 | 階段 3 起每次改撮合就把 `RULES_VERSION` 加 1。設定雜湊會改變，網頁上的舊結果不會被當成同一次 |
| 結構上限 | `cli/` 已有 10 個程式檔，不新增檔案；漲跌停計算放新檔 `sim/limits.py`（`sim/` 目前 3 個） |
| 不連資料庫 | `kbt` 只讀 Parquet，新功能也一樣（ADR 0017） |

### 1.2 月營收（ISS-0008）

**採集**

| 項目 | 內容 |
|---|---|
| 資料表 | `monthly_revenue`，鍵為 `(symbol, date)`；`date` 是所屬月份的第一天 |
| 欄位 | `symbol`、`market`、`date`、`revenue_twd`、`last_month_twd`、`last_year_twd`（報表自己的上月、去年當月）、`industry`（報表所列產業）、`first_seen`（每日採集首次看到的日期；回補為空）、`source` |
| 單位 | 千元 → 元，只在 adapter 換算；營收可以是負數，不得當成錯誤 |
| 新增程式 | `adapters/monthly_revenue.py`、`ingest/revenue.py`、遷移 `0006_monthly_revenue.sql`；同步 `models/schema.py`、`DuckStore.register_views`、`kbt status` 的表清單 |
| 解析 | 依欄名取值。HTML 的電子業在大類與細類各列一次：數字相同就去重並保留細類，不同就報錯。「不適用」轉缺值；CSV 的上月營收為 0 時，也不拿來算月增率 |
| 回補 | `kstock.backfill --tables monthly_revenue`，2008-01 起，約 227 個月 × 2 市場＝454 次請求；依現行每次間隔 6 秒，至少 45 分鐘。沿用續跑與隔離機制，14:00～19:30 不執行 |
| 每日採集 | 新工作 `monthly_revenue`，交易日 20:30 抓上個月兩個市場。10 日以前只有部分公司是正常的，不告警；期限日之後，列數少於上個月的 0.95 倍才告警 |
| 更正 | 以新值覆寫，舊值留在 audit；`first_seen` 不變 |
| 已下市公司 | 重抓時報表少了某家公司，**不刪除**庫內舊列。從現在起自己累積的歷史就不會再有這個缺口，越早回補，缺得越少 |

**回測欄位**

| 欄位 | 內容 |
|---|---|
| `revenue` | 最近一個已公告月份的營收（元） |
| `revenue_yoy` | 當月 ÷ 報表的去年當月 − 1；去年當月 ≤ 0 時為 NaN |
| `revenue_mom` | 當月 ÷ 報表的上月 − 1；上月 ≤ 0 或不適用時為 NaN |
| `revenue_yoy_3m` | 近 3 個月合計 ÷ 報表的去年同期合計 − 1，減少農曆年錯位的影響；缺任一月為 NaN |

| 項目 | 內容 |
|---|---|
| 可得時點 | **次月 10 日，遇休市順延到下一個交易日，當日晚間**，所以最早次日開盤成交，不能選 `same_close` |
| 提早公告 | 一律不提前使用，否則 2027 年前後的訊號時點會不同 |
| 遲交 | `first_seen` 晚於期限日時，改用 `first_seen`；停機後補抓的列 `first_seen` 留空。歷史上的遲交查不到，列為限制 |
| 有效期間 | 用到下一個月的可得日為止；下個月沒有資料就變成 NaN，不沿用舊值 |
| 網頁 | 新增兩個積木：過濾「營收年增率達標」、排名「營收年增率」（單月或近 3 個月）；表單由積木目錄自動產生 |
| 報告限制 | 用到營收欄位時固定列出：可得日是法定期限；2013 年前後口徑不同；**名單內沒有營收的檔數與比例（逐年）**，並註明缺的多為後來下市的公司 |

沒有營收的股票為 NaN，條件不成立就不會買。2011～2026 年間的營收策略因此有倖存者偏差，報告必須讓讀者看到，不能只寫在手冊。

### 1.3 共用參數最佳化（ISS-0004）

| 項目 | 內容 |
|---|---|
| 契約 | `optimize_spec` 的 `space[]` 加選填 `also`：同一個值要一併寫入的其他位置。`path` 仍是主要位置，也是結果表的鍵 |
| 大小順序 | 新增選填 `ordered: [[path, path]]`，讓跨方法的 `ordered`（例如進場用 `fast`、出場用 `slow`）也能剔除順序相反的組合 |
| 搜尋 | `optimize/space.py` 的 `combine()` 同時改寫 `path` 與 `also`；`candidate()` 檢查 `ordered`；`also` 指到不存在、型別不同或重複的位置時回 422 |
| CLI | `axes()` 傳出全部位置，移除 `_unsearchable()` 的多位置拒絕與 `_split_order()` |
| 組合數 | 共用參數算一個維度，不會讓試驗數或折減後 Sharpe 的次數變多 |

### 1.4 大盤與產業（ISS-0008）

| 項目 | 內容 |
|---|---|
| `data.market` | TAIEX 含息收盤，形狀同 `data["close"]`、每一欄相同、唯讀。語意與下游補丁相同，現有策略不必改 |
| `data.industry` | 每檔一個產業名稱（長度＝股票數），新舊名稱以對照表合併，例如「金融保險」→「金融保險業」 |
| `ta` 新函式 | `group_mean(x, groups, members)`、`group_rank(x, groups, members)`：只和同產業、當天在名單內的股票比較 |
| 可得時點 | 大盤為當日收盤；產業標示「現行分類，非當時分類」 |
| 偏差處理 | 只要讀了 `data.industry`，報告就固定加一條限制：「產業是今天的分類，歷史期間有前視偏差」 |
| 查無產業 | 先用月營收報表所列的產業補，仍沒有就歸「未分類」，不猜。普通股 2,227 檔中，近 40 天沒有行情的有 232 檔，其中 79 檔不在 `instrument`；仍在交易的 1,995 檔都有分類。這 79 檔中，抽查的月報表已找到 64 檔 |

「電子工業」是舊的大類，無法對到現在的細分類，保留原名，不合併。

### 1.5 漲跌停成交模擬（ISS-0006）

| 項目 | 內容 |
|---|---|
| 開關 | `execution.price_limits`，預設 `false` |
| 漲跌停價 | 基準＝前收；除權息日＝前收 × 前日因子 ÷ 當日因子，取最近檔位。漲停向下、跌停向上取檔位。幅度讀 `price_limits.json` |
| 檔位表 | Python 端目前只有檔位「種類」的判定，沒有取檔位的函式。在 `price_limits.json` 加入有生效區間的檔位表，含 2027-07-05 起千元股改 1 元 |
| 買進 | 成交價 ≥ 漲停價 → 這次不買，不保留名額。隔天條件仍成立就會重新排隊；只在觸發當天為真的策略就錯過 |
| 賣出 | 成交價 ≤ 跌停價 → 順延到下一個成交時點，直到賣得掉；出場原因維持原本的 |
| 盤中停損 | 開盤就在跌停價、且已跌破停損線 → 當天視為賣不掉，轉成待賣 |
| 不判定 | ETF、上市前 5 日、前一交易日沒有成交、B10 歸零的跳動日：照舊成交，並列出筆數 |
| 統計 | 結果新增「漲停沒買到」「跌停延後賣出」的次數；`UNFILLED_DTYPE` 的布林改成原因代碼 |
| 文字 | 開啟時，`worker/notes.py`、報告與網頁的「未考慮漲跌停」改成實際規則；單量限制仍然保留 |

已知偏差：開盤在漲停、盤中打開的日子其實買得到，這裡一律當作買不到，屬於保守假設。日 K 沒有排隊量，無法更精確。

### 1.6 內建出場（ISS-0005）

一個出場可以有多個參數：第一個參數沿用出場名稱，其餘為「名稱_參數」。新增六種，都在**收盤判斷**，依成交時點賣出：

| 設定 | 附屬參數（預設） | 規則（對應下游 `track()`） |
|---|---|---|
| `breakeven = 0.10` | — | 曾漲過 10%，之後收盤跌回保本線就賣（`protect_at`） |
| `stale_exit = 60` | `stale_exit_gain`（0.05） | 抱滿 60 個交易日、最高漲幅仍不到 5%，收盤一回到保本線就賣（`stale_days`、`stale_gain`） |
| `profit_lock = 0.30` | `profit_lock_trail`（0.12） | 曾漲過 30%，之後收盤從最高價回落 12% 就賣（`lock_at`、`lock_trail`） |
| `atr_stop = 2.5` | `atr_stop_days`（20） | 收盤跌破「成本 − 2.5 × 訊號日 ATR」（`stop_atr`） |
| `atr_trail = 5.0` | `atr_trail_days`（20） | 收盤跌破「最高價 − 5 × 當日 ATR」（`trail_atr`） |
| `time_exit = 60` | `time_exit_gain`（0.0） | 抱滿 60 個交易日、獲利仍低於門檻就賣，不等解套（`time_stop`、`time_gain`） |

| 項目 | 內容 |
|---|---|
| 命名 | 刻意避開 `stale`、`time_stop`、`stop_atr`：下游策略已有同名的自訂參數，撞名會讓舊策略默默多出一個出場 |
| 保本線 | 賣掉後扣除實際買賣手續費、證交稅與滑價，剛好不賺不賠的價格；不再使用固定的 0.8% |
| 成本基準 | 含滑價的實際買價，與現有 `stop_loss` 相同 |
| 天數 | 與現有 `max_hold` 相同，停牌日也算 |
| 最高價 | 含當日高點，因為是收盤後才判斷；現有 `trailing_stop` 的「次日才計入」不變 |
| 同日多個成立 | 只記一個原因，順序：反向訊號 → 跌出排名 → `atr_stop` → `breakeven` → `profit_lock` → `atr_trail` → `stale_exit` → `time_exit` → `max_hold` |
| 再進場 | 依 `reentry`，與停損相同 |
| ATR | 真實區間的簡單平均，用含息復權價，與下游配方相同；在訊號階段算好矩陣再傳入核心，另提供 `ta.atr` |
| 契約 | `exits` 上限由 8 改為 12，同步 `optimize_spec` 的位置格式與網頁的 `MAX_BLOCKS` |
| 買進持有對照 | `worker/report.py` 改為一次清空全部出場設定，避免以後新增時漏關 |

`track()` 其餘選項的對應：`force` 寫在 `exit()`；`stop`（收盤判斷）改用 `stop_loss`，但後者是盤中判斷，結果會不同。

### 1.7 單檔資金權重（ISS-0003）

| 項目 | 內容 |
|---|---|
| 寫法 | 策略可選配 `weight(self, data)`，回傳相對倍數：1＝平均分配的一份，0.5＝半份。取訊號日的值 |
| 沒有值 | NaN 或 ≤ 0 → 不買，與 `rank` 相同 |
| 上限 | `config.toml` 最上層新增 `max_weight`：單檔買進金額占當時權益的上限。省略時不另設上限 |
| 總曝險 | 仍受現金限制，不會超過 100%；買進後因漲跌造成的偏離不再平衡 |
| 報告 | 列出實際最大單檔比重與平均持股比重 |

`weight` 要寫程式，網頁沒有對應的設定；`max_weight` 沒有 `weight` 就沒有作用，也只放在 `kbt`。

### 1.8 不做分批停利與加碼（ISS-0001、0002）

維持「一檔股票一次買進、一次全部賣出」，寫進 ADR 0019。

- **統計不是問題**：可以把第一次買進到最後一次賣出算成一筆，勝率與筆數仍有意義。
- **問題在記帳**：平均成本、停損與保本基準、最低手續費、整張取整、同一天多個條件的先後，都要在核心與參考實作各寫一次；交易明細、網頁圖表與下游也要跟著改。這是全部項目中改動最大的一項。
- **加碼在現行資金分配下幾乎不會發生**：資金平均分成 N 份，名額買滿後沒有多餘現金，要先把首筆縮小才有意義。
- **調參空間變大**：分批比例、次數、間距都是新參數，更容易過度配適；目前也沒有證據顯示這是下游策略失敗的原因。

替代做法：想保住獲利用 `profit_lock`、`breakeven`；想依把握程度或波動調整大小，用 `weight()` 在進場時一次決定。

策略類別裡出現 `add`、`scale_out`、`adjust_trade_position` 這類名稱時直接報錯並說明不支援，避免寫了卻默默沒有作用。之後若有具體策略證明需要，再另寫計畫。

### 1.9 不在範圍

- 放空：還沒找到借券費率來源，而且下游固定規則只做多。已查到的資料：證交所 `TWT93U` 的融券、借券餘額與限額，2008-01-03 可查；停券預告 `BFI84U` 只確認有目前名單。
- 季報、毛利率、每股盈餘等其他財報資料。
- 單量限制、處置股、全額交割股、當沖、分 K。
- `backtest/engine.py` 與 qlab。
- 修改 `quant-agent-org`；只在 2.3 列出它要配合的事。

## 2. 用法（完成後）

### 2.1 設定檔與指令

```toml
capital_twd = 3_000_000
max_positions = 10
max_weight = 0.15            # 階段 5：單檔最多占權益 15%

[execution]
price_limits = true          # 階段 3：模擬漲跌停；省略就是不模擬

[exits]                      # 階段 4：覆寫策略的設定，寫 false 停用
breakeven = 0.10
stale_exit = 60
stale_exit_gain = 0.05
```

| 指令 | 用途 | 階段 |
|---|---|---|
| `uv run python -m kstock.backfill --tables monthly_revenue --dry-run` | 列出營收回補計畫；拿掉 `--dry-run` 才執行，要先停 collector | 1 |
| `kbt fields` | 新增四個營收欄位與可得時點；之後再加大盤、產業、新的 `ta` 函式，以及全部出場設定與預設值 | 1、2、4 |
| `kbt status` | 列出營收涵蓋的月份 | 1 |
| `kbt optimize my_idea --params stale` | 進出場共用的參數可以搜尋 | 2 |
| `kbt run my_idea --price-limits on` | 臨時開關漲跌停模擬（`on`／`off`），`check`、`optimize` 也可用 | 3 |
| `kbt compare A B` | 漲跌停開關不同時，標示口徑不同 | 3 |
| `kbt run my_idea --set breakeven=0.10 --set stale_exit=60` | 覆寫新的出場設定 | 4 |
| `kbt optimize my_idea --params breakeven stale_exit_gain` | 出場設定與附屬參數都能搜尋（策略裡要寫成 `Float`／`Int`） | 4 |
| `kbt run my_idea --max-weight 0.15` | 臨時設定單檔上限 | 5 |

錯誤要說清楚：只寫附屬參數而沒寫主設定、寫了 `max_weight` 卻沒有 `weight()`、`weight()` 全部為 NaN，都直接報錯。

### 2.2 策略寫法

```python
class Example(Strategy):
    breakeven = Float(0.10, low=0.05, high=0.20, step=0.05)
    stale_exit = 60

    n = Int(20, low=10, high=60, step=10)               # 進出場共用，也能最佳化
    growth = Float(0.20, low=0.0, high=0.40, step=0.10)

    def entry(self, data):
        strong = data.market > ta.mean(data.market, 60)
        growing = data["revenue_yoy_3m"] > self.growth
        return strong & growing & (data["close"] > ta.highest(ta.lag(data["close"], 1), self.n))

    def exit(self, data):
        return data["close"] < ta.mean(data["close"], self.n)

    def rank(self, data):
        return data["revenue_yoy_3m"]

    def weight(self, data):                             # 波動大的買少一點
        risk = ta.atr(data["high"], data["low"], data["close"], 20) / data["close"]
        return np.clip(0.02 / risk, 0.25, 1.0)
```

### 2.3 下游換版時要做的事

更新 `[kbt] commit` 並重建快取；移除 `data.market` 補丁；更新 `lab/checks.py` 的名稱白名單與 `exit-and-risk` skill；確認 `lab/driver.py` 用到的內部屬性（`convert.Method`、`data._view`）仍可用；`lab/sandbox.py` 的行情快照要加入 `monthly_revenue`；ISS-0001、0002 改記「不修」並引用本計畫 1.8。`trades.csv` 既有欄名不改，`summarize()` 可以照舊讀。

## 3. 實作步驟

另開 worktree 進行，並設定 `KSTOCK_DATA_DIR=~/taiwan_stock_api/data`：正式服務直接執行主目錄的程式。每個階段各自可以合併，合併後下游就能換版。

0. 存基準：另外複製一份 `data/normalized` 當固定行情（新增營收表會改變資料版本），以 `62f8338` 跑 0.3 的四組與 `ema_cross`，保存 `result.json`、`trades.csv` 與執行時間 → `uv run kbt run <策略> --json`
1. **階段 1（月營收）**
   1. 錄製樣本：97、101、102、115 年各一個月，上市與上櫃都要，另錄尚無資料的月份 → `tests/fixtures/http/`
   2. 資料表、遷移、adapter、寫入與閘門 → `uv run pytest tests/adapters tests/ingest tests/storage`
   3. 回補單位與每日工作（先改 `contracts/jobs.json`）→ `uv run pytest tests/daemon tests/ingest`、`uv run python -m kstock.backfill --tables monthly_revenue --dry-run`
   4. 正式回補：停 collector、備份、回補、核對覆蓋率（R1）。**執行前先取得使用者同意**
   5. 回測欄位、兩個積木、報告限制、`kbt fields`／`status` → `uv run pytest tests/backtest`；ADR 0018 記錄來源、可得日與倖存者偏差
2. **階段 2（不動撮合）**
   1. 共用參數最佳化：契約 → `space.py` → CLI → `uv run pytest tests/backtest/optimize tests/backtest/cli`
   2. `data.market`、`data.industry`、`ta.group_*` → `uv run pytest tests/backtest/strategy tests/backtest/cli`
3. **階段 3（漲跌停）**：檔位表契約 → 參考實作與黃金樣本 → `sim/limits.py`、核心 → 統計、限制文字、CLI、網頁開關 → `uv run pytest tests/backtest tests/contracts`；ADR 0019 取代 ADR 0016 第 4 條的「不模擬漲跌停」，並記錄不做分批與加碼
4. **階段 4（內建出場）**：出場設定支援多參數（先不加新出場，全部測試須維持原樣）→ 參考實作 → 六種出場 → 契約、報告、網頁表單與原因名稱 → `uv run pytest tests/backtest tests/contracts`
5. **階段 5（權重）**：參考實作 → 核心、`weight()`、`max_weight`、不支援分批與加碼的錯誤訊息 → `uv run pytest tests/backtest`
6. 每階段同步文件：`docs/guides/backtest_cli.md`、`docs/guides/backfill.md`、`docs/flows/`、設計文件與端點附錄、`contracts/README.md`、`ARCHITECTURE.md`、`AGENTS.md`、skill `twse-api` 的端點清單；重產 `strategy_blocks.json`、OpenAPI 與前端型別 → `uv run pytest tests/docs tests/contracts`

## 4. 驗收計畫

### 4.1 自動化（離線）

| 項目 | 指令 | 通過標準 | 失敗時 |
|---|---|---|---|
| V1 營收解析與寫入 | `uv run pytest tests/adapters tests/ingest tests/storage -k revenue` | HTML 與 CSV 兩種格式、電子業重複列、負營收、「不適用」、尚無資料的月份、欄名改變要報錯、封鎖頁要退避；重跑兩次列數不變；報表少了公司時舊列還在 | 修程式 |
| V2 營收可得日 | `uv run pytest tests/backtest -k revenue` | 10 日當天收盤看不到、當日晚間的訊號看得到；10 日休市順延；遲交延後；下個月缺資料變 NaN；選 `same_close` 被拒絕；報告列出缺漏比例 | 修程式 |
| V3 核心＝參考實作 | `uv run pytest tests/backtest/portfolio tests/contracts/test_backtest_ref.py` | 0 failed；隨機市場涵蓋每個新選項，以及漲跌停＋停損、漲跌停＋保本、權重＋漲跌停的組合 | 修程式，不放寬容許誤差 |
| V4 共用參數 | `uv run pytest tests/backtest/optimize` | 每一組的指標與 `kbt run --set` 相同；跨方法順序相反的組合不執行 | 修程式 |
| V5 漲跌停 | `uv run pytest tests/backtest -k limit` | 人工樣本：漲停開盤不買、跌停開盤順延、連續跌停、除權息日、7%／10% 切換日、上市前 5 日、ETF 不判定；省略設定時為關閉 | 修程式 |
| V6 內建出場＝`track()` | `uv run pytest tests/backtest -k track` | 滑價 0、`reentry = "immediate"`、名額與資金足夠時，六種出場的進出日與價格逐筆相同。測試內的 `track()` 只改兩處：保本成本率用實際費率、天數含停牌日 | 逐筆找出差異；不得再加第三處修改 |
| V7 權重 | `uv run pytest tests/backtest -k weight` | 全為 1 時與沒寫逐位元相同；買進金額不超過 `max_weight`；現金不為負；寫了 `add` 或 `scale_out` 會報錯 | 修程式 |
| V8 偷看未來 | `uv run pytest tests/backtest -k "truncat or guard"` | 營收欄位、`weight`、`data.market`、ATR 都經過截斷檢查；故意寫的偷看策略會被拒絕 | 修程式 |
| V9 檢查會咬人 | 暫時把營收可得日提前到次月 1 日、漲停判斷改成永遠可買、保本線改用未扣稅價格，各跑一次後還原 | 三次都 FAIL；還原後 PASS，`git diff` 沒有暫時修改 | 修測試 |
| V10 全套 | `hard-boundaries.md` 的 lint 全套、`uv run pytest`、`pnpm -C web lint && pnpm -C web test && pnpm -C web build` | 0 failed、0 違規 | 修到通過，不放寬規則 |

### 4.2 真實環境

| 項目 | 操作 | 通過標準 | 失敗時 |
|---|---|---|---|
| R1 營收覆蓋率 | 回補後逐月比對「有官方行情的普通股」與「有營收」 | 2008-01～2026-11 每個月都有資料；0.4 六個月份的缺漏數相符，差異要逐檔說明；重算的年增率與報表的增減百分比相符 | 停下回報 |
| R2 舊策略不變 | 每階段用步驟 0 的固定行情重跑五組 | 權益曲線與 `trades.csv` 既有欄位逐位元相同 | 停下回報 |
| R3 漲跌停 | 0.3 的四組加上 `--price-limits on` | 與 0.3 的「模擬」欄相符；有差異要逐筆說明 | 停下回報 |
| R4 下游策略 | 使用 `track()` 的 4 支下游策略，以新設定改寫後與原版比較 | 差異都能歸因於滑價基準、保本線、停牌日或名額 | 停下回報 |
| R5 速度 | 步驟 0 的五組，加一次 100 組的最佳化 | 新功能關閉時，時間增加不超過 10% | 先查原因再合併 |

### 4.3 人工（使用者判斷）

| 項目 | 做法 | 通過標準 |
|---|---|---|
| H1 報告可讀性 | 附上使用營收、開啟漲跌停、使用保本的報告各一份 | 使用者接受文字與欄位 |
| H2 網頁 | 附上表單（營收積木、漲跌停開關、新出場）與結果頁截圖 | 使用者接受 |

### 4.4 不在本次範圍

- 新出場能不能提高績效：這裡只驗證算得對，策略好壞由下游依固定規則判斷。
- 產業歷史分類、歷史營收實際公告日的正確性：沒有歷史資料可以比對。

## 5. 風險與假設

- **營收歷史缺已下市公司，補不回來**：2011～2026 年的營收回測只能當參考，不能單獨當作採用策略的依據。
- **營收報表隨時會再重新產生**：越晚回補，缺的公司越多，所以階段 1 先做。
- 可得日採用法定期限，比多數公司的實際公告晚，會低估「公告後立即反應」的效果；這是為了避免偷看未來。
- 官方可能限流或改版：沿用現行退避、隔離與現場檔機制，不提高請求頻率。
- **階段 4 的附屬參數**會改到 `SETTINGS`、`paths()`、`--set` 與錯誤位置對應，所以先做一次不加功能的整理，並確認結果不變。
- **開啟新功能會增加調參空間**：六種出場同時最佳化很容易過度配適，一次最多 6 個參數的上限不變。
- 漲跌停只看成交價是否等於漲跌停價，沒有排隊資訊；開啟後仍可能高估小型股。
- 假設舊策略沒有名為 `weight` 的輔助方法，也沒有與新設定同名的參數。已查過本 repo 與下游策略的參數宣告，沒有撞名；輔助方法在階段 5 動工前再查一次。

## 6. 決定紀錄（2026-12-26）

| 項目 | 決定 | 來源 |
|---|---|---|
| D1 漲跌停模擬 | 預設關閉 | 使用者 |
| D2 網頁 | 營收積木、漲跌停開關、新出場都同步；`weight` 要寫程式，只在 `kbt` | 使用者（同步）；範圍為本計畫訂定 |
| D3 分批停利與加碼 | 不做，維持一次買、一次賣 | 使用者提問，評估後採用（1.8） |
| D4 營收 | 放進本計畫，排第一 | 使用者 |
| D5 放空 | 不排入 | 本計畫建議，使用者未反對 |

## 7. 實作結果

（尚未實作）
