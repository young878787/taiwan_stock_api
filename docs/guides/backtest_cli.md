# 命令列回測 kbt 使用手冊

策略寫成 Python 檔，股票、期間與成本寫在 `config.toml`，用法類似 Freqtrade。計算和網頁回測是同一份引擎；只讀本機的行情檔，不需要登入、網頁或資料庫連線。設計理由見 [ADR 0017](../decisions/0017-backtest-cli.md)，流程圖見 [flows J](../flows/backtest_run.md)。

指令都在專案根目錄執行，以 `uv run kbt …` 開頭；`uv run python -m kstock.backtest …` 等效。

## 1. 三分鐘上手

```bash
uv sync --all-groups        # 第一次使用，或更新程式後
uv run kbt status           # 確認讀得到行情
uv run kbt new my_idea      # 建立 strategy/my_idea/，馬上能跑
uv run kbt run my_idea      # 回測，結果存到 data/backtests/
```

接著改 `strategy/my_idea/` 的兩個檔案，再跑一次，比較前後差別：

```bash
uv run kbt run my_idea --set fast=5     # 臨時改參數，不動檔案
uv run kbt history my_idea              # 歷史結果，新到舊
uv run kbt compare last 20261225-2101   # 編號打開頭幾碼就好，last 是最近一次
```

想測市值前 100 名而不是單一股票，用另一個範本：`uv run kbt new my_portfolio --template portfolio`。

`strategy/` 另有三個範例：`ema_cross`（指定股票）、`breakout_top100`（突破加停損）、`institutional_top100`（法人買超排名）。範例只示範寫法，不是投資建議。

> 在專案主目錄執行不必設定行情位置。在 worktree 或其他沒有行情的地方執行時，先設定：`export KSTOCK_DATA_DIR=~/taiwan_stock_api/data`。結果也會存到那裡的 `backtests/`。

### 從想法到決定採用

| 步驟 | 指令 | 看什麼 |
|---|---|---|
| 1 建立並改寫策略 | `kbt new my_idea`、`kbt fields` | 要用的資料何時可得 |
| 2 檢查 | `kbt check my_idea` | 有沒有偷看未來，用到的欄位對不對 |
| 3 回測 | `kbt run my_idea` | 超額、最大回撤、逐年表 |
| 4 換股票範圍 | `kbt run my_idea --symbols top100` | 優勢是不是只來自自己挑的股票 |
| 5 提高成本 | `kbt run my_idea --slippage-bps 30` | 成本變高還剩多少超額 |
| 6 最佳化 | `kbt optimize my_idea` | 只看樣本外績效與 ✗ |
| 7 比較 | `kbt compare last <編號>` | 口徑相同時才能比 |

第 3 步就輸給大盤的策略，通常不值得進到第 6 步：最佳化只會找出最幸運的一組。

## 2. `config.toml`

除了 `symbols`，每一欄都可以省略。寫錯欄位名稱會直接報錯，不會默默忽略。

| 欄位 | 預設 | 說明 |
|---|---|---|
| `capital_twd` | 1,000,000 | 期初資金（元），寫在檔案最上面 |
| `max_positions` | 1 | 最多同時持有幾檔，資金平均分成這麼多份；寫在檔案最上面。測多檔時記得改大；只測一檔時維持 1，否則只用到一部分資金 |
| `max_weight` | 不設上限 | 單檔買進金額最多占權益多少，`0.15` 是 15%；寫在檔案最上面。策略要有 `weight`，見第 3 節 |
| `[stocks]` `symbols` | 必填 | 見下表 |
| `[period]` `start`、`end` | 2013-01-01、資料的最後一天 | `start = 2016-01-04`，加不加引號都可以 |
| `[execution]` `price` | `next_open` | `next_open` 次日開盤、`next_close` 次日收盤、`same_close` 當日收盤（盤後定價，只能用價格與市值） |
| `[execution]` `lot` | 1 | 交易單位：1 股，或 1000（整張） |
| `[execution]` `slippage_bps` | 0 | 單邊滑價，10 = 0.1% |
| `[execution]` `price_limits` | `false` | `true` 時模擬漲停買不到、跌停賣不掉，見第 6 節 |
| `[cost]` `commission_discount` | 1.0 | 手續費折數，六折寫 0.6。證交稅依股票類別與日期自動查表 |
| `[cost]` `min_commission_twd` | 20 | 每筆最低手續費（元） |
| `[params]` | 策略的預設值 | 覆寫 `strategy.py` 裡的參數 |
| `[exits]` | 策略的設定 | 覆寫第 4 節的出場設定與 `reentry`；寫 `false` 停用 |
| `[optimize]` | 見第 7 節 | 只有 `kbt optimize` 會用 |

