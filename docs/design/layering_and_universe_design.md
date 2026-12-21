# 設計文件：資料層與研究層分層暨宇宙（Universe）治理

> 狀態：**階段 A/B 已實作**（WP1 資料層基礎、WP2 語意收斂、WP3 歷史宇宙回推模組，2026-09-12，184 測試通過）；階段 C 剩 C2 回補與 C3/C4（WP4/WP5）待做
> 日期：2026-09-11（§2.4 實測）；實作 2026-09-12
> 範圍：kstock（資料層）與 qlab（研究層）的職責切分、宇宙語意統一、幸存者偏差處理
> 關聯：`AGENTS.md`（核心不變量）、`docs/design/taiwan_stock_api_architecture_summary.md`（總體架構）、`docs/guides/qlab_setup.md`（qlab 環境）

---

## 1. 背景與問題

### 1.1 動機

兩條線索指向同一個根因：

1. **幸存者偏差**：目前資料庫的 300 檔宇宙，是「2026 年還活著、且近 5 日成交金額前 300」的標的。
   拉長回測期間（2012 或 2008 起）時，期間內下市/被併購的股票完全缺席，長期回測績效會系統性高估。
   `TaiwanStockInfo` 有 `delist_date` 欄位，adapter 也已收錄（`kstock/adapters/finmind.py:154`），
   但管線從未把 `instrument` 表寫進 normalized 儲存，更未抓取下市股價格。
2. **語意混亂**：`data/universe/top_liquidity_300.csv/.txt` 同時扮演三種角色（見 §2.2），
   「宇宙」一詞在 repo 裡至少有四種互不相容的定義，回測報告上的「前 100 檔」無法重現。

### 1.2 核心命題

> **資料庫只負責「放資料」（市場當時長什麼樣）；回測時自己決定「用哪些資料」（實驗假設我是誰）。**

本文件提出以此命題為準的分層切法，並把幸存者偏差的處理納入同一套治理。

---

## 2. 現況盤點

### 2.1 資料流現況

```
FinMind / TWSE
  │（backfill.py：宇宙檔 = data/universe/top_liquidity_300.txt → 逐檔逐段回填）
  ▼
data/normalized/daily（實際內容 = 2026-08 快照的 300 檔 × 2021-01-04~2026-08-26）
  │（qlab/dataset/export_h5.py：_load_daily() 不過濾，整庫轉 daily_pv.h5 + 復權因子）
  ▼
daily_pv.h5（宇宙 = DB 內容 = backfill 清單，沒有獨立定義）
  │（qlab/backtest/loading.py：--top-symbols 時取 sorted(instruments)[:n]）
  ▼
回測宇宙（代碼序前 N 檔，隱含定義）
```

### 2.2 「宇宙」的四種現行定義（語意亂的清單）

| # | 定義 | 位置 | 用途 | 語意層級 |
|---|---|---|---|---|
| 1 | `top_liquidity_300.txt`（2026-08 近 5 日平均成交金額前 300） | `kstock/backfill.py:42`（DEFAULT_UNIVERSE） | 決定回填哪些標的 | **採集範圍** |
| 2 | 同上 CSV，但取前 N 檔、成交金額序 | `qlab/dataset/export_h5.py:slice_top_symbols(order="turnover")` | 對照實驗宇宙（**已實測失效、棄用**，見 AGENTS.md tw100 口徑註記） | 研究宇宙 |
| 3 | 代碼序前 N 檔（`sorted(instruments)[:n]`） | `qlab/backtest/loading.py:_prepare_universe`、`slice_top_symbols(order="code")`、rdagent `--universe tw100` | 管線驗證/正式 tw100 口徑 | 研究宇宙 |
| 4 | debug 20 檔（symbol 排序前 20） | `qlab/dataset/export_h5.py:to_daily_pv(max_symbols=20)` | RD-Agent debug | 研究宇宙 |

### 2.3 結構性問題

1. **一份檔案三種身分**：`top_liquidity_300` 同時是採集清單（backfill）、棄用的對照實驗宇宙（export_h5）、選股輸出（README 示範）。
   三種語意塌縮在一個無 `as_of` 標記的快照檔上。
2. **資料宇宙＝策略宇宙**：h5 不過濾、backfill 圈範圍，導致 DB 內容即回測宇宙——
   「h5 標的 ⊆ 資料庫標的」這類資料檢查（`strategy/*/data_check_report.md` 檢查 #5）變成套套邏輯，無法偵測宇宙品質問題。
