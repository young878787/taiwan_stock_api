# 移除 FinMind 與 yfinance，股票清單改用證交所官方來源

狀態：**進行中**：程式與文件已在分支 `feat/remove-finmind-yfinance` 完成，**尚未合併與上線**；4.2 的 R1、R6～R8 與 4.3 的 H1 要上線後才能驗收。使用者 2026-12-25 下令依本計畫實作，第 6 節 5 項採預設做法。決策見 [ADR 0015](../../decisions/0015-official-only-sources.md)。

使用者 2026-12-25 的要求：移除 yfinance（Yahoo 小時K）與 FinMind；先寫詳細計畫，不實作。背景是評估 kstock 能否販售：FinMind 只有 Sponsor Pro 方案可商用，Yahoo 資料的授權也有疑慮。

本文的數字都是 2026-12-25 在本機以唯讀腳本量測（正本資料到 2026-12-24），官方端點各實際請求一次。

## 0. 問題

### 0.1 兩個來源的使用現況

**yfinance 已經沒有在用；FinMind 還在用，不能直接刪。**

| # | 用途 | 位置 | 現況 | 直接刪的後果 |
|---|---|---|---|---|
| F1 | 股票清單 `instrument`（名稱、市場、產業） | `instruments.py`、`universe/weekly_refresh.py` | 每週日 10:00 的 `weekly_refresh` 執行，**沒有替代來源** | 新上市股沒有名稱與產業；新 ETF 會被當成股票課 0.3% 證交稅；市值名單也靠產業別排除非普通股 |
| F2 | 次日校驗抽 50 檔比對 | `ingest/reconcile.py` | 每個交易日 08:00 執行；資料日 2026-12-23 的報告比對 50 檔、0 差異 | 少一層獨立校驗；官方重抓更正不受影響 |
| F3 | qlab 的大盤含息基準 | `qlab/backtest/benchmark.py` | 快取 `benchmark_taiex.parquet` 不足時才抓 | 快取過期後只剩舊資料可用 |
| F4 | 逐檔回補與增量更新 | `backfill.py` 的非 `--official` 模式、`update.py` | 手動指令；官方回補與每日排程已取代 | 無，但見 0.2 的上櫃法人 |
| F5 | qlab 舊復權來源 | `qlab/dataset/export_h5.py` 的 `--adjust-source finmind`／`yfinance` | 預設已是 `official` | 無法再用舊來源重新匯出 h5 |
| Y1 | 小時K | `adapters/yfinance.py`、`pipeline/hourly.py` | 不在排程；資料停在 2026-08-27 | 無 |

### 0.2 庫內的歷史資料

| 表 | 來源 | 列數 | 期間 | 官方能否補回 |
|---|---|---|---|---|
| `institutional` | finmind | 449,851（773 檔） | 2008-01-02～2026-06-10 | **2008-01～2014-11 的上櫃法人不能**：官方自 2014-12-01 起才有 |
| `daily` | finmind | 33,757（85 檔） | 2008-01-02～2026-03-27 | 幾乎都是早於官方首筆行情的興櫃時期資料；[回測第二版](2026-12-25-backtest-v2.md) E3／B8 已決定排除 |
| `hourly` | yfinance | 46,117（20 檔） | 2024-09-27～2026-08-27 | 不能，但沒有程式使用 |

### 0.3 金鑰外洩（與程式移除分開處理，應先做）

2026-12-24 21:19 環境檔開頭帶 BOM，systemd 讀不懂 `FINMIND_TOKEN` 那一行，把整行（含金鑰）印進使用者層 journal。`.env` 現在已沒有 BOM，但舊金鑰應視為外洩。

## 1. 替代來源的實測

### 1.1 股票清單

| 候選 | 內容 | 涵蓋 | 結論 |
|---|---|---|---|
| **ISIN 一覽表** `isin.twse.com.tw/isin/C_public.jsp?strMode=2`（上市）／`4`（上櫃）／`5`（興櫃） | 代碼、名稱、上市日、市場、產業別、證券種類 | 扣掉權證後 2,814 檔、代碼不重複；**2026-12-20 以後有行情的 2,431 檔全部涵蓋** | **採用** |
| OpenAPI `t187ap03_L`（上市）＋櫃買 `mopsfin_t187ap03_O`／`_R` | 公司基本資料；產業別是數字代碼 | 上市 1,102、上櫃 903、興櫃 376 家；上述 2,431 檔**缺 429 檔**（ETF 等非公司標的） | 備案；授權較寬鬆，見第 5 節 |

