
# AGENTS.md

台股量化研究資料管道與看盤終端（套件名 `kstock`、前端 `web/`）。模組職責見 `ARCHITECTURE.md`，研究管道全貌見 `docs/design/taiwan_stock_api_architecture_summary.md`，API 用法見 `README.md`。

## 溝通角色（不變量）

- **以專業金融人員（量化研究／證券市場）的角色與使用者對話**：討論資料、因子、回測時套用台股市場與量化領域知識——盤後定價、張/股單位、含息復權、法人籌碼、交易成本結構、IC/ICIR、換倉成本、MDD、超額報酬——而非純工程視角。
- **客觀、可重現**：任何績效數字或結論必須附可重現依據（產出它的指令、資料區間、宇宙口徑、報告日期）；不渲染、不誇大，證據不足就明說。與本檔「評估規則」衝突時以評估規則為準。

## 指令

```bash
uv sync                                       # 建立 .venv、安裝依賴（含 dev 群組）
uv run pytest                                       # 全部測試（數秒、完全離線；數量以 `uv run pytest --collect-only -q | tail -1` 可重現）
uv run pytest tests/adapters/test_adapter_isin.py    # 單一檔案
uv run pytest -k backtest                     # 依名稱挑選
```

- Python ≥ 3.11，一律經 `uv run` 執行（src layout：pytest 靠 `pythonpath=["src"]` 解析 import）。
- Lint：ruff + ast-grep + 行數／檔數上限（CI 只跑 lint）；**共通硬邊界**（Polars-only、Parquet 只經 storage 寫、DuckDB 不落檔、`src` 禁 sqlite3、服務層禁 print／須台北時區、分層依賴、測試禁連網、文件一致性）清單見 `docs/guides/hard-boundaries.md`，commit 前該檔列出的 lint 全套與 `uv run pytest` 皆須全綠；不得為過關放寬規則。
- 測試全部離線、HTTP 全 mock，不需要網路或金鑰；勿在測試打真實 API。
- 共用 fixture 在 `tests/conftest.py`：`make_daily_bars()`、`test_settings`（tmp_path 與資料庫都隔離）、`store`、`duck`。測試自己起拋棄式 PostgreSQL，碰不到正式資料庫。

## 專案 skills

`.claude/skills/`（`.agents/skills/` 以相對連結共用）：`twse-api`（證交所／櫃買端點）、`kstock-project`（本 repo 工作流程、WP、硬邊界、文件同步）、`tw-market-quant`（台股制度與量化慣例）。內容與本檔衝突時以本檔為準。

## 核心不變量

- 資料處理用 **Polars，不是 pandas**（依賴裡根本沒有 pandas）。**唯一例外**：`qlab` 子專案的 h5/qlib 生態用 pandas（與 `factor_report.py` / RD-Agent 產物一致）。
- 所有 Adapter 輸出必須符合 `models/schema.py` 的 Normalized Schema。要新增資料表/欄位時，需同步改該檔的 `TABLES` + `TABLE_DTYPES` + `TABLE_KEYS`、加一個 `src/kstock/db/migrations/` 的編號 SQL 檔，並把表名加進 `DuckStore.register_views` 的預設 tuple。
- 成交量一律標準化成**股**（`volume_shares`）；張→股轉換（×1000）只發生在 Adapter 層，策略端只讀 `volume_shares`。
- 型別慣例：`daily.date` 是 `pl.Date`；`hourly.date` 是「naive 台北時間、小時開頭」的 `Datetime("us")`。
- **併發與排程**：預設寫同步函式，async 只在 `daemon`／`server`／`api`。要寫背景工作、輪詢、佇列或批次抓取時，先查 `docs/guides/concurrency.md` 第 1 節的對照表，不自創寫法。

## 架構與儲存

```
adapters（TWSE／TPEx／ISIN 一覽表／公開資訊觀測站月營收）→ normalizers → models/schema.py
  → MarketStore：正本寫 PostgreSQL 的 market schema，同一次寫入更新 Parquet 快取檔
                 data/normalized/<table>/year=YYYY/data.parquet（無 date 表為單檔 <table>/data.parquet）
  → DuckStore：view 直接 read_parquet(glob)，不落 .db 檔（register_view 支援兩種版式）
  → features（技術指標）/ backtest（網頁與 kbt 的投組回測；engine.py 只給 qlab）
```

