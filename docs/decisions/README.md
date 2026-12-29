# ADR 索引

ADR 只記「為什麼」。**現行規則看 `docs/guides/coding-style.md`、`docs/guides/testing.md` 與 lint**；要知道理由或要推翻規則時，先在這裡找到相關的 ADR 再打開。

- **被修改／取代**：後來修改或取代這份部分內容的 ADR。
- **強制方式**：違反時會擋下來的檢查（寫法見下）；`—` 表示只靠文字或人工。
- 新增 ADR、改狀態行時同步這張表；索引與檔案相符、強制方式引用的東西存在，由 `tests/docs/test_docs_consistency.py` 檢查（[ADR 0005](0005-hard-boundaries.md)）。

| 編號 | 標題 | 狀態 | 領域 | 被修改／取代 | 強制方式 |
|---|---|---|---|---|---|
| [0001](0001-docs-structure.md) | 文件結構 | 採用 | 文件 | 後果段被 0002 修改 | — |
| [0002](0002-docs-reorganize.md) | docs 根層文件歸類 | 採用 | 文件 | 修改 0001 後果段 | — |
| [0003](0003-qlab-structure.md) | qlab 與 tests 的結構與依賴方向 | 採用 | 結構 | — | `script:scripts/check_file_lines.py`、`script:scripts/check_dir_files.py`、`test:tests/qlab/test_qlab_rdagent_env.py` |
| [0004](0004-trading-terminal-architecture.md) | 看盤／繪圖／回測 Web 終端目標架構 | 採用 | 架構 | 後果段「禁 print 規則」由 0005 提前落地；第 1 條由 0008 修改、第 9 條由 0008 補充；分K 來源與 D10「隔離」由 0012 修改；第 2 條的儲存與 D2、D9 由 0014 修改；第 7 條與 D8 由 0016 修改 | — |
| [0005](0005-hard-boundaries.md) | 共通硬邊界 | 採用 | 結構 | 第 1 條由 0013、0014、0016 補充 | `rule:kstock-no-pandas`、`rule:parquet-write-via-store`、`rule:duckdb-in-memory-only`、`rule:service-no-print`、`rule:service-taipei-clock`、`rule:kstock-no-silent-except`、`rule:logging-setup-only-in-obs`、`rule:kstock-no-qlab-import`、`rule:top-layer-import-direction`、`rule:obs-no-business-import`、`rule:http-via-httpx`、`test:tests/conftest.py`、`test:tests/docs/test_docs_consistency.py` |
| [0006](0006-cost-by-security-type.md) | 成本依證券類別計、制度參數依生效區間查表 | 採用 | 評估 | 補充 0004 第 7 條；類別由 0007 擴充 | `test:tests/contracts/test_contract_schemas.py` |
| [0007](0007-wp0-contracts.md) | WP0 契約定案：參考實作獨立、API 以 Schema 為規格、v1 只做多 | 採用 | 架構 | 第 7 條的適用範圍由 0016 修改 | `rule:contract-tools-not-imported`、`test:tests/contracts/` |
| [0008](0008-official-history-sources.md) | 歷史回補改以官方全市場表為主，舊資料商降為校驗與補洞 | 採用 | 資料 | 修改 0004 第 1 條、補充第 9 條；舊資料商校驗與補洞由 0015 移除 | `test:tests/contracts/test_contract_schemas.py` |
| [0009](0009-market-cap-universe.md) | 研究宇宙改為市值前 100 名企業（逐時點） | 採用 | 評估 | 取代 `AGENTS.md` 的「代碼前 100 檔」口徑 | — |
| [0010](0010-terminal-ui-upgrade.md) | 看盤前端改版：版面參考範圍、線條逐條同步、K 棒重播、字型與圖示依賴 | 採用 | 前端 | 改寫設計文件 §0 的介面外觀限制 | `test:web/tests/unit/chart/replay/replay_no_lookahead.test.ts` |
| [0011](0011-terminal-ux-phase2.md) | 看盤前端第二期：鍵盤入口、比較的算法、版面欄位、本機偏好 | 採用 | 前端 | 接續 0010 | `test:web/tests/unit/extras/replay.test.ts`、`test:web/tests/e2e/terminal/extras.e2e.ts` |
| [0012](0012-intraday-in-api-process.md) | 盤中即時行情放在 API 程序內，來源用證交所 MIS | 採用 | 架構 | 修改 0004 第 1 條的分K 來源與 D10「隔離」；第 1 條的使用範圍由 0014 修改；查詢名單由 0020 改為按需 | `test:tests/live/test_live_throttle.py`、`test:tests/live/test_live_settle.py`、`test:tests/storage/test_storage_priority.py` |
| [0013](0013-concurrency-boundaries.md) | 併發與排程的硬邊界 | 採用 | 結構 | 補充 0005 第 1 條 | `rule:async-only-in-entrypoints`、`rule:no-loose-async-task`、`rule:routes-must-be-sync`、`rule:bounded-threads-and-queues` |
| [0014](0014-single-release-postgres.md) | 單一正式版、使用者帳號，狀態與行情改存 PostgreSQL | 採用 | 架構 | 修改 0004 第 2 條、設計文件 §3.2、D2、D9；修改 0012 第 1 條；補充 0005 第 1 條 | `rule:no-sqlite`、`rule:db-is-lowest-layer`、`rule:parquet-write-via-store`、`test:tests/server/`、`test:tests/storage/` |
| [0015](0015-official-only-sources.md) | 移除第三方來源，資料只來自官方端點 | 採用 | 資料 | 修改 0008 | `test:tests/adapters/test_adapter_isin.py`、`test:tests/universe/test_weekly_refresh.py` |
| [0016](0016-backtest-v2.md) | 網頁回測改為投組級引擎，獨立服務執行，與 qlab 隔離 | 採用 | 架構 | 修改 0004 第 7 條、設計文件 D8、0007 第 7 條；補充 0005 第 1 條；第 4 條的漲跌停由 0019 取代 | `rule:qlab-backtest-engine-only`、`rule:contract-tools-not-imported`、`test:tests/backtest/` |
| [0017](0017-backtest-cli.md) | 回測命令列工具：在自己的程序計算，策略寫成 Python 檔 | 採用 | 架構 | 補充 0016 第 2、7 條 | `rule:service-taipei-clock`、`test:tests/backtest/strategy/`、`test:tests/backtest/cli/` |
| [0018](0018-monthly-revenue.md) | 月營收：來源、可得日與倖存者偏差 | 採用 | 資料 | — | `test:tests/ingest/revenue/`、`test:tests/backtest/portfolio/test_panel.py` |
| [0019](0019-backtest-fills.md) | 回測可以模擬漲跌停、內建保本與 ATR 等出場；維持一次買進、一次全部賣出 | 採用 | 評估 | 取代 0016 第 4 條的「不模擬漲跌停」 | `test:tests/backtest/portfolio/test_price_limits.py`、`test:tests/backtest/portfolio/test_built_in_exits.py`、`test:tests/backtest/portfolio/test_sim_matches_reference.py` |
| [0020](0020-mis-on-demand.md) | 盤中行情有人看才查，不再用市值前段補滿 | 採用 | 架構 | 補充 0012 第 2 條的查詢名單；第 1 條由 0021 補充 | `test:tests/live/test_live_demand.py`、`test:tests/live/test_live_service.py`、`test:tests/server/test_server_live.py` |
| [0021](0021-view-backfill.md) | 沒有動作就停止追蹤；收盤後打開補查一次行情 | 採用 | 架構 | 補充 0020 第 1 條 | `test:web/tests/unit/intraday/live_feed.test.ts`、`test:tests/live/test_live_service.py`、`test:tests/live/test_live_settle.py` |