ISIN 一覽表與現有 `instrument`（3,210 檔）比對：

| 項目 | 結果 |
|---|---|
| 兩邊都有 | 2,810 檔；市場別 **0 差異** |
| 名稱不同 | 11 檔，都是寫法差異（例：00905「FT臺灣Smart」→「FT臺灣SMART」） |
| 產業別不同 | 1,137 檔。約 410 檔是 ETF、ETN、存託憑證等在 ISIN 頁為空白；其餘約 720 檔是分類名稱不同（例：「電子工業」→「半導體業」、「建材營造」→「建材營造業」） |
| 只在舊表 | 400 檔，多為下市股與指數；更新採合併寫入，會保留 |
| 只在 ISIN | 4 檔（1 檔 ETF、2 檔資產基礎證券、1 檔興櫃） |

**空白的產業別必須由證券種類補上，否則會算錯成本。** 比對 2,810 檔的成本分類（`serving/category.py` 的 `classify`）：

| 做法 | 分類改變的檔數 |
|---|---|
| 直接採用 ISIN 的產業別 | **396**（ETF、ETN 全被當成股票） |
| 依 1.2 的對照補上 | **0** |

用補上後的清單重算 2008 年起 228 個快照的市值前 100 名單，22,800 列與現況**完全相同**。

### 1.2 證券種類對照

| ISIN 頁的分段 | 寫入的 `industry` |
|---|---|
| ETF | `ETF` |
| ETN | `ETN` |
| 臺灣存託憑證(TDR) | `存託憑證` |
| 受益證券-不動產投資信託、受益證券-資產基礎證券 | `受益證券` |
| 股票、創新板、特別股、興櫃 | 用頁面的產業別（3 檔特別股原本就空白，維持空白） |
| 上市／上櫃認購(售)權證 | 不收（共 55,423 列，占頁面絕大部分） |
| 沒看過的分段 | 視為改版，整批拒收 |

### 1.3 大盤含息基準

正本 `index_daily` 的 `TAIEX_TRI`（官方，2008-01-02 起 4,661 日）與 FinMind 快取（2012-01-02～2026-12-22）重疊的 3,661 日**完全相同，最大差距 0**。改用正本不會改變既有報告的基準數字，還多出 2008～2011 年。

## 2. 設計

| 項目 | 做法 |
|---|---|
| D1 新 adapter | 新增 `adapters/isin.py`：純解析函式（cp950 HTML → `instrument` schema），不連網。連網由 `OfficialClient.get` 負責，沿用節流與錯誤分類 |
| D2 欄位 | `list_date` 填頁面的上市日（原本一律空值）；`snapshot_date` 填執行日；`status` 為 `active`；`delist_date` 空值，照舊由下市清單補 |
| D3 防呆 | 標題列欄名不符、沒看過的分段、任一市場少於現有近期列數的 95%，都拒收並保留舊表。**三個市場都成功才寫入**，不寫半套 |
| D4 失敗處理 | 沿用現行規則：有舊表就保留、記警告、不算失敗；完全沒有舊表才算失敗 |
| D5 清單 CLI | `python -m kstock.instruments` 指令不變，改抓 ISIN；移除金鑰遮罩的特例 |
| D6 `cross_check` | 移除 FinMind 比對，保留官方重抓更正、`data_conflict` 告警與報告檔；報告與工作明細不再有 `finmind*` 欄位 |
| D7 基準 | `benchmark.py` 改讀正本 `TAIEX_TRI`，不連網、不寫快取；函式簽名與標籤文字不變。沒有含息指數時回 `None`，沿用現有的等權備援 |
| D8 回補 CLI | `kstock.backfill` 只剩官方模式；`--official` 保留為相容旗標（文件與續傳提示都用到）。移除 `--symbols`、`--sleep`、`--write-raw`、`--delisted-csv`、`--resume-finmind`、`--finmind-symbols` |
| D9 刪除的檔案 | `adapters/finmind.py`、`adapters/yfinance.py`、`pipeline/hourly.py`、`update.py`，以及只測它們的測試 |
| D10 qlab 匯出 | 移除 `--adjust-source`，只剩官方復權與 `--no-adjust` |
| D11 設定 | 移除 `finmind_*` 三個設定、兩份 env 範本的 `FINMIND_*`、`pyproject.toml` 的 `yfinance`，並更新 `uv.lock` |