3. **`instrument` 表技術上無法入庫**：schema/adapter/DuckDB view 三者皆齊備
   （`models/schema.py:58`、`adapters/finmind.py:137`、`storage/duckdb.py:34` 預設 tuple 已含 `instrument`），
   但 `ParquetStore.write_normalized` 強制要求 `date` 欄位（`storage/parquet.py:38-39`），
   instrument 無 date → `write_normalized("instrument", df)` 直接 raise。
   結果：`data/normalized/instrument/` 不存在，資料層不知道「誰曾存在」。
4. **宇宙前視偏差（look-ahead universe selection）**：用 2026 年的成交金額排名選宇宙、回測 2008 年起，
   等同 2008 年就知道哪些股票會長成大票。與幸存者偏差方向相同、會疊加。
5. **回測宇宙口徑不可重現**：報告只寫「前 100 檔」，未記錄排序規則（代碼序？流動性序？PIT？）與時點。

### 2.4 可得性實測（2026-09-11，guest 無 token）

針對階段 C 的前置假設逐項實測：

| 假設 | 實測結果 | 結論 |
|---|---|---|
| TaiwanStockInfo 含 `delist_date`，可篩下市清單 | **否**。現欄位僅 5 個：`industry_category / stock_id / stock_name / type / date`（twse 2399 / tpex 1374 / emerging 548，共 4321 列）；`delist_date` 已不存在 | **C1 原路徑不可行**（FinMind 改版，AGENTS.md 欄位漂移警告的實例） |
| TaiwanStockInfo 的 `date` ≈ 上市日/異動日 | 否。3,521 列 = 今天（快照異動日）；stale 列（958 列）混有「還在交易」的股票（3687 歐買尬等，價格到今天） | date 不可當 list/delist 日用 |
| TaiwanStockInfo 含已下市股 | 否。5346 力晶（2012 下市）以 `data_id` 查詢回 0 列，整列缺席 | TaiwanStockInfo = 現活躍清單 |
| FinMind 對下市股仍供歷史價格 | **是**。5346 力晶：2003-08-01~2012-12-10 共 2,238 列、零收盤列 0（品質良好）；1807 凱聚：2005~2006-08 完整 | C2 可行 |
| FinMind 價格歷史深度 | 台股日K 起點 ≈ **2003-08-01**（1997 起抓回 2003-08） | 2008 起的回測不受影響 |
| TaiwanStockDividend 覆蓋下市股 | 5346 回 0 事件（無法區分「沒配息」與「不涵蓋」） | 部分驗證，回補時以「無事件 → factor=1.0」防禦即可 |
| 基準 TAIEX 報酬指數（guest） | `data_id='TAIEX'`（`qlab/backtest/benchmark.py:33` 的用法）回 200 OK + 資料 | 基準抓取不受 token 影響 |
| `.env` 的 `FINMIND_TOKEN` | 帶 token 請求回 **403**（token 失效/過期）；無 token 皆 200 | token 需更新；backfill 的限流重試邏輯可沿用 |

**下市清單的替代來源（C1 修訂）**：

- `TaiwanStockPriceBatch`（一日全市場批次）**已從 FinMind 下架**（enum 錯誤訊息中無此 dataset）；`TaiwanStockPriceLimit` 需付費等級。
- **TWSE OpenAPI 歷史 MI_INDEX 可用**（`kstock/universe/twse_whole_market.py` 同款端點）：
  2008-01-04 → 717 檔、2012-01-04 → 854 檔、2026-09 → 1,379 檔。
  逐月（或逐季）抽一個交易日 → union → 「歷史曾上市宇宙」→ 減 TaiwanStockInfo 現活躍清單 → **下市候選清單**，
  同時建立 `(code, name, 存在區間)` 對照。
- TPEX（上櫃）歷史列舉端點未解（web 舊端點 404/302；OpenAPI 需申請 apikey）→ **開放項目**，
  v1 可先只涵蓋 TSE 下市、OTC 以報告標註，或申請 TPEx OpenAPI apikey 後補。
  **更新（2026-12-21）**：已解——TPEx 新版網站 `https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date=YYYY/MM/DD&response=json` 免金鑰，2007-04-23 起逐日全市場（含當時掛牌、之後下市者），見 [ADR 0008](../decisions/0008-official-history-sources.md)。

**新發現的陷阱——代碼重用（影響 C2）**：FinMind 的 stock_id 不是永久唯一的。
實例：**2432** 曾是倚天資訊（2008 下市），2023 同代碼由倚天酷碁-創 IPO；
**2841** 台開 2022-08-04 終止上市（官方清單）。FinMind/TWSE 不提供代碼↔公司的歷史對照表。
→ 回補下市股必須以「存在區間 + 官方下市日期」切分（MI_INDEX manifest 即為此用），
否則重用代碼的資料會污染序列。另注意：MI_INDEX 歷史回應的「證券名稱」是今日名稱，
manifest 的 name 欄＝此代碼現對應的公司。