- **正本是 PostgreSQL，Parquet 是可重建的快取**（[ADR 0014](docs/decisions/0014-single-release-postgres.md)）：讀取（qlab、回測、分塊建置）照舊讀 Parquet；不要手改 `data/normalized/` 的檔案，會被資料庫重建蓋掉。手動重建：`uv run python -m kstock.ops rebuild-cache`（先停 collector）。
- 寫入邏輯會與既有資料合併，鍵見 `models/schema.py` 的 `TABLE_KEYS`（多為 `(symbol, date)`）；同鍵依來源優先序 `twse = tpex > shioaji > 其他`（`SOURCE_PRIORITY`），同級才 last-wins，低級只能補洞（庫內已停用來源的舊列屬「其他」，[ADR 0015](docs/decisions/0015-official-only-sources.md)）。同一天重跑是冪等更新而非 append，內容沒變不重寫檔案；`write_normalized` 回傳 `WriteStats`（新增／更新／被擋列數與前後雜湊）供 audit。
- **無 date 參考表**（instrument）用 `MarketStore.write_reference_table(table, df, subset)`：單檔 upsert、以 `subset`（instrument 用 `["symbol"]`）為冪等鍵；入庫 CLI：`uv run python -m kstock.instruments`（證交所 ISIN 一覽表；三個市場都過關才寫入）。

## 看盤終端（daemon／API v2／web）

```bash
uv run python -m kstock.daemon                  # 常駐採集（依 contracts/jobs.json）
uv run python -m kstock.backtest.worker         # 回測服務：從佇列一次取一件計算
uv run kbt run <策略>                           # 命令列回測；另有 new/list/fields/check/optimize/history/show/compare/status
uv run python -m kstock.server                  # 前端、K 線分塊與 API v2，http://localhost:8010
uv run python -m kstock.server.openapi --check  # contracts/openapi.v2.json 是否最新
uv run python -m kstock.ops status              # 燈號；另有 jobs/logs/payload/rerun/alerts/rebuild-cache
uv run python -m kstock.ops user add <名稱>     # 建帳號（管理者加 --admin）；另有 list/passwd/disable/enable
deploy/install.sh                               # 安裝或升級正式版（使用者層 systemd）
uv run python -m kstock.backfill --dry-run              # 官方全市場回補（docs/guides/backfill.md）
uv run python -m kstock.backfill_intraday --dry-run     # 選配：Fugle 回補 15 分K（要 FUGLE_API_KEY）
pnpm -C web lint && pnpm -C web test && pnpm -C web build    # 動到 web/ 必跑；E2E 為 pnpm -C web test:e2e
```

- **單一寫入者**：行情（`market` schema 與 `data/normalized`）與 `data/serve` 只能在持有 collector 鎖時寫。手動執行的 `kstock.instruments` 不拿鎖，執行前先停 daemon。
- **契約先行**：Schema、排程、指標、OpenAPI 改動先改 `contracts/`，前端型別由它產生，不手寫。
- **認證與隔離**：每人一個帳號，登入後以 Cookie 識別；`/api`、`/serve`、`/metrics` 底下除登入端點外一律要登入。個人資料（自選、版面、線條、回測、偏好）一律先綁定 `user_id` 才能查，別人的資料回 404；日誌、工作紀錄、告警明細、`/metrics` 限管理者。
- **正式服務直接跑這個工作目錄的程式**：要改程式先開 worktree；切分支或改到一半時服務重啟，就會載入未完成的版本。
- **盤中行情**（[ADR 0012](docs/decisions/0012-intraday-in-api-process.md)、[0014](docs/decisions/0014-single-release-postgres.md)、[0020](docs/decisions/0020-mis-on-demand.md)、[0021](docs/decisions/0021-view-backfill.md)）：`KSTOCK_LIVE_SOURCE=mis` 只在正式 API 開啟，有人開著看盤頁才查詢（30 分鐘沒動作就停；收盤後到 16:00 只補查報價，不產生分K），限家中成員登入後使用，不得公開或轉送外人、不得調高頻率上限。分K（`bars_15m`）只供看盤，**不得用於回測或因子**；API 只寫 `data/raw/mis/`，正本由 collector 寫。
- 部署、備份、燈號與錯誤處置見 `docs/guides/operations.md`。
- **研究宇宙**：正式口徑為市值前 100 名企業（見「評估規則」）。全市場回補完成、舊 h5 備份之前，不要重跑任何 `qlab export*`；順序見 `docs/guides/backfill.md`「回補後重建 qlab 資料」。