`symbols` 的四種寫法，換寫法不必改策略：

| 寫法 | 意思 |
|---|---|
| `["2330", "2317"]` | 自己指定股票或 ETF，最多 50 檔 |
| `"top100"` | 市值前 100 名企業，數字可改 |
| `"liquid100"` | 近 20 日平均成交金額前 100 名，數字可改；不能搭配 `same_close` |
| `"all"` | 全部上市櫃普通股 |

- `"top100"` 是**當時**的前 100 名，不是今天的名單，所以期間內買得到的會超過 100 檔。跌出名單後不再新買；想要跌出名次就賣，用 `rank_out` 搭配 `rank`。
- 自己指定的股票含**選股偏差**：現在想得到的，多半是已經漲上來的。要評估策略本身，用 `--symbols top100` 再跑一次。

覆寫順序：**指令選項 ＞ `config.toml` ＞ `strategy.py` 的預設值**。同一個策略可以有多份設定：`uv run kbt run my_idea --config 另一份.toml`。

## 3. 寫第一個策略

一個檔案一個 `Strategy` 子類別。只有 `entry` 必寫：

```python
from kstock.backtest.strategy import Float, Int, Strategy, ta


class Breakout(Strategy):
    timeframe = "1d"                                # 1d／1w／1mo
    stop_loss = 0.10                                # 跌 10% 停損，寫正數

    entry_n = Int(20, low=10, high=60, step=10)     # 預設值；範圍與間隔供最佳化使用
    surge = Float(1.2, low=1.0, high=2.0, step=0.25)
    exit_n = Int(10, low=5, high=30, step=5)

    def entry(self, data):
        close, volume = data["close"], data["volume"]
        breakout = close > ta.highest(ta.lag(close, 1), self.entry_n)
        return breakout & (volume > self.surge * ta.mean(volume, 20))

    def exit(self, data):
        close = data["close"]
        return close < ta.lowest(ta.lag(close, 1), self.exit_n)

    def rank(self, data):                           # 名額不足時先買分數高的
        return data["close"] / ta.lag(data["close"], 60)
```

| 方法 | 回傳 | 省略時 |
|---|---|---|
| `entry(data)` | 布林矩陣：條件成立中 | 必寫 |
| `exit(data)` | 布林矩陣：成立就賣 | 進場條件不再成立就賣 |
| `rank(data)` | 數字矩陣：越大越先買 | 名額不足時依代碼由小到大買，會偏向代碼小的股票；報告會提醒 |
| `weight(data)` | 倍數矩陣：1 是平均分配的一份，0.5 是半份 | 每檔平均分配 |

要知道的規則：

- **`data["close"]` 是「日期 × 股票」的矩陣**，一次算完全部股票。條件用 `&`、`|`、`~` 組合，每個條件加括號；不要逐檔寫迴圈，會很慢。
- **`entry` 是「條件成立中」，不是只有觸發那天**。有名額時，條件還成立就會買。只想在觸發當天買，就只讓那天為真，並自己寫 `exit`。
- 停損、停利等內建出場（`rank_out` 除外）賣出後，要等進場條件消失過才會再買同一檔；`reentry = "immediate"` 可改成條件還在就能再買。
- `timeframe` 是週、月時，只有 `entry` 看週、月 K；`exit`、`rank` 與 `weight` 拿到日線，在該週期最後一個交易日評估。
- 參數有大小關係時寫 `ordered = [("fast", "slow")]`，順序相反的組合不會執行。
- 參數有三種：`Int`、`Float`、`Choice("mean", ["mean", "ema"])`。停損等設定也可以寫成 `Float(...)`，就能一起最佳化。
- 不要在 `self` 上存資料，每次計算都是新的物件。