### 2.1 刻意保留的 `finmind`／`yfinance` 字樣

這些是**舊資料的標記**，刪了會讀錯或讀不到既有資料：

| 位置 | 原因 |
|---|---|
| `models/schema.py` 的 `SOURCE_PRIORITY`（HB-16） | 庫內仍有 `source='finmind'` 的列；移除後優先序會從 2 降為 0 |
| `coverage.py` | 覆蓋率報告要標示哪些列來自 FinMind |
| 日誌來源清單：`log_event.schema.json`、`obs/formatter.py`、`server/models.py`、OpenAPI 與前端型別 | 舊日誌仍有這兩個值，移除後日誌 API 會驗證失敗 |
| `obs/formatter.py` 的金鑰遮罩 | 多遮罩沒有壞處，環境檔可能還留著舊值 |
| `hourly` 表與既有遷移檔 | 已提交的遷移檔不得修改；資料依第 6 節 Q2 保留 |
| 已結案計畫、ADR、舊策略報告 | 歷史紀錄，不改寫 |

### 2.2 不在範圍

- 刪除庫內的 FinMind／yfinance 資料（Q2）。
- 證交所、櫃買、MIS 的商用授權，以及商用版的資料切分。
- 尋找小時K 的替代來源；分K 已有 `bars_15m`。
- 修正 [qlab 稽核](2026-12-25-qlab-audit.md) 的項目，或重跑任何 `qlab export*`。
- `pipeline/daily.py`、`pipeline/validation.py`：不依賴這兩個來源，保留；README 範例改用 `TWSEAdapter`。

## 3. 實作步驟

在獨立 worktree 進行（正式服務直接執行主工作目錄的程式）。每一步可單獨 commit，全程測試保持全綠；**先換來源，再刪舊程式**。

0. **使用者**：到 FinMind 撤銷金鑰。
1. **錄製樣本**：從三個 ISIN 頁裁出小樣本放 `tests/fixtures/http/`，每種分段至少 2 列、含權證與特別股。→ 樣本能以 cp950 解碼
2. **新 adapter**（D1～D3）：先寫測試再實作。→ `uv run pytest tests/adapters -k isin`
3. **切換清單來源**（D4、D5）：改 `instruments.py`、`weekly_refresh.py` 與測試。→ `uv run pytest tests/universe`
4. **切換基準**（D7）：→ `uv run pytest tests/qlab`
5. **精簡 `cross_check`**（D6）：先改 `contracts/jobs.json` 說明與 `system_status` 範例，再改程式。→ `uv run pytest tests/ingest tests/contracts tests/daemon`
6. **移除回補與更新**（D8）：把官方模式仍要用的共用函式留在 `backfill.py`；`backfill_official.py` 移除 FinMind 補洞提示。`ingest/gate.py` 對 FinMind 開盤價的放寬，確認只作用於新進批次後一併移除。→ `uv run pytest tests/pipeline tests/ingest`
7. **移除 qlab 舊復權**（D10）：→ `uv run pytest tests/qlab`
8. **刪除 adapter、小時K 管道、設定與依賴**（D9、D11）：→ `uv lock && uv sync && uv run pytest`
9. **文件**：
   - 新 ADR（編號須連續，本計畫先合併，所以用 0015；回測第二版順延為 0016），並在 ADR 0008 狀態行補註「FinMind 校驗與補洞已移除」。
   - 更新 `AGENTS.md`（架構圖、指令、基準、已知限制）、`ARCHITECTURE.md`、`README.md`。
   - 更新 `docs/guides/` 的 backfill、operations、qlab_setup、testing、concurrency，以及 `docs/flows/` 的 collector_daily、environments。
   - `.claude/skills/twse-api`（repo 內的實體檔）補上 ISIN 端點、分段與空白產業別的陷阱。

### 3.1 上線

1. 合併前先處理主工作目錄未提交的 `deploy/kstock-api.service` 修改（不屬於本計畫）。
2. 確認 `kstock.ops status` 沒有工作在執行，並備份 `instrument`（資料庫備份或複製快取檔）。
3. 合併到 `main`，執行 `uv sync` 與 `deploy/install.sh`，重啟兩個服務。
4. 用 `kstock.ops rerun` 重跑 `weekly_refresh`，不要等到週日，再做 4.2 的驗收。
5. 使用者從環境檔刪除 `FINMIND_*`。

**回退**：還原合併 commit、`uv sync`、重啟服務，再以步驟 2 的備份還原 `instrument`。回退後 FinMind 功能需要新的金鑰。