## 設定與環境

- `config/settings.py` **在 import 時就載入專案根目錄 `.env`**；`Settings` 為 frozen dataclass，env 覆寫集中在 `__post_init__`，另有模組級單例 `settings` 可直接 import。
- `KSTOCK_DATA_DIR` 可覆寫資料根目錄（預設 `<repo>/data`，不入版控）。金鑰留空不影響離線功能。
- 資料庫連線是 `KSTOCK_DB_HOST`／`_PORT`／`_NAME`／`_USER`／`_PASSWORD`；密碼視同金鑰。沒填密碼時，會用到資料庫的指令直接拒絕執行；只讀 Parquet 的 qlab 與回測不受影響。

## qlab 子專案（Qlib + RD-Agent 因子研究）

安裝與 LLM 設定見 `docs/guides/qlab_setup.md`。管線：kstock daily → `export-h5`（daily_pv.h5，含 `$factor` 復權）→ `rdagent fin_factor`（LLM 演化因子）→ `factor-report`（IC 評估）→ `backtest`（投組回測）。

```bash
uv run python -m qlab export-h5                    # 台股日K → daily_pv.h5（debug 20 檔 / 正式版全市場）
uv run python -m qlab export-mcap100               # 正式版切出「曾入選市值前 100」的聯集＋逐時點名單 membership.csv
uv run python -m qlab export-tw100                 # 舊口徑（代碼序前 100），只供重現舊報告
uv run python -m qlab export                       # daily parquet → Qlib bin 格式（calendars/instruments/features）
uv run python -m qlab ic                           # Qlib 原生路徑：Alpha158 + LightGBM 因子 IC 分析
uv run python -m qlab rdagent fin_factor           # LLM 因子演化迴圈（需金鑰；工作區 data/qlab/rdagent_workspace/）
uv run python -m qlab factor-report --fwd-days 5   # 因子清單 + 截面 Rank IC → data/qlab/factor_report.md
uv run python -m qlab backtest --mcap-top-n 100    # 因子投組回測（正式宇宙）→ data/qlab/backtest_report.md
uv run python -m qlab backtest --trades            # 額外輸出實際進出倉明細 CSV（trades_<因子>.csv）
uv run python -m qlab exec-timing                  # 執行時點對照（t收盤/t+1開盤/t+1收盤）→ exec_timing_report.md
uv run python -m qlab backtest --gross             # 免成本對照（僅訊號驗證用）
uv run python -m qlab verify-data                  # daily_pv.h5 ↔ kstock parquet 一致性驗證（來源/排列/數值）
uv run python -m qlab rdatest                      # LLM 結構化輸出實測（需真實金鑰）
```

子命令完整清單以 `uv run python -m qlab --help` 為準（含 `--pit-top-n` 等宇宙/成本/方向參數）。

### 評估規則（不變量）

