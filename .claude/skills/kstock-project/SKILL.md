---
name: kstock-project
description: 在 taiwan_stock_api（kstock／qlab）repo 裡實作或修改任何東西時的工作流程：模組該放哪一層、ADR 0004 工作包（WP）與檔案所有權、契約先行、共通硬邊界與驗證指令、新增資料表／服務層模組／指標／API 路由／ingest 工作的步驟、文件同步（計畫書、ADR、flows、索引）、commit 慣例與不能碰的東西。凡是接手一個 WP、新增模組或資料表、改契約、準備 commit 時使用。
---

# kstock 專案工作流程

專案規範以 `AGENTS.md` 為準；本檔把它和 ADR 0004／0005 串成**可照做的步驟**。

## 1. 開工前必讀（依情境）

| 情境 | 先讀 |
|---|---|
| 接手一個 WP | `docs/design/trading_terminal_architecture.md` §5（決策）、§6（契約）、§10.2（你的 WP：擁有路徑、依賴、驗收） |
| 碰到任何規則 | `docs/guides/hard-boundaries.md`（機器會擋的）、`docs/guides/coding-style.md`、`docs/guides/testing.md` |
| 呼叫證交所／櫃買端點 | skill `twse-api` |
| 回測、因子、績效、成本、復權、宇宙 | skill `tw-market-quant` 與 `AGENTS.md`「評估規則」 |
| 要改既有決策 | `docs/decisions/README.md` 的規則第 3、4 條 |

## 2. 分層：程式放哪裡

```
web/（前端，只走 HTTP 契約）
src/kstock/server  daemon  ops        ← 組裝層：只有它們之間能互相 import（HB-09）
src/kstock/serving  indicators  backtest  userstate  ingest
src/kstock/adapters  normalizers  models  storage  config
src/kstock/obs                         ← 跨層：只依賴標準庫、kstock.config 與 kstock.db（HB-10）
src/kstock/db                          ← 最底層：PostgreSQL 連線、交易、結構遷移、備份（HB-24）
src/qlab                               ← 研究層：可依賴 kstock；kstock 不得 import qlab（HB-08）
contracts/                             ← 跨語言契約（WP0 已建立；索引見 contracts/README.md）
```

- 服務層 = `daemon`、`ingest`、`serving`、`server`、`obs`、`indicators`、`userstate`、`backtest/worker`：禁 `print`、取時間須帶台北時區、日誌經 `kstock.obs`。
- **新增服務層資料夾**時，同一個 commit 要把它加進 `rules/service-no-print.yml`、`rules/service-taipei-clock.yml` 的 `files`，若是新的組裝層或業務層，也要更新 `top-layer-import-direction`／`obs-no-business-import` 的正則，並更新 `hard-boundaries.md`（ADR 0005 後果段）。
- 結構上限：程式檔 ≤ 800 行；資料夾直接底下 ≤ 10 個程式檔。需要新增模組檔才拆得開時，先寫計畫書並經使用者確認。

## 3. 多 agent 協作規則

1. **契約先行**：`contracts/` 的內容是共同依據。要改契約：同一個 commit 改設計文件 §6、契約檔、兩端測試；破壞性變更要升版（`KBR2`、`schema_version+1`）。
2. **只改自己擁有的路徑**（§10.2「擁有路徑」欄）。共用檔（`models/schema.py`、`storage/parquet.py`、`AGENTS.md`、`ARCHITECTURE.md`）只由指定的 WP 修改；其他 WP 需要時，在回報中提出。
3. 一個 WP 一個分支／worktree；驗收指令全綠才合併。
4. 回報時附：實際執行過的指令與數字、未驗證的項目與原因。

## 4. 常見任務步驟

### 新增資料表
1. `models/schema.py`：`TABLES` + `TABLE_DTYPES` + `TABLE_KEYS`；把表名加進 `DuckStore.register_views` 的預設 tuple。
2. 在 `src/kstock/db/migrations/` 加編號 SQL 檔建立 `market.<表>`，欄位、型別與鍵同 `schema.py`；已提交的遷移檔不改。
3. 有 date 的表走 `MarketStore.write_normalized`；沒有 date 的參考表走 `write_reference_table(table, df, subset)`。
4. 測試：寫入冪等（重跑兩次列數不變）、型別（`daily.date` 是 `pl.Date`）、資料庫與快取檔一致（`store.verify() == []`）。

### 新增 ingest 工作（WP-A2 之後）
1. 工作本體是**可被 daemon 呼叫的函式**，參數至少有交易日；不自己排程、不自己拿鎖。
2. 只經 `MarketStore` 寫正本（PostgreSQL 與 Parquet 快取檔由它一起更新）；每次寫入要記 audit 日誌。
3. 錯誤歸入 `error_type`；原始回應失敗時存成現場檔。
4. 在 `contracts/jobs.json` 登錄觸發時間、重試、截止與連鎖。