改完先檢查，不必等回測：`uv run kbt check my_idea`。

### 調整每檔買多少

```python
def weight(self, data):                              # 波動大的買少一點
    risk = ta.atr(data["high"], data["low"], data["close"], 20) / data["close"]
    return np.clip(0.02 / risk, 0.25, 1.0)           # 檔案開頭要 import numpy as np
```

- 買進金額 ＝ 權益 ÷ `max_positions` × 訊號日的倍數，再受 `max_weight` 與手上現金限制。
- NaN 或 ≤ 0 不買，名額讓給下一檔。期間內沒有任何一格大於 0 會直接報錯。
- **倍數都小於 1 時，資金用不滿**，報酬與回撤會一起變小。報告的「平均持股比重」看得出來，和沒寫 `weight` 的結果比較時要一起看。
- 只在買進時決定一次，之後不再平衡。漲很多的股票會超過 `max_weight`，看報告的「單檔最高占權益」。
- 不能分批買賣：寫了 `add`、`scale_out`、`adjust_trade_position` 會直接報錯。想保住獲利用第 4 節的 `profit_lock`、`breakeven`。

## 4. 欄位、出場設定與 ta 速查

```bash
uv run kbt fields
```

列出全部資料欄位、何時可得、最早可用的成交時點，全部出場設定與預設值，以及 `ta` 的函式。這裡只說明用法，數值範圍以指令輸出為準。

成交量 18:00、法人 16:30、融資券 21:30 才公布，用到它們就不能選 `same_close`。用了哪些欄位由程式自動記錄，不必宣告。

### 出場設定

寫在策略類別裡，或在 `config.toml` 的 `[exits]`、`--set` 覆寫。沒寫就不用；可以同時用好幾種，任一成立就賣出全部。

```python
class Example(Strategy):
    breakeven = Float(0.10, low=0.05, high=0.20, step=0.05)   # 寫成 Float／Int 就能一起最佳化
    stale_exit = 60
    stale_exit_gain = 0.08                                    # 附屬參數；省略時用預設值
```

| 設定 | 什麼時候賣 | 判斷時點 |
|---|---|---|
| `stop_loss`、`take_profit` | 跌、漲到這個幅度 | 盤中，碰到就成交 |
| `trailing_stop` | 從最高價回落這個幅度；當天的新高次日才計入 | 盤中，碰到就成交 |
| `breakeven = 0.10` | 曾漲過 10%，之後收盤跌回保本線 | 收盤 |
| `profit_lock = 0.30`、`profit_lock_trail`（0.12） | 曾漲過 30%，之後收盤從最高價回落 12% | 收盤 |
| `atr_stop = 2.5`、`atr_stop_days`（20） | 收盤跌破「成本 − 2.5 × 訊號日的 ATR」 | 收盤 |
| `atr_trail = 5.0`、`atr_trail_days`（20） | 收盤跌破「最高價 − 5 × 當日的 ATR」 | 收盤 |
| `stale_exit = 60`、`stale_exit_gain`（0.05） | 抱滿 60 個交易日、最高漲幅仍不到 5%，收盤一回到保本線 | 收盤 |
| `time_exit = 60`、`time_exit_gain`（0.0） | 抱滿 60 個交易日、獲利仍低於門檻，不等解套 | 收盤 |
| `max_hold = 60` | 抱滿 60 個交易日 | 收盤 |
| `rank_out = 30` | 跌出前 30 名，要搭配 `rank` | 收盤 |