## 4. 驗收計畫

### 4.1 自動化（離線）

| 項目 | 指令 | 通過標準 | 失敗時 |
|---|---|---|---|
| V1 ISIN 解析 | `uv run pytest tests/adapters -k isin` | 0 fail；涵蓋三個市場、每種分段、權證排除、上市日、空白產業別、欄名改變、未知分段、封鎖頁 | 修程式，不放寬測試 |
| V2 不寫半套 | `uv run pytest tests/universe` | 任一市場失敗或列數不足時，`instrument` 雜湊不變、有警告、工作仍成功；沒有舊表時工作失敗 | 同上 |
| V3 成本分類 | 同 V1 | 樣本中 ETF、債券 ETF、ETN、存託憑證、REITs 的 `classify` 與 `tick_rule` 符合預期 | 修 1.2 的對照 |
| V4 基準離線 | `uv run pytest tests/qlab` | 以假 `index_daily` 算出正確日報酬；沒有資料時回 `None` | 修程式 |
| V5 檢查會咬人 | 暫時拿掉「ETF」對照與 95% 檢查，各跑一次後還原 | 破壞時 V3、V2 各自 FAIL；還原後 PASS，`git diff` 沒有暫時修改 | 修測試 |
| V6 沒有殘留 | `grep -rniE "finmind\|yfinance" src tests contracts deploy pyproject.toml .env.example` | 只剩 2.1 列出的位置與對應測試 | 清除，或補進 2.1 並說明原因 |
| V7 依賴 | `uv tree --package kstock --no-dev` | 沒有 `yfinance` | 查出是誰帶入 |
| V8 全套 | `docs/guides/hard-boundaries.md` 的 lint 全套、`uv run pytest`、個人 lint；型別有變動時加跑 `pnpm -C web lint`、`test`、`build` | 0 failed、0 違規 | 修到通過 |

### 4.2 真實環境

基準是上線前的 `instrument` 備份與 commit `3c02b78`。

| 項目 | 操作 | 通過標準 | 失敗時 |
|---|---|---|---|
| R1 清單更新 | 重跑 `weekly_refresh` | 成功；明細的 `instrument` 是列數，不是 `kept_old` | 看日誌，必要時回退 |
| R2 涵蓋率 | 比對近 5 個交易日有行情的代碼 | 缺 0 檔 | 停下回報 |
| R3 成本分類 | 新舊清單逐檔比對 `classify` 與 `tick_rule` | 共同代碼 0 差異 | 停下回報 |
| R4 市值名單 | 以新舊清單各算 2008 年起的 `membership` | 逐列相同 | 停下回報 |
| R5 基準 | 新 `benchmark.py` 對照舊快取 | 重疊日 0 差異 | 停下回報 |
| R6 次日校驗 | 下一個交易日 08:00 的 `cross_check` | 成功，`serving_rebuild` 照常連鎖 | 回退 |
| R7 歷史資料沒動 | 比對上線前後 `daily`、`institutional`、`hourly` 各來源列數 | `finmind`、`yfinance` 列數不變；若官方重抓覆寫了同鍵的列，須能由 audit 對上 | 停下回報 |
| R8 不再連外 | 上線一週後查日誌的來源欄 | 沒有新的 `finmind`、`yfinance` 紀錄 | 查出呼叫者 |

### 4.3 人工

| 項目 | 做法 | 通過標準 |
|---|---|---|
| H1 產業名稱 | 看盤頁檢視 2330、0050、一檔上櫃股、一檔新上市股 | 使用者接受新的產業名稱與上市日 |

## 5. 風險與假設