## 引用寫法

| 前綴 | 指的是 | 例 |
|---|---|---|
| `rule:` | ast-grep 規則 id（`rules/`） | `rule:subprocess-needs-timeout` |
| `eslint:` | ESLint 自訂規則名 | `eslint:no-window-show` |
| `contract:` | `.importlinter` 的契約 | `contract:C1` |
| `npm:` | `package.json` 的指令 | `npm:typecheck` |
| `test:` | repo 裡的測試檔或目錄 | `test:tests/unit/test_x.py` |
| `script:` | repo 裡的腳本 | `script:scripts/check_file_lines.py` |

統一寫法的好處是可以寫測試檢查「引用的東西真的存在」（第 7 節）。


## 規則

1. **只記理由**：背景、當時的實測、使用者的決定、取捨。寫成之後**內文不再修改**，只有狀態行可以補註。
2. 編號四位數、只增不重用；檔名 `NNNN-slug.md`（slug 小寫英數與 `-`）。
3. **改決定**（同一個 commit 做完）：
   - 先問使用者；
   - 新增一份 ADR 寫理由，狀態行寫「修改 [舊號] 第 N 條」或「取代 [舊號]」；
   - 舊 ADR 狀態行補註「第 N 條被 [新號] 修改／被 [新號] 取代」；
   - 更新 `docs/decisions/README.md` 索引；
   - 更新 coding-style／testing.md 的現行規則。
4. 放寬 lint 設定、自訂規則、依賴契約、行數上限，**等同改決策**，比照第 3 條。

## 範本

```markdown
# NNNN <標題>

- 狀態：採用（修改 [MMMM](MMMM-slug.md) 第 N 條）
- 日期：YYYY-MM-DD
- 來源：[計畫書](../plans/completed/YYYY-MM-DD-slug.md) §N；使用者 YYYY-MM-DD 的決定

## 背景

<為什麼需要決定；當時的實測數字>

## 決定

1. **<重點>**：<內容>
2. ...

## 後果

- <這個決定帶來的限制、還沒解決的問題、之後被哪份 ADR 處理（只能在狀態行補，內文寫成時就定了）>
```

狀態用：`採用`、`棄用`、`被 NNNN 取代`。

