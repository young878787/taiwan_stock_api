# 共通硬邊界

現行規則以此為準；理由見 [ADR 0005](../decisions/0005-hard-boundaries.md)（HB-14／HB-15 見 [ADR 0007](../decisions/0007-wp0-contracts.md)，HB-17～HB-22 見 [ADR 0013](../decisions/0013-concurrency-boundaries.md)，HB-23／HB-24 見 [ADR 0014](../decisions/0014-single-release-postgres.md)，HB-25 見 [ADR 0016](../decisions/0016-backtest-v2.md)），架構背景見 [ADR 0004](../decisions/0004-trading-terminal-architecture.md)。

**硬邊界**＝違反時會被機器擋下來的規則。所有人與所有 agent（含多 agent 平行實作）共用同一套，commit 前必須全綠：

```bash
uvx ruff@0.17.5 check .                                     # 以下 lint 與 CI 相同
uvx --from ast-grep-cli@0.51.2 ast-grep test && uvx --from ast-grep-cli@0.51.2 ast-grep scan
python3 scripts/check_file_lines.py && python3 scripts/check_dir_files.py && python3 scripts/check_lint_sync.py
uv run pytest                                               # 含 HB-12 禁連網、HB-13 文件一致性（CI 不跑，本機必跑）
```

- **不得為了過關放寬**規則、`files`／`ignores` 範圍或上限；要改等同改決策，依 [ADR 規則](../decisions/README.md) 第 3、4 條（先問使用者、新 ADR、同一 commit 改本表）。
- 單點例外只能用壓制註解並**寫明理由**（`# ast-grep-ignore: <rule-id>  # 理由…`），並登錄到 [testing.md](testing.md) 的例外清單。
- 本表新增或移除規則時，`tests/docs/test_docs_consistency.py` 會檢查「每條專案規則都在本表登錄、本表引用的東西都存在」。

## 一、專案硬邊界

「服務層」＝ `src/kstock/{daemon,ingest,live,serving,server,obs,indicators,userstate}`、`src/kstock/backtest/worker`（ADR 0004 的新模組）。

| 編號 | 邊界 | 範圍 | 強制方式 |
|---|---|---|---|
| HB-01 | kstock 只用 Polars，不得 import pandas（qlab 例外） | `src/kstock` | `rule:kstock-no-pandas` |
| HB-02 | Parquet 與 `market` 資料表只能經 `kstock.storage` 寫入（資料庫與快取檔同步、原子寫入、冪等、來源優先序、單一寫入者） | `src/kstock`（`storage/` 除外） | `rule:parquet-write-via-store` |
| HB-03 | DuckDB 只開記憶體連線，不落檔 | `src` | `rule:duckdb-in-memory-only` |
| HB-04 | 服務層不得 `print`，一律走 `kstock.obs` logger | 服務層 | `rule:service-no-print` |
| HB-05 | 服務層取現在／今天必須帶 Asia/Taipei 時區 | 服務層 + `ops`、`src/kstock/backtest/{cli,strategy}` | `rule:service-taipei-clock` |
| HB-06 | 不得 `except …: pass` 靜默吞例外 | `src/kstock` | `rule:kstock-no-silent-except` |
| HB-07 | 日誌 handler／formatter 只在 `kstock.obs` 設定 | `src/kstock`（`obs/` 除外） | `rule:logging-setup-only-in-obs` |
| HB-08 | 依賴方向 qlab → kstock，kstock 不得 import qlab | `src/kstock` | `rule:kstock-no-qlab-import` |
| HB-09 | 只有 `server`／`daemon`／`ops`（組裝層）能 import 組裝層 | `src` | `rule:top-layer-import-direction` |
| HB-10 | `kstock.obs` 只依賴標準庫、`kstock.config` 與 `kstock.db` | `src/kstock/obs` | `rule:obs-no-business-import` |
| HB-11 | HTTP 一律用 httpx，不得用 requests／urllib.request／urllib3／aiohttp | `src` | `rule:http-via-httpx` |
| HB-12 | 測試不得連網：連往非本機位址或解析外部網域即失敗 | `tests` | `test:tests/conftest.py` |
| HB-13 | 文件一致性：ADR 索引與檔案相符、引用的規則／測試／腳本存在、相對連結有效、`contracts/` 的 JSON 可解析 | `docs`、根層 md、`contracts` | `test:tests/docs/test_docs_consistency.py` |
| HB-14 | 正式程式不得 import `contracts/tools` 的參考實作（黃金樣本的裁判必須獨立） | `src` | `rule:contract-tools-not-imported` |
| HB-15 | 契約完整性：Schema 合法（Draft 2020-12）、`valid_*`／`invalid_*` 範例對錯分明、樣本可由腳本逐位元組重產、設計文件 §6.3 與契約檔一致、回測引擎預設成本＝成本表股票類別 | `contracts`、設計文件 §6 | `test:tests/contracts/` |
| HB-16 | 同鍵來源優先序 `twse = tpex > shioaji > 其他`（分K 為 `fugle > mis`）：低優先序只能補洞，不得覆寫 | `src/kstock/storage` | `test:tests/storage/test_storage_priority.py` |
| HB-17 | async 只能寫在 `daemon`／`server`，其他模組一律同步 | `src`（兩者除外） | `rule:async-only-in-entrypoints` |
| HB-18 | 不得用 `create_task`／`ensure_future`／`gather`／`to_thread`／`run_in_executor` 開背景工作 | `src` | `rule:no-loose-async-task` |
| HB-19 | API 路由一律用 `def`（SSE 端點例外，見 [testing.md](testing.md)） | `src/kstock/server` | `rule:routes-must-be-sync` |
| HB-20 | `Thread` 須 `daemon=True`、Executor 須 `max_workers=`、Queue 須有上限 | `src` | `rule:bounded-threads-and-queues` |
| HB-21 | async 函式內不得呼叫阻塞式 I/O，不得用 sleep 迴圈輪詢 | 全部 Python | `ruff.toml` 的 `ASYNC110`、`ASYNC2` |
| HB-22 | 前端不得有沒人接的 Promise，不得把 async 函式當一般回呼 | `web/src` | `web/eslint.config.js`（不在 CI） |
| HB-23 | `src` 不得使用 sqlite3：狀態一律存 PostgreSQL | `src` | `rule:no-sqlite` |
| HB-24 | `kstock.db` 是最底層：只依賴標準庫、psycopg 與 `kstock.config` | `src/kstock/db` | `rule:db-is-lowest-layer` |
| HB-25 | qlab 只能用 `kstock.backtest.engine`，不得 import 網頁回測的其他模組 | `src/qlab` | `rule:qlab-backtest-engine-only` |