### 2.5 偏差影響評估（為什麼對本 repo 的因子特別敏感）

- 引擎本身對「序列中途結束」有防禦（per-symbol 壓縮序列、`universe_size_at_entry`、
  「因子值缺失（停牌或壞資料）」出場標記，`qlab/backtest/ledger.py`），
  **問題不在引擎、在資料**：下市股根本不在 h5 裡，防禦用不上。
- AGENTS.md 已記錄 `volume_change_5d` 的 edge 綁定傳產/低覆蓋股（turnover 宇宙實驗失效）；
  低流動性傳產股正是 18 年間下市率最高的族群（2008 金融海嘯、2011 歐債、生技泡沫）。
  因子越靠冷門小票，幸存者偏差侵蝕越大——目前主力因子的回測超額報酬可信度因此最可疑。
- 基準已是幸存者免疫的 TAIEX 報酬指數（含息），策略宇宙卻有幸存者偏差 →
  超額報酬的估計偏差 = 兩者之差，方向一律偏樂觀。

---

## 3. 目標分層

```
kstock（資料層）
  職責：把「所有曾存在的標的」的資料放進 DB；不承載任何策略語意
  ├─ instrument 表落地（含 delist_date）→ DB 自帶「誰曾上市/何時下市」
  ├─ data/universe/ 降級為「採集清單」（collection manifest）：
  │    命名帶 as_of、只供 backfill 圈範圍、不得被研究層引用
  └─ export-h5 / export：照實輸出 DB 全部內容（含下市股），不做策略性過濾

qlab（研究層）
  職責：每次實驗從 DB 自行定義宇宙，並把口徑記錄到報告使其可重現
  ├─ UniverseSpec：宇宙定義物件化（規則 + 參數 + as_of 語意）
  │    已知 spec：code_first_n（現行正式口徑）、pit_liquidity_top_n（新增）
  ├─ point-in-time（PIT）宇宙：每個再平衡日用「當時」的滾動流動性自算排名
  └─ rdagent 的 --universe 只是 UniverseSpec 的別名，指向同一套定義
```

### 3.1 判準

- 資料層每張表回答：「這個市場**當時**長什麼樣」→ 收錄下市股、instrument 全量快照、
  逐日原始成交量（不預先排名）。
- 研究層每個 spec 回答：「這個實驗假設**我是誰**」→ 排名規則、篩選門檻、top N、緩衝帶。
- 快照檔（2026 年 300 檔）描述的是「現在」，放在資料層當**採集清單**沒問題，
  但絕不能成為回測宇宙。

### 3.2 既有不變量的銜接

- Normalized Schema：`instrument` 已在 `TABLES`/`TABLE_DTYPES`，無需改 schema。
- DuckDB：`register_views` 預設 tuple 已含 `instrument`，資料落地後 view 自動生效，無需改。
- 冪等寫入：instrument 以 `symbol` 為 unique key（`keep="last"`），與 daily 的 `(symbol, date)` 同一冪等語意。
- 成交量單位、價格口徑、復權規則：本設計不觸碰。

---

## 4. 改造清單（分階段）

### 階段 A：資料層補基礎（先行，無行為破壞）

| # | 項目 | 內容 | 驗收 |
|---|---|---|---|
| A1 | `write_normalized` 支援無 date 表 | `table == "instrument"` 時走單檔全量 upsert（`unique(subset=["symbol"], keep="last")`），不按年分割 | 現有測試不變 + 新增 instrument 寫入/重寫冪等測試 |
| A2 | instrument 入庫 | **先修 adapter 欄位映射**（見 §2.4：現 TaiwanStockInfo 僅 5 欄、無 `delist_date`、`date`≠list_date、`industry_category`≠`industry`、`emerging` 未映射）；改對應現欄位後 `get_instruments()` → `write_normalized("instrument")`；新增 `kstock.instruments` 模組 CLI | 落地 parquet 含 4,321 列現活躍清單；離線測試以 mock fixture 驗證 |
| A3 | 採集清單正名 | `top_liquidity_300.txt` 保留為採集清單；backfill `--help`/docstring/README 改口「collection manifest（2026-08 快照，僅圈採集範圍）」 | 文件更新；backfill 行為不變 |

### 階段 B：研究層收斂語意