- **授權：ISIN 頁不能解決販售問題。** 證交所[使用條款](https://wwwc.twse.com.tw/zh/terms/use.html)禁止未經同意以自動程式下載。`isin.twse.com.tw` 沒有查到獨立條款，保守視為同樣適用；這和現有官方行情抓取是同一種風險。商用版應改走已授權給政府資料開放平臺的資料集，或取得書面同意。
- **少一層獨立校驗。** 移除後，官方資料若本身有錯，或解析程式有系統性錯誤，不會再有第二來源提醒。仍有的防線是入庫檢查、次日重抓、覆蓋率報告。
- **舊報告無法從頭重現。** `strategy/volume_change_5d` 用的是 FinMind 復權；移除後只能靠既有 h5 重跑。**不得刪除或覆寫 `data/qlab` 的舊資料集。**
- **網頁改版。** ISIN 是 HTML 表格，比 JSON 容易改版；由 D3 擋下，最壞情況是清單停在舊版並持續告警。
- **上市日只供顯示。** 頁面註明「掛牌日以正式公告為準」；轉板股的日期語意尚未查證，不得用於回測宇宙。
- **檔案較大。** 上市頁約 10 MB（多為權證），每週一次可以接受。

## 6. 待決定事項

| # | 問題 | 預設（建議） | 另一個選項 |
|---|---|---|---|
| Q1 | 清單來源 | ISIN 一覽表：一個來源涵蓋全部標的 | OpenAPI：開放資料，但要另找 ETF 等 429 檔的來源與產業代碼表 |
| Q2 | 庫內 FinMind／yfinance 歷史資料 | **全部保留**，商用版再排除 | 刪除。上櫃法人 2008-01～2014-11 刪掉後官方補不回來 |
| Q3 | 產業名稱 | 改用官方現行分類 | 保留舊名稱，只有新標的用新分類（同一張表會混用兩套） |
| Q4 | FinMind 校驗 | 直接移除 | 改用其他第二來源，需另外評估授權 |
| Q5 | 與回測第二版的順序 | 本計畫先做：範圍小，且兩邊都會動到文件與 ADR 編號 | 回測第二版先做 |

## 7. 實作結果

2026-12-25 在 worktree 實作，基準 commit `e2ae39e`。測試由 3,026 個變為 3,021 個，差額來自刪除只測已移除程式的測試與新增的測試。

### 7.1 自動化驗收

| 項目 | 結果 |
|---|---|
| V1 ISIN 解析 | 通過。以三頁完整頁面另跑一次：上市 1,408、上櫃 1,030、興櫃 376，合計 2,814 檔 |
| V2 不寫半套 | 通過。三個市場各壞一次、列數不足、沒有舊表都有測試 |
| V3 成本分類 | 通過 |
| V4 基準離線 | 通過 |
| V5 檢查會咬人 | 通過。拿掉「ETF」對照：V3 有 4 個失敗；拿掉 95% 檢查：V2 有 1 個失敗；還原後雜湊與原檔相同 |
| V6 沒有殘留 | 通過。只剩 2.1 的位置與對應測試；另有一個測試確認 `--resume-finmind`、`--finmind-symbols` 等舊參數會被拒絕 |
| V7 依賴 | 通過。`yfinance` 與它帶入的 `curl-cffi`、`lxml`、`multitasking`、`peewee` 都已移除 |
| V8 全套 | 3,021 passed、lint 0 違規。前端型別沒有變動，未跑 `pnpm`。個人 lint 固定檢查主工作目錄，改在 worktree 逐項執行同樣的內容 |

### 7.2 真實資料唯讀預驗（上線前，不寫入）

| 項目 | 結果 |
|---|---|
| R2 涵蓋率 | 2026-12-18～12-24 有行情的 2,432 檔缺 1 檔：2314 台揚，**2026-12-21 終止上市**，最後交易日 12-18，不該出現在現行清單；庫內舊列保留。12-21 以後的 2,431 檔缺 0 檔 |
| R3 成本分類 | 共同代碼的 `classify`、`tick_rule` 0 差異；新增 4 個代碼 |
| R4 市值名單 | 2008 年起 22,800 列逐列相同 |
| R5 基準 | 與舊快取重疊的 3,660 個日報酬 0 差異；可用範圍由 2012 年提前到 2008 年 |
| 95% 門檻 | 對現有舊表：上市 1,398 → 1,408、上櫃 1,027 → 1,030、興櫃 377 → 376，都會放行 |

R1、R6～R8、H1 未驗證，要等上線。

### 7.3 與計畫不同之處

- 先移除 yfinance 再新增 ISIN adapter：`tests/adapters` 已達 10 檔上限，要先騰出位置。
- 「現有近期列數」定義為庫內最新快照日往前 14 天內的列數，已消失很久的代碼不算。
- 2.1 說金鑰遮罩保留，但設定欄位移除後 `finmind_token` 這一項已無作用，所以刪除；環境檔殘留的 `FINMIND_TOKEN=…` 由通用規則遮罩，有測試。
- `quality_mismatch` 的說明文字由「跨來源不一致」改為「官方更正」，規則名稱與燈號不變。
- `curl_cffi` 只由 yfinance 帶入，測試端對它的連網攔截與兩個測試一併移除。