### 新增指標
1. 先在 `contracts/indicators.json` 加定義（參數、輸出、暖機根數運算式、公式），並在 `contracts/tools/indicators_ref.py` 加參考實作（標準庫、照定義直譯）。
2. `uv run python contracts/tools/gen_fixtures.py` 重產黃金樣本，樣本 diff 與定義同一個 commit；正式實作不得 import 參考實作（HB-14）。
3. 後端 `kstock.indicators` 與前端 `web/src/indicators` 各自實作，都要通過黃金樣本（≤ 1e-9）。
4. **不要改**既有的 `features/technical.py`，因為 qlab 依賴它的行為。

### 新增策略積木（網頁回測）
1. 在 `src/kstock/backtest/blocks/library/` 加一個函式並用 `@block(...)` 登錄；輸入、輸出都是「交易日 × 標的」矩陣，第 t 列只能用 t 以前的資料。
2. 用到新欄位時，先在 `src/kstock/backtest/panel/fields.py` 登錄它**何時可得**，最早成交時點由此推算。
3. `uv run python -m kstock.backtest.blocks` 重產 `contracts/strategy_blocks.json`；前端表單與最佳化範圍都由它產生，不用改前端。
4. `tests/backtest/portfolio/test_blocks.py` 會自動對每個積木做截斷測試（擋偷看未來）；另補這個積木自己的數值測試。
5. 改成交或記帳規則：同時改 `contracts/tools/backtest_ref.py`、重產黃金樣本，並把 `RULES_VERSION` 加 1。`backtest/engine.py` 只給 qlab 用，不要改。

### 新增 API 路由
1. 路由放 `src/kstock/server/routers/`，只呼叫下層模組的公開函式。
2. 回應先有 `contracts/api/` 的 Schema（含 `valid_*`／`invalid_*` 範例），路由測試以它驗證回應；再重新產生 `contracts/openapi.v2.json` 並提交，前端型別由它產生。
3. 以 FastAPI `TestClient` 測試，不起真實 server。
4. `/api`、`/serve`、`/metrics` 底下的路由預設都要登入。個人資料一律經 `UserStates.of(user_id)` 存取，並補「甲、乙兩人」的隔離測試；只給管理者看的加管理者檢查。

### 新增使用者資料或維運狀態
1. 在 `src/kstock/db/migrations/` 加編號 SQL 檔；個人資料的主鍵含 `user_id`，內容用 `jsonb`，時間用 `timestamptz`。
2. 讀後寫要先 `SELECT … FOR UPDATE` 鎖列；不得使用 sqlite3（HB-23）。
3. 測試用 `tests/conftest.py` 的拋棄式 PostgreSQL，不得連正式資料庫。

## 5. 驗證（commit 前全部要綠）

```bash
uvx ruff@0.17.5 check .
uvx --from ast-grep-cli@0.51.2 ast-grep test && uvx --from ast-grep-cli@0.51.2 ast-grep scan
python3 scripts/check_file_lines.py && python3 scripts/check_dir_files.py && python3 scripts/check_lint_sync.py
uv run pytest
```

- 測試全部離線（HB-12 會攔下連網）；HTTP 用 `httpx.MockTransport` 加錄製的 fixture。
- 修 bug 先寫能重現的測試；不得弱化或跳過有效測試，也不得放寬 lint。
- 新加的檢查要「破壞一次證明會擋，再還原」（`docs/plans/README.md` 的 V2）。

## 6. 文件同步

- 大任務（多模組、動到架構／schema／public API）：使用者要求時寫計畫書 `docs/plans/active/YYYY-MM-DD-slug.md`（範本見 `docs/plans/README.md`）。
- 結案或改決定：寫 ADR（只記理由、只增不改），更新 `docs/decisions/README.md` 索引；HB-13 會檢查索引與檔案是否相符、引用的規則與測試是否存在。
- 動到跨模組流程時，同一個 commit 更新 `docs/flows/`；動到模組職責時，更新 `ARCHITECTURE.md`。
- 文件、docstring、註解一律用繁體中文。

## 7. 不能碰的東西

- `data/`、`uv.lock`、`*.parquet`、`*.duckdb`、`.env` 不入版控；金鑰不得出現在程式、日誌、對話。
- 工具箱同步檔（`lint-sync.sha256` 列出的 `ruff.base.toml`、部分 `rules/`、`rule-tests/`、`scripts/check_*.py`）不得直接修改。
- `.my/`、`CLAUDE.local.md`，以及 `.claude/skills/`、`.agents/skills/` 裡指向個人工具箱的連結：不要改成實體檔、不要刪。
- 正式研究宇宙是市值前 100 名企業（逐時點，ADR 0009）；tw100（代碼前 100 檔）只用來重現舊報告，語意勿改；`data/universe/*.txt|csv` 是採集清單，不是回測宇宙。
- commit 訊息比照既有風格（繁中、一句話摘要後條列重點），**不加 AI 共同作者行**。只在使用者要求時 commit 或 push。