| # | 項目 | 內容 | 驗收 |
|---|---|---|---|
| B1 | 移除棄用宇宙路徑 | 收掉 `slice_top_symbols(order="turnover")` 與 `_load_turnover_ranked_symbols`；AGENTS.md 記錄的對照實驗結論保留在文件 | 測試更新；`export-tw100 --order` 僅剩 `code`（或整個參數移除，改固定 code 序） |
| B2 | UniverseSpec 物件化 | 新增宇宙 spec（先支援 `code_first_n`＝現行口徑）；`_prepare_universe`/報告 params 改用 spec 描述（如「code_first_n=100」），回測報告可直接重現宇宙 | 報告 params 含 spec 描述；既有回測輸出僅措辭變化、數值不變 |
| B3 | rdagent universe 別名 | `--universe tw100` 內部解析成 `code_first_n(100)`，與回測同一定義 | 兩處口徑單一來源 |

### 階段 C：幸存者偏差根治（依賴 A，可與 B 並行）

| # | 項目 | 內容 | 驗收 |
|---|---|---|---|
| C1 | 歷史宇宙回推（修訂） | ~~用 instrument 表篩 `delist_date`~~ → **雙來源**：①官方「終止上市」CSV（TWSE `suspendListingCsvAndHtml`，Big5/民國年、2001 起、權威下市日、涵蓋先停牌後下市者）＋②TWSE MI_INDEX 逐月抽樣 → `(code,name,存在區間)` 對照（回補裁切/代碼重用切割用）；下市事件為切割斷點 | **完成（2026-09-13）**：manifest 3 檔（raw 202,557 列抽樣 / 區間 1,223 / 下市 269＝官方 261＋抽樣補充 8）；轉板股（6423 億而得）正確剔除；實例驗證 2841 台開、2448 晶電、2432 重用段 |
| C2 | 回補下市股價格 | FinMind `TaiwanStockPrice` 對下市標的仍供價格（§2.4 已證實）；`backfill --delisted-csv <下市清單>`（WP4 新增 delisted 模式）：逐檔以官方 `delist_date` **裁切抓取終點**（防代碼重用污染）、斷點續傳同既有機制 | **完成（2026-09-13）**：144/146 補齊（2 檔 FinMind 無資料：1520 復盛、2418 雅新）；裁切違規 0；DB 擴至 444 檔 / 1,237,267 列 / 2008-01-02~2026-08-26；13 檔長期停牌後下市（gap>180 日）已涵蓋 |
| C3 | PIT 宇宙模組 | `qlab/universe.py` 的 `pit_eligibility_mask`：以「當時可得」資料逐日判定——滾動 60 日成交金額 proxy（close×volume）橫截面排名前 N + 累積有價資料日 ≥ min_listed_days + **當日可交易**（下市/停牌當日退場，否則滾動均值殘留）；`_apply_pit_mask` 在 `build_signals` 前把不合格標的的因子值設 NaN | **完成（2026-09-13）**：單元測試涵蓋資格規則/無前視/下市退場；真實 444 檔 h5 跑通 PIT 回測（報告含每期檔數 min 0/中位 99/max 100，前 120 交易日為冷啟動空宇宙） |
| C4 | 報告語意 | backtest/OOS/exec-timing 三份報告 params：「宇宙」（spec 描述）、「偏差標註」（PIT=含下市股無未來資訊；靜態=倖存者偏差提醒）、「宇宙檔數（每期）」 | **完成（2026-09-13）**：三份報告均已落實；CLI 以 `--pit-top-n`（+`--pit-lookback/--pit-min-listed`）啟用 PIT 模式 |

### 已知風險與限制

- **TaiwanStockInfo 已無下市資訊**（§2.4）：`instrument` 表只能存現活躍快照；歷史下市資訊改由 MI_INDEX 抽樣對照表承擔（C1 修訂）。
- **代碼重用**：FinMind stock_id 非永久唯一（6904 台開→伯鑫）；下市股回補必須以 `(code, name, 存在區間)` 切分，否則不同公司資料接在同一序列。
- **FinMind 價格歷史起點 ≈ 2003-08-01**：2008 起的回測不受影響；若未來要更早，需換來源（TWSE 靜態歷史檔等）。
- **下市前出場價偏樂觀**：長期停牌/下市拍賣價通常低於最後收盤價；即使補完資料，壓縮序列以最後有效收盤出場的口徑仍需在報告標註（不另建特例邏輯，避免引擎複雜化）。
- **TPEX 下市列舉未解**：OpenAPI 需申請 apikey；v1 先 TSE-only，OTC 缺口在報告標註。
- **採集成本**：下市股清單回補（估數百~千檔 × 每年段）在 guest 限流下需分批；現 `.env` token 已失效（403），需更新後再用 600/h 額度。
- **PIT 因子值耦合**：`--data/--top-symbols` 路徑會在子集上重跑因子；PIT 宇宙進 `build_signals` 層（每期過濾），不影響因子計算層，兩者職責分離。