HB-17～HB-22 的正確寫法見 [併發與排程使用手冊](concurrency.md)。

前端（`web/`，不在 CI，commit 前本機必跑 `pnpm -C web lint && pnpm -C web test && pnpm -C web build`）：TypeScript strict、禁 `console`、`web/src/data` 以外不得連網或存取 IndexedDB、`web/src/chart/kline` 以外不得 import klinecharts（`web/eslint.config.js`）；契約型別與提交版一致（`web/scripts/gen-types.mjs --check`）；首屏 JS+CSS gzip ≤ 200 KB（`web/scripts/check-size.mjs`）。動到圖表或 UI 時另跑 `pnpm -C web test:e2e`（Playwright，離線；首次需 `pnpm -C web exec playwright install chromium`）。

## 二、工具箱通用硬邊界（同步檔，勿直接改）

| 邊界 | 強制方式 |
|---|---|
| Ruff：只開抓 bug 的規則（F、E4、E7、E9、B） | `ruff.base.toml` |
| `subprocess` 必須帶 timeout | `rule:subprocess-needs-timeout` |
| 不得寫入環境變數 | `rule:no-environ-write` |
| `httpx.Client` 必須帶 timeout | `rule:httpx-client-needs-timeout` |
| 程式檔 ≤ 800 行（含測試） | `script:scripts/check_file_lines.py` |
| 單一資料夾直接底下 ≤ 10 個程式檔 | `script:scripts/check_dir_files.py` |
| 同步檔未被改動 | `script:scripts/check_lint_sync.py` |

## 三、尚未機器化的邊界（靠審查；落地時移到第一節）

| 邊界 | 預定落地 |
|---|---|
| 成交量一律為股，張→股只在 Adapter 層 | 現有 normalizer 測試；新 adapter 需附單位測試（WP-A0 錄製樣本） |
| 契約改動須附兩端實作的測試（檔案登錄與樣本一致性已由 HB-15 機器化） | 各 WP 驗收；前端由 WP-F1 起 |
| 多 agent 檔案所有權（設計文件 §10.2「擁有路徑」） | PR 審查 |
| 回測主數字為含成本淨績效、基準 TAIEX 含息報酬指數 | AGENTS 評估規則；`tests/backtest/service/test_worker.py` |
| commit 不署名 Claude／Anthropic 為共同作者 | 使用者全域規則 |
| HB-12／HB-13（pytest）在 CI 執行 | **規劃中、暫不實作**（使用者 2026-12-21 決定）；目前 CI 只跑 lint，pytest 在本機 commit 前必跑 |