- 收盤判斷的依成交時點賣出：預設是次日開盤，實際賣價可能比門檻差。
- **保本線**是扣掉實際手續費、證交稅與滑價後不賺不賠的價格，比買價高約 0.59%（不打折、滑價 0）；次日開盤賣出，仍可能小賠。
- 成本是含滑價的買價；收盤判斷用的最高價含當天高點；天數含停牌日；全部以含息復權價計算，除息不算下跌。
- 同一天好幾個成立時只記一個原因，順序：`exit()` → `rank_out` → `atr_stop` → `breakeven` → `profit_lock` → `atr_trail` → `stale_exit` → `time_exit` → `max_hold`。
- 上市不久、訊號日還算不出 ATR 的股票，`atr_stop` 不會作用；要避免就在 `entry` 排除。
- 只寫附屬參數、沒寫主設定會報錯。附屬參數不能寫 `false`，要停用就停用主設定。
- 不能分批賣出，也不能加碼（[ADR 0019](../decisions/0019-backtest-fills.md)）。

### 月營收

```python
def entry(self, data):
    return (data["revenue_yoy_3m"] > 0.2) & (data["close"] > ta.mean(data["close"], 60))
```

| 欄位 | 內容 |
|---|---|
| `revenue` | 最近一個月的營收（元） |
| `revenue_yoy`、`revenue_mom` | 單月年增率、月增率；0.2 是成長 20% |
| `revenue_yoy_3m` | 近 3 個月合計的年增率，較不受農曆年落在不同月份影響 |