---

## 5. 決策點（2026-09-12 已拍板）

1. instrument 單檔 upsert **另開 `write_reference_table`**（D1），`write_normalized` 的 `date` 語意不動；`DuckStore.register_view` 同步支援單檔版式（實作時發現原 `year=*` glob 會漏單檔表）。
2. **`export-tw100 --order` 參數已移除**（D2），固定 code 序；對照實驗結論保留於文件。
3. C2 規模 = **「2008 後下市 且 曾出現於 MI_INDEX 宇宙」**（D3）；全市場下市股留待 PIT 正式跑。
4. instrument 入庫 = **獨立 CLI `kstock.instruments`**（D4），不掛日更；`.env` token 已失效（403），需更新後再跑。

## 6. 驗收總結（完成後應成立的狀態）

- DB 內容不再等於回測宇宙：同一份 DB 可跑出多個宇宙的回測，且各宇宙口徑在報告中可重現。
- 「宇宙」一詞在 repo 中只剩一個定義來源（UniverseSpec）＋一個採集語意（manifest），文件與程式一致。
- 回測期間若含下市股，引擎防禦（壓縮序列、缺失標記）實際被觸發並被測試覆蓋。
- 報告固定揭示：宇宙 spec、期間覆蓋率、下市缺口、以及「含倖存者偏差」與否的聲明。

## 7. 實作記錄（2026-09-12，WP1+WP2+WP3）

| WP | 變更 | 檔案 |
|---|---|---|
| WP1（A1+A2） | `write_reference_table` 單檔 upsert、`register_view` 雙版式、`get_instruments` 對應現 5 欄、`kstock.instruments` CLI | `storage/parquet.py`、`storage/duckdb.py`、`adapters/finmind.py`、`instruments.py` |
| WP2（B1+B2+B3） | 刪除 turnover 宇宙路徑、`UniverseSpec` 單一語意來源、三份報告 params 記錄「宇宙」、`--order` 移除、rdagent 別名語意 | `qlab/dataset/export_h5.py`、`qlab/universe.py`（新）、`qlab/backtest/`（原 `factor_backtest.py`，2026-12-17 拆分）、`qlab/__main__.py`、`qlab/agent/rdagent_runner.py` |
| WP3（C1 模組） | MI_INDEX 逐月抽樣（checkpoint/`--resume`/428 退避 60/180/420s、缺月嚴格中止）→ raw 抽樣長表 + 存在區間對照（**下市事件為切割斷點**，防停牌誤判為代碼重用）+ 官方「終止上市」清單合併（Big5/民國年解析、轉板股以活躍清單剔除） | `kstock/universe_history.py` |

新增測試：`tests/universe/test_instruments.py`、`tests/qlab/test_qlab_universe.py`、`tests/universe/test_universe_history.py`；全量 194 passed。
**C1 實跑記錄（2026-09-13）**：`data/universe/manifests/`——`tw_seen_raw` 202,557 列（225 個月抽樣）、`tw_seen` 1,223 區間、`delisted_tw` 269 檔（官方 261 + 抽樣補充 8）；TWSE 428 限流以「退避 + `--resume` 續跑」完成（3 輪迭代）。
**C2 實跑記錄（2026-09-13）**：`backfill --delisted-csv`（WP4 新增模式，以 delist_date 裁切）→ 144/146 補齊、裁切違規 0；daily 擴至 **444 檔 / 1,237,267 列 / 2008-01-02~2026-08-26**；13 檔長期停牌後下市（gap>180 日）已涵蓋；2 檔 FinMind 無資料（1520 復盛、2418 雅新）。
**C3/C4 實跑記錄（2026-09-13）**：`export-h5` 重跑 → 444 檔 / 1,237,267 列 / 2008-01-02~2026-08-26；復權因子 FinMind 除權息路徑 321/444 標的有事件（注意：每輪 export 燒 444 請求，FinMind 600/h 額度下勿連續重跑；402 需等整小時窗口回滾）；`verify-data` 14 項通過（殘留 51 次/40 檔減資/分割跳動，既有限制）；`qlab backtest --pit-top-n 100`（bottom）跑通：volume_change_5d 淨年化 +6.7%（PIT）vs +8.0%（code_first_n 100 靜態對照）——靜態高估約 1.3pp/年（兩宇宙成分不同，數字供參考非純偏差拆解）。
剩餘：無（A/B/C 三階段全數完成）；後續維運見 AGENTS.md。