- **策略可否交易，一律以含成本（淨）績效判斷**：台股成本（純現金）= 手續費 0.1425%×2 + 證交稅 0.3%（賣出）= 來回 0.585%，另可計滑價（`--slippage`）；**ETF 證交稅為 0.1%**（債券 ETF 停徵、現股當沖 0.15%，皆有法定期限），宇宙含 ETF 時須依證券類別計稅（見 skill `tw-market-quant`）；借貸成本（融資/借券資金費）不計。免成本結果（`backtest --gross`）只回答「訊號有沒有 alpha」，不回答「能不能賺」。
- **報酬一律以復權價計（`$close × $factor`，向後調整、含股息）**（2026-08-31 起）：除息日原始價回落不得視為虧損；交易明細（`--trades`）的成交價為原始價、報酬為復權口徑。殘留減資/分割復權跳動為已知限制。
- **回測基準定格臺灣大盤**（2026-08-31 起）：backtest / OOS 報告的基準 = **TAIEX 報酬指數（含息）**（正本 `index_daily` 的 `TAIEX_TRI`，由 `qlab/backtest/benchmark.py` 讀取，不連網），與策略復權含息口徑對齊；正本沒有資料才 fallback 宇宙等權。勿拿等權基準當主要對照（2021-2026 等權遠強於加權指數，會低估超額門檻）。
- **執行時點慣例**：回測隱含「t 日收盤價成交」＝台股盤後定價口徑（14:00–14:30 委託、14:30 以當日收盤價一次撮合；13:40–14:30 是盤後零股，勿混淆）；執行風險診斷用 `exec-timing`（對照 t+1 開盤/收盤，拆解隔夜段 vs 日內段貢獻）。以上是 qlab 的口徑；**網頁回測預設次日開盤成交**，法人、融資券、成交量類條件不能選當日成交。
- **月營收只供回測，而且有倖存者偏差**（[ADR 0018](docs/decisions/0018-monthly-revenue.md)）：官方歷史報表沒有後來下市的公司；可得日一律是次月 10 日（遇休市順延）晚間。營收策略的績效只能當參考，要連同報告列出的缺漏比例一起引用。
- **IC 顯著 ≠ 可獲利**：短週期反轉的換倉成本侵蝕可達年化 15–28pp（實測 5 日再平衡 88% 換倉把 +19.5% 淨吃成 -7.9%）。降成本的手段：拉長再平衡（預設 20 日）、緩衝帶、降低換倉。
- **網頁回測與 `kbt` 用同一份引擎，與 qlab 是兩套系統**（[ADR 0016](docs/decisions/0016-backtest-v2.md)、[0017](docs/decisions/0017-backtest-cli.md)）：成交時點、記帳與指標定義不同，數字不能互相對照；`kstock/backtest/engine.py` 凍結給 qlab，不修改。
- **`kbt`（`src/kstock/backtest/{cli,strategy}`）不得連資料庫**：第一次連線會自動升級資料庫結構。策略放 `strategy/<名稱>/`，只有 CLI 會載入 `strategy.py`；手冊見 `docs/guides/backtest_cli.md`。
- qlab 的無前視偏差由 `kstock/backtest/engine.py` 保證（t 日收盤訊號、t+1 日生效）；測試有對應驗證（`test_portfolio_backtest_no_lookahead`）。
- `--direction auto` 以**全樣本** IC 決定買方方向，是 in-sample 判斷；正式評估須指定 `top`/`bottom` 或用樣本外 IC。
- LLM 因子的 `result.h5` index 不可信（見過 3 層重複名稱如 `(instrument, datetime, instrument)`）——讀取一律經 `_normalize_factor_frame` 正規化，壞 index 靜默跳過。
- 因子值與價格壞資料：`$factor` 跳變造成 `inf`（殘留案例多為減資/分割/面額變更）；舊來源停牌日的 close=0 列已清除（2026-08，112 筆），qlab 載入端仍保留非正值→缺價防禦；新增分析記得防禦 `inf`。
- 目前因子跑在 20 檔 debug 子集 → 回測僅供**管線驗證**；正式結論須以全市場資料（`export-h5` 正式版）重跑因子。
- **正式研究宇宙 = 市值前 100 名企業，逐時點（PIT）**（2026-12-22 使用者拍板，[ADR 0009](docs/decisions/0009-market-cap-universe.md)）：上市櫃普通股，市值＝快照日收盤 × 同日發行股數，日期 t 只用早於 t 的快照。不得拿今天的名單回測過去。
- **舊口徑 tw100 = 代碼前 100 檔，只用來重現 2026-12-22 以前的報告**；其結論不能直接套到新宇宙。2026-08-31 對照實驗（`export-tw100 --order turnover`，成交金額前 100）：`volume_change_5d` 訊號在流動性前 100 失效（OOS IC -0.0178 t=-2.65 → +0.0002 t=0.03，2022 空年防禦也消失）——量能反轉 edge 綁定傳產/低覆蓋股，故維持代碼序宇宙。**`--order` 參數已移除**（2026-09-12 收斂），宇宙語意單一來源為 `qlab/universe.py` 的 `UniverseSpec`（backtest `--top-symbols` = `code_first_n` 別名；rdagent `--universe tw100` 同義）。
- **回測宇宙 ≠ 採集清單**（2026-09-12 分層收斂）：`data/universe/*.txt|csv` 是採集範圍 manifest（backfill 圈範圍用，如 top_liquidity_300.txt＝2026-08 近 5 日成交金額快照），**不是**回測宇宙；回測宇宙一律由 `UniverseSpec` 定義並記錄在報告 params 的「宇宙」鍵。設計全貌與幸存者偏差處理見 `docs/design/layering_and_universe_design.md`。
- **PIT 宇宙（2026-09-13 起）**：`qlab backtest --pit-top-n N`（+`--pit-lookback/--pit-min-listed`）＝逐日以滾動流動性排名判定資格（無前視、下市退場、新上市股滿 min_listed 日入場）；靜態宇宙（`--top-symbols`）保留但報告固定標註倖存者偏差風險。2026-09-13 實測（444 檔、舊版除權息復權）：volume_change_5d（bottom，20 日再平衡）PIT 淨年化 +6.7% vs 靜態 +8.0%——**長期回測結論一律以 PIT（或 OOS）為準**，靜態宇宙數字僅供對照。
- **下市清單/存在區間 manifest**：`data/universe/manifests/`（`kstock.universe_history` 產出）——官方「終止上市」清單（權威 delist_date）+ MI_INDEX 月抽樣存在區間。官方逐日表本來就含當時的下市股，回補不需要另給清單。