- **次月 10 日（遇休市順延）晚間才看得到**，最早隔天開盤成交；提早公告也不提前使用。下個月的期限到了還沒有資料，就變成 NaN，不沿用舊值。
- **有倖存者偏差**：官方的歷史報表沒有後來下市的公司，這些股票是 NaN，條件不成立就不會買。報告會逐年列出名單內缺了幾檔，要一起看（[ADR 0018](../decisions/0018-monthly-revenue.md)）。
- 涵蓋的月份用 `uv run kbt status` 看；沒有資料時先[回補](backfill.md#月營收monthly_revenue)。

### 大盤與產業

```python
def entry(self, data):
    bull = data.market > ta.mean(data.market, 60)                          # 大盤在 60 日均線之上
    momentum = data["close"] / ta.lag(data["close"], 60)
    return bull & (ta.group_rank(momentum, data.industry, data.members) <= 3)   # 同產業前 3 名
```

| 寫法 | 內容 |
|---|---|
| `data.market` | TAIEX 含息報酬指數的收盤，形狀同 `data["close"]`、每一欄相同；當日收盤可得，可以用在 `same_close` |
| `data.industry` | 每檔一個產業名稱，新舊寫法已合併（「金融保險」→「金融保險業」）；查無產業的歸「未分類」 |
| `ta.group_mean(x, data.industry, data.members)` | 每天同產業、在名單內股票的平均 |
| `ta.group_rank(x, data.industry, data.members)` | 每天在同產業、名單內的名次，1 是最大 |

- **產業是今天的分類**，不是當時的：公司轉型、主管機關改分類（例如 2023 年新增綠能環保、數位雲端），歷史期間都看得到結果，有前視偏差。讀了 `data.industry`，報告就固定列出這條限制。
- 「電子工業」「化學生技醫療」是已拆分的舊大類，多為早年下市的公司，對不到現在的分類，保留原名。

## 5. 給 Freqtrade 使用者

| Freqtrade | kbt | 差別 |
|---|---|---|
| `IStrategy` | `Strategy` | — |
| `populate_entry_trend` | `entry(data)` | 直接回傳條件，不必寫入欄位 |
| `populate_exit_trend` | `exit(data)` | 可省略 |
| `populate_indicators` | 沒有 | 指標直接在各方法裡算，參數變動時才會正確重算 |
| `dataframe["close"]` | `data["close"]` | 是矩陣，不是單一股票的欄位；不使用 pandas |
| TA-Lib | `ta`，或直接用 numpy | — |
| `stoploss = -0.10` | `stop_loss = 0.10` | 寫正數 |
| `minimal_roi` | `take_profit` | 固定幅度，不隨時間遞減 |
| `trailing_stop` | `trailing_stop = 0.10` | 從持有期間的高點回落多少就賣 |
| `trailing_stop_positive_offset` | `profit_lock`、`profit_lock_trail` | 漲過多少才啟動；在收盤判斷 |
| `custom_stoploss`（保本、ATR、時間） | `breakeven`、`atr_stop`、`atr_trail`、`stale_exit`、`time_exit` | 內建固定規則，見第 4 節；不能自訂函式 |
| `IntParameter(10, 60, default=20)` | `Int(20, low=10, high=60, step=10)` | — |
| `max_open_trades` | `max_positions` | 資金平均分配 |
| `custom_stake_amount` | `weight(data)` | 回傳倍數，不是金額；上限用 `max_weight` |
| pairlist | `symbols` | `"top100"` 等名單逐日重算，不含未來資訊 |
| `hyperopt` | `kbt optimize` | 另有保留期、滾動驗證與運氣檢定 |
| 放空、分K、分批進出（`adjust_trade_position`）、實盤 | 不支援 | — |

## 6. 看懂結果

- **先看「超額」**：與 TAIEX 含息報酬指數相比。年化是正的但輸給大盤，不如買指數。
- 報酬都已扣手續費、證交稅與滑價，以含息復權價計；交易明細的成交價是原始價，已含滑價。
- **「注意與限制」每次都會全部列出，不能關閉**。最重要的兩點：預設沒有模擬漲跌停買不到、賣不掉；沒有模擬單量，小型股會高估。保守一點就提高 `slippage_bps`。
- 逐年表看穩定度：獲利是不是只來自其中一、兩年。

### 模擬漲跌停

追漲的策略、小型股一定要開來看一次：

```bash
uv run kbt run my_idea --price-limits on
```

- **成交價在漲停就不買**，名額讓給下一檔。隔天條件還成立會再試；`entry` 只在觸發當天為真的，就錯過了。
- **成交價在跌停就延到下一個成交時點再賣**，賣出原因不變。停損也一樣：開盤就跌停的那天賣不掉。
- 開盤漲停、盤中打開的日子其實買得到，這裡一律當作買不到，屬於保守假設。
- ETF、上市前 5 日、前一個交易日沒有成交的日子判定不了，照舊成交；報告會列出有幾筆。
- 報告的「交易」列出漲停沒買到幾次、因跌停延後賣出幾筆。和沒開的結果不能直接比，`kbt compare` 會提醒「成交方式不同」。

理由與規則見 [ADR 0019](../decisions/0019-backtest-fills.md)。

每份結果是一個資料夾 `data/backtests/<日期時間>-<策略>-<雜湊>/`：

| 檔案 | 內容 |
|---|---|
| `report.md` | 和終端機相同的摘要 |
| `trades.csv` | 全部交易明細，Excel 可直接開（最佳化沒有這個檔） |
| `result.json` | 完整結果，格式與網頁 API 相同 |
| `config.json`、`strategy.py` | 當時的完整設定與策略 |
| `run.json` | 指令、時間、程式版本、資料版本 |

- 資料夾本身可以重跑：`uv run kbt run data/backtests/<完整編號>`。之後改了原策略也不影響；行情更新過，數字就可能不同，報告上的資料版本會跟著變。
- 不會自動清除舊結果，不要的資料夾直接刪除即可。
- 看交易明細：`uv run kbt show last --trades`，只看一檔用 `--symbol 2330`。

## 7. 最佳化與過度配適

```bash
uv run kbt optimize my_idea                      # 搜尋全部參數
uv run kbt optimize my_idea --params fast slow   # 只搜尋這兩個
```

| `[optimize]` 欄位 | 預設 | 說明 |
|---|---|---|
| `params` | 全部可搜尋的 | 要搜尋的參數，最多 6 個 |
| `objective` | `sharpe` | 另有 `annual_return`、`calmar`、`sortino`、`profit_factor` |
| `holdout_years` | 2 | 保留期：最後幾年完全不參與挑選 |
| `walk_forward`、`train_years`、`test_years` | `true`、5、1 | 滾動驗證：每次用前 5 年挑參數，測下一年 |
| `min_trades` | 30 | 完整交易少於這個筆數的組合不採用 |
| `max_drawdown` | 不限制 | 例：0.3 代表最大回撤超過 30% 的組合不採用 |
| `max_trials`、`seed` | 5000、1 | 組合數超過 `max_trials` 就改成隨機抽樣 |

怎麼看：

1. **只看「樣本外績效」**：保留期與滾動驗證。樣本內數字是從很多組裡挑出來的，一定偏高。
2. 出現 ✗ 就要保留。輸給大盤、沒有通過運氣檢定、相鄰參數差很多，都代表最佳點可能只是碰巧。
3. **保留期看越多次越不可信**。看了結果再回頭改參數，等於把它用掉；報告會寫這是第幾次。只算本機存檔，不含網頁上的紀錄與 `--no-save`。
4. 最佳參數不會自動寫回檔案。決定採用，再把報告裡的 `[params]` 貼進 `config.toml`。

- `--set` 固定的參數不搜尋。
- 出場設定與附屬參數寫成 `Float`、`Int` 也能搜尋，例如 `--params breakeven stale_exit_gain`。
- 各方法（`entry`、`exit`、`rank`、`weight`）共用的參數一起改，只算一個維度。`ordered` 的兩個參數用在不同方法也可以，順序相反的組合算「互相矛盾」，不執行。
- 宣告了卻沒有任何方法用到的參數不搜尋，報告會說明。
- 按一次 Ctrl-C：停止並保存已完成的組合。再按一次：直接放棄。

## 8. 偷看未來

執行前會把行情截到多個較早的日期重算，過去的訊號只要有一格不同就拒絕執行。常見的錯誤：

| 寫法 | 問題 |
|---|---|
| `np.roll(close, -1, axis=0)` | 用了隔天的收盤 |
| `(close - np.nanmean(close, axis=0)) / …` | 用整段期間的平均，包含未來；改用 `ta.mean(close, n)` |
| `np.nanmean(close, axis=1, keepdims=True)` | 見下 |

**和其他股票比較時，一定要排除當天不在名單內的股票**。矩陣包含期間內所有曾入選的股票，直接取全體平均，會混入「之後才會變大」的公司。**自動檢查抓不到這一種**，要自己寫對：

```python
momentum = data["close"] / ta.lag(data["close"], 60)
strong = momentum > ta.cross_mean(momentum, data.members)      # 高於當天名單內的平均
top = ta.cross_rank(momentum, data.members) <= 10              # 名單內前 10 名
```

`rank()` 的結果由引擎只在名單內比較，不受影響。檢查通過不代表絕對沒有問題；績效好得不合理時，先懷疑這裡。

## 9. 指令用法

`<策略>` 是 `strategy/` 底下的名稱，或資料夾路徑。`<編號>` 打開頭幾碼即可，或用 `last`（最近一次）。每個指令都能加 `--help`。

### 9.1 總表

| 指令 | 用途 | 會寫入 |
|---|---|---|
| `kbt new <名稱> [--template single\|portfolio]` | 建立策略 | `strategy/<名稱>/` |
| `kbt list` | 列出策略與最近一次結果 | — |
| `kbt fields` | 可用的欄位、出場設定與函式 | — |
| `kbt check <策略>` | 只檢查，不回測 | 檢查紀錄 |
| `kbt run <策略>` | 回測並保存 | `data/backtests/` |
| `kbt optimize <策略>` | 參數最佳化並保存 | `data/backtests/` |
| `kbt history [策略]` | 歷史結果，新到舊 | — |
| `kbt show <編號> [--trades] [--symbol 2330]` | 重看結果 | — |
| `kbt compare <編號> <編號>…` | 並排比較，可以超過兩份 | — |
| `kbt status` | 行情位置、版本與涵蓋日期 | — |

### 9.2 `run`、`check`、`optimize` 的選項

| 選項 | 用途 | 適用 |
|---|---|---|
| `--config <檔案>` | 換一份設定 | 三者 |
| `--symbols 2330 2317`、`--symbols top100` | 臨時換股票，寫法同第 2 節 | 三者 |
| `--start`、`--end` | 臨時換期間，`YYYY-MM-DD` | 三者 |
| `--capital`、`--slippage-bps` | 臨時換期初資金（元）、單邊滑價（10 = 0.1%） | 三者 |
| `--price-limits on`、`off` | 要不要模擬漲跌停，見第 6 節 | 三者 |
| `--max-weight 0.15` | 單檔買進上限，策略要有 `weight`，見第 3 節 | 三者 |
| `--set entry_n=30` | 覆寫參數或出場設定，可重複；`--set stop_loss=false` 停用 | 三者 |
| `--json` | 標準輸出只有 JSON，進度走標準錯誤 | `run`、`optimize` |
| `--no-save` | 不保存 | `run`、`optimize` |
| `--params fast slow` | 只搜尋這些參數 | `optimize` |
| `--workers N` | 執行緒數，預設 8；減少可以省記憶體 | `optimize` |

選項只影響這一次，不會改檔案；報告與 `run.json` 會記下完整指令。

```bash
uv run kbt run breakout_top100 --start 2020-01-01 --end 2024-12-31   # 只看一段期間
uv run kbt run breakout_top100 --symbols liquid100                   # 換成成交金額前 100 名
uv run kbt run breakout_top100 --set entry_n=30 --set stop_loss=0.15 # 一次改兩項
uv run kbt run breakout_top100 --price-limits on                     # 漲停買不到、跌停賣不掉
uv run kbt run breakout_top100 --set breakeven=0.10 --set stale_exit=60  # 加上保本與久抱保本
uv run kbt optimize breakout_top100 --params entry_n exit_n          # 只搜尋兩個參數
```

### 9.3 先檢查再回測

```
$ uv run kbt check breakout_top100
✓ breakout_top100（Breakout）通過檢查
  參數：entry_n=20、surge=1.2、exit_n=10、first=momentum
  出場設定：停損 10.0%
  每檔金額：平均分配
  entry 用到的欄位：close、volume
  exit 用到的欄位：close
  rank 用到的欄位：close
  期間：2016-01-04～2026-12-24；成交：次日開盤；滑價 10 bps；不模擬漲跌停
  輸出格式、可得時點與截斷重算都通過；截斷重算能抓到多數偷看未來的錯誤，不能證明絕對沒有
```

`run` 與 `optimize` 本來就會先做同樣的檢查，通過的結果會沿用；策略、設定或行情變了才重做。

### 9.4 找回與比較結果

```bash
uv run kbt history breakout_top100            # 找編號
uv run kbt show 20261225-2054                 # 重看；對到多份時會要求多打幾碼
uv run kbt show last --trades --symbol 2330   # 只看一檔的買賣；最佳化的結果沒有交易明細
uv run kbt compare last 20261225-205430       # 左邊是 A，右邊是 B
```

`compare` 會列出期間、參數、股票、策略程式與資料版本。兩份口徑不同時會警告，這時績效差異不一定來自策略。最佳化的結果在 `history`、`compare` 顯示的是保留期數字，不能直接和整段期間的回測比。

### 9.5 接到其他程式

```bash
uv run kbt run my_idea --json > result.json   # 進度仍顯示在畫面上
uv run kbt run my_idea --json --no-save | python3 -c "import json, sys; print(json.load(sys.stdin)['run']['headline'])"
uv run kbt show last --trades | head          # 可以接 head、less
```

JSON 的內容：`id`、`path`（沒有保存時是 `null`）、`run`（指令、版本與主要數字 `headline`）、`config`（完整設定）、`result`（完整結果，格式與網頁 API 相同）。

| 結束碼 | 意思 |
|---|---|
| 0 | 成功 |
| 1 | 內部錯誤，請保留訊息 |
| 2 | 設定、策略或資料有誤，訊息會指出位置 |
| 130 | 使用者中斷；`optimize` 仍會保存已完成的組合 |

## 10. 常見錯誤

| 訊息 | 處理 |
|---|---|
| `尚無日K資料`、`這個資料夾沒有日K` | 設定 `KSTOCK_DATA_DIR` 指到有行情的 `data/` |
| `寫了 stale_exit_gain，但沒有設定 stale_exit` | 附屬參數要和主設定一起寫，見第 4 節 |
| `單檔上限要搭配 … 裡的 weight 方法` | 寫了 `max_weight` 但策略沒有 `weight`；每檔平均分配時上限沒有作用 |
| `（weight）：期間內全部是 NaN 或 ≤ 0` | 欄位沒有資料，或天數設太長；先用 `kbt status` 看資料涵蓋的日期 |
| `不能用 scale_out` 等 | 不支援分批進出，見第 3 節 |
| `偷看了未來` | 見第 8 節；訊息會指出是哪個方法與日期 |
| `盤後定價撮合時還沒公布` | 改用 `next_open`，或不要用那個欄位 |
| `用到一個檢查時沒有發現的參數` | 直接寫 `self.參數名稱`，不要用 `getattr` |
| `要回傳布林矩陣`、`回傳的形狀是 …` | `entry`、`exit` 要回傳和 `data["close"]` 一樣大的布林矩陣 |
| `策略算一次要 N 秒` | 改成整個矩陣一次算完，不要逐檔寫迴圈 |
| `是最佳化，沒有交易明細` | `last` 剛好是最佳化。用 `kbt history` 找回測的編號，或把最佳參數填進設定後用 `kbt run` |
| `對到 N 份結果，請多打幾碼` | 照訊息列出的編號多打幾碼 |
| 記憶體不足 | 縮小股票範圍或期間；最佳化加 `--workers 2` |

速度與記憶體見第 12 節。

## 11. 與網頁、qlab 的差別

- **網頁回測**：同一份引擎，同樣設定的數字相同。月營收、漲跌停與全部出場設定網頁也有；`weight`、`max_weight`、`data.market`、`data.industry` 要寫程式，只有 `kbt` 能用。兩邊的紀錄互相看不到；`strategy.py` 不能在網頁上執行。
- **qlab**：研究因子用的另一套系統，成交時點、記帳與指標定義不同，**數字不能互相對照**。`strategy/volume_change_5d/` 是 qlab 的檔案，`kbt` 會略過。
- `strategy.py` 是會執行的程式，沒有沙盒。只執行自己寫的、或看過內容的檔案。

## 12. 速度與記憶體

2026-12-25 實測（16 執行緒的主機，資料版本 `2026-12-24+04d48faf`，範例 `breakout_top100`，2016-01-04～2026-12-24；整個指令從開始到結束）：

| 指令 | 股票 | 第一次檢查這個策略 | 之後 | 尖峰記憶體 |
|---|---|---|---|---|
| `kbt run` | 2330 | 3.8 秒 | 3.8 秒 | 1.6 GB |
| `kbt run` | 市值前 100 名 | 4.5 秒 | 4.3 秒 | 1.7 GB |
| `kbt run` | 全部上市櫃普通股 | 5.7 秒 | 4.4 秒 | 2.3 GB |
| `kbt optimize`（36 組，`entry_n`、`exit_n`） | 全部上市櫃普通股 | — | 10.6 秒 | 3.2 GB |

- 安裝後第一次執行要編譯計算核心，約多 6 秒，之後會沿用。
- 網頁的回測服務上限是 5 GB。兩邊同時跑全市場時記憶體會疊加，最佳化可用 `--workers 2` 降低用量。