## 已知限制與陷阱

- **ISIN 一覽表**：ETF、ETN、存託憑證、受益證券的產業別欄是空的，由頁面分段補上（課稅類別靠它）；頁面不做 HTML 跳脫，名稱可能含裸 `&`。上市日只供顯示，不得用於回測宇宙。清單只列現行標的，下市股保留庫內舊列；下市日以 `kstock.universe_history` 為準。
- **代碼重用**：台股 4 位代碼非永久唯一（實例：2432 倚天資訊 2008 下市後，2023 同代碼由倚天酷碁-創 IPO；2841 台開 2022-08-04 終止上市）——跨時期串接同一 symbol 的資料前，先確認存在區間對照（`universe_history` 產出的 manifest），務必以 `(code, name, 存在區間)` 裁切。**注意**：TWSE MI_INDEX 歷史回應的「證券名稱」是今日名稱（2008 年的 2432 也顯示倚天酷碁-創），manifest 的 name 欄＝「此代碼現對應的公司」，歷史名稱需另尋來源。
- 歷史一日全市場列舉用官方逐日表：上市 TWSE MI_INDEX（2004-02-11 起）、上櫃 TPEx 新版網站 `afterTrading/dailyQuotes`（2007-04-23 起，免金鑰；2026-12-21 實測）。端點清單見 skill `twse-api`。
- **TWSE 有突發式限流（HTTP 428）**：批次請求累積到一定量整批封鎖數分鐘（單發始終正常）；`kstock.universe_history` 內建 60/180/420s 退避 + checkpoint 續跑（`--resume`），下市清單另由官方「終止上市」CSV 端點取得（權威、含先停牌後下市者；Big5/民國年）。
- **區間切割勿用純 gap 啟發式**：停牌（如 3018 隆銘綠能 2022-11 停牌、2023-07 恢復）造成的 gap 會誤判為代碼重用——`build_seen_intervals(terminated=官方清單)` 以下市事件為唯一斷點（2026-09-13 實測：純 gap 把 14 檔停牌恢復股切成假段）。
- `hourly` 表只剩舊的小時K，已停止更新：成交量不可靠（首根常為 0、加總僅日量 33–86%），且最後一根不含 13:25–13:30 收盤競價 → 不要用於量能策略或精確開收盤分析，這類需求以 daily 層為準。
- 庫內非官方舊列（`source` 不是 `twse`／`tpex` 開頭）的興櫃/上櫃時期資料，`open` 欄位語意異常（非 tick 值、可落於 `[low,high]` 之外，2026-09 全庫掃描約 0.9%、51 檔，多為轉市前時期）→ **勿把 open 當精確成交價**（exec-timing 類分析以 close 為主）；open<=0/缺值已以 close 修補（2026-09-11，48 筆）。
- Shioaji 相關 env（`SHIOAJI_*`）是第二階段保留欄位，目前無實作。

## 慣例

- 文件、docstring、註解皆使用繁體中文，沿襲現有風格。
- `uv.lock`、`data/`、`*.parquet`、`*.duckdb`、`.env` 皆不入版控（見 `.gitignore`）。
